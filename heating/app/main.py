"""HeatAI: reads Home Assistant every minute, plans, shows the plan and, when control is enabled, carries it out."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

import fans
import history
import pumps
from charger import Charger
from config import Invalid, Store
from control import Controller, Target
from learn import Learner
from engine import Memory, decisions, kilowatts, number, plan, resume, watch_values
from ha import HAError, HomeAssistant

_LOGGER = logging.getLogger("heating")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
STATIC = Path(__file__).parent / "static"


def _version() -> str:
    """From the environment, or the add-on's own config.yaml: not every Supervisor passes BUILD_VERSION to the build."""
    given = os.environ.get("HEATING_VERSION", "")
    if given and given != "dev":
        return given
    for path in (Path(__file__).with_name("addon_config.yaml"), Path(__file__).parents[1] / "config.yaml"):
        if path.is_file() and (found := re.search(r'^version:\s*"?([^"\s]+)', path.read_text(encoding="utf-8"), re.M)):
            return found[1]
    return "dev"


VERSION = _version()
INGRESS = {"172.30.32.2"}  # the Supervisor's ingress proxy; nothing else may open the panel
CAR_INTERVAL = min(10, int(os.environ.get("HEATING_DEV_INTERVAL", 10)))
INTERVAL = int(os.environ.get("HEATING_DEV_INTERVAL", 60))
KEEP_DAYS = 30
HISTORY_AGE = 300


class Log:
    """Every change of a decision, so the plan can be compared with what really happened."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS log (ts INTEGER, what TEXT, decision TEXT, reason TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS log_ts ON log (ts)")
        self.db.execute("CREATE TABLE IF NOT EXISTS actions (ts INTEGER, what TEXT, action TEXT, reason TEXT, result TEXT)")
        self.db.execute("DROP TABLE IF EXISTS temps")  # 0.2.0; the recorder's history is used instead
        # Many recorders leave out climate entities, so their states are kept here as well.
        self.db.execute("CREATE TABLE IF NOT EXISTS climate (ts INTEGER, entity TEXT, state TEXT, action TEXT, temp REAL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS climate_ts ON climate (entity, ts)")
        self.db.execute("CREATE TABLE IF NOT EXISTS seen (id INTEGER PRIMARY KEY, ts INTEGER)")
        self.seen = (self.db.execute("SELECT ts FROM seen").fetchone() or (0,))[0]
        self.climate: dict[str, tuple] = {}
        self.last: dict[str, str] = {}

    def record(self, ts: int, items: dict[str, tuple[str, str]]) -> None:
        rows = [(ts, what, decision, reason) for what, (decision, reason) in items.items()
                if self.last.get(what) != decision]
        self.last = {what: decision for what, (decision, _) in items.items()}
        with self.db:
            self.db.executemany("INSERT INTO log VALUES (?, ?, ?, ?)", rows)
            self.db.execute("DELETE FROM log WHERE ts < ?", (ts - KEEP_DAYS * 86400,))

    def action(self, ts: int, what: str, action: str, reason: str, result: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO actions VALUES (?, ?, ?, ?, ?)", (ts, what, action, reason, result))
            self.db.execute("DELETE FROM actions WHERE ts < ?", (ts - KEEP_DAYS * 86400,))
        _LOGGER.info("%s: %s, %s (%s)", what, action, result, reason)

    def actions(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT ts, what, action, reason, result FROM actions ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,))
        return [dict(zip(("ts", "what", "action", "reason", "result"), row)) for row in rows]

    def record_climate(self, ts: int, entities: list[str], states: dict[str, dict[str, Any]]) -> None:
        rows = []
        if self.seen and ts - self.seen > 5 * INTERVAL:  # we were not looking: no guess about that time
            rows = [(self.seen, e, "unavailable", None, None) for e in entities]
            self.climate.clear()
        for entity in entities:
            item = states.get(entity) or {}
            attributes = item.get("attributes") or {}
            now = (item.get("state") or "unavailable", attributes.get("hvac_action"), attributes.get("current_temperature"))
            if self.climate.get(entity) != now:
                self.climate[entity] = now
                rows.append((ts, entity, *now))
        with self.db:
            self.db.executemany("INSERT INTO climate VALUES (?, ?, ?, ?, ?)", rows)
            self.db.execute("INSERT OR REPLACE INTO seen VALUES (1, ?)", (ts,))
            self.db.execute("DELETE FROM climate WHERE ts < ?", (ts - KEEP_DAYS * 86400,))
        self.seen = ts

    def climate_rows(self, entity: str, start: float) -> list[dict[str, Any]]:
        """Shaped like the recorder's answer; begins with the state that was in effect at `start`."""
        first = self.db.execute("SELECT MAX(ts) FROM climate WHERE entity = ? AND ts <= ?", (entity, int(start))).fetchone()[0]
        rows = self.db.execute("SELECT ts, state, action, temp FROM climate WHERE entity = ? AND ts >= ? ORDER BY ts, rowid",
                               (entity, first if first is not None else int(start)))
        return [{"state": state, "last_updated": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
                 "attributes": {"hvac_action": action, "current_temperature": temp}} for ts, state, action, temp in rows]

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT ts, what, decision, reason FROM log ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,))
        return [dict(zip(("ts", "what", "decision", "reason"), row)) for row in rows]


class App:
    def __init__(self) -> None:
        self.store = Store(DATA / "settings.json", DATA / "options.json")
        self.log = Log(DATA / "heating.db")
        self.memory = Memory()
        self.control_path = DATA / "control.json"
        try:
            self.controller = Controller(json.loads(self.control_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self.controller = Controller()
        self.safety = ""
        self.values_path = DATA / "values.json"
        try:
            saved = json.loads(self.values_path.read_text(encoding="utf-8"))
            if "values" in saved:
                self.memory = Memory(values=saved["values"], rest=saved["rest"], deaf=saved["deaf"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        resume(self.store.settings, self.memory, self.controller.data["kept"].get("left", {}), time.time())
        self.learn_path = DATA / "learn.json"
        try:
            self.learner = Learner(json.loads(self.learn_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self.learner = Learner()
        self.ha: HomeAssistant | None = None
        self.zone: ZoneInfo | None = None
        self.states: dict[str, dict[str, Any]] = {}
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.lock = asyncio.Lock()
        self.history_lock = asyncio.Lock()
        self.histories: dict[int | tuple[str, int], tuple[float, dict[str, Any]]] = {}
        self.stages: dict[str, int | None] = {}  # the last known speed of the heat exchanger
        self.fan_lock = asyncio.Lock()
        self.car, self.car_reason, self.car_way = Charger(), "", ""
        self.pumps_path, self.pump_report = DATA / "pumps.json", []
        try:
            self.pump_data = json.loads(self.pumps_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.pump_data = {}
        self.trip_path = DATA / "alarm.json"
        try:
            self.trip = json.loads(self.trip_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.trip = {}

    def climates(self) -> list[str]:
        return [e for e in history.entities(self.store.settings) if e.startswith("climate.")]

    async def update(self) -> None:
        async with self.lock:
            try:
                if self.zone is None:
                    self.zone = ZoneInfo(await self.ha.time_zone())
                self.states = await self.ha.states()
                watch_values(self.store.settings, self.states, datetime.now(self.zone), self.memory.values)
                self.result = plan(self.learner.applied(self.store.settings), self.states, datetime.now(self.zone), self.memory)
                safety = {"values": self.memory.values, "rest": self.memory.rest, "deaf": self.memory.deaf}
                if (text := json.dumps(safety)) != self.safety:  # what protects the heaters survives a restart
                    self.save(self.values_path, safety)
                    self.safety = text
                self.log.record(int(time.time()), decisions(self.result))
                if self.learner.observe(self.store.settings, self.states, time.time(), self.result["grid"]):
                    self.save(self.learn_path, self.learner.data)
                self.log.record_climate(int(time.time()), self.climates(), self.states)
                await self.guard_water()
                await self.run_pumps()
                if self.store.settings["control"]["enabled"]:
                    await self.act()
                elif self.controller.pause():
                    self.save_control()
                    await self.release(self.states, "отправлено, управление выключено")
                self.error = None
            except HAError as err:
                self.error = str(err)
                _LOGGER.warning("%s", err)
            except Exception:  # the loop must survive one bad reading
                self.error = "Ошибка расчёта, подробности в журнале аддона"
                _LOGGER.exception("Planning failed")

    async def run_pumps(self) -> None:
        settings, before = self.store.settings, json.dumps(self.pump_data)
        ruled = settings["control"]["enabled"] and settings["control"]["pumps"]
        data = self.pump_data if ruled else copy.deepcopy(self.pump_data)  # shown, but no order is remembered as given
        orders, self.pump_report = pumps.step(settings["pumps"], number(self.states, settings["water"]["temp"]), self.states, datetime.now(self.zone), data)
        if not ruled:
            return
        if json.dumps(data) != before:
            self.save(self.pumps_path, data)
        for o in orders:
            service = "turn_on" if o["on"] else "turn_off"
            await self.send(Target(o["name"], o["entity"], "включить" if o["on"] else "выключить", o["on"],
                                   [(o["entity"].split(".")[0], service, {"entity_id": o["entity"]})], o["reason"]))

    async def guard_water(self) -> None:
        """The emergency cut-off of the hot water element. It does not ask who is in control."""
        water, entity = (self.result or {}).get("water"), self.store.settings["water"]["ten"]
        if not water or not water["alarm"] or water["running"] is not True:
            return
        await self.send(Target("Горячая вода, ТЭН", entity, "выключить", False, [("switch", "turn_off", {"entity_id": entity})],
                               f"аварийное отключение: {water['alarm']}"))
        self.trip = {"ts": int(time.time()), "why": water["alarm"]}
        self.save(self.trip_path, self.trip)

    async def send(self, target: Target, note: str = "отправлено") -> None:
        try:
            for domain, service, payload in target.calls:
                await self.ha.call_service(domain, service, payload)
            result = note
        except HAError as err:
            result = str(err)
        self.log.action(int(time.time()), target.name, target.wish, target.reason, result)

    async def release(self, states: dict[str, dict[str, Any]], note: str, stopping: bool = False) -> None:
        """Electric heat started here is not left on when nobody looks after it."""
        targets = self.controller.release(self.store.settings, states, time.time(), stopping)
        self.save_control()  # before sending, as in act()
        for target in targets:
            await self.send(target, note)

    @staticmethod
    def save(path: Path, data: dict[str, Any]) -> None:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, path)

    def save_control(self) -> None:
        self.save(self.control_path, self.controller.data)

    async def act(self) -> None:
        before = self.learner.test
        test = self.learner.next_test(self.store.settings, self.result, self.states, datetime.now(self.zone), self.controller.data["manual"])
        if test and test is not before:
            self.save(self.learn_path, self.learner.data)  # the tests of the day are counted across restarts
        orders, events = self.controller.step(self.store.settings, self.result, self.states, time.time(), test)
        for event in events:
            self.log.action(int(time.time()), event["what"], event["action"], event["reason"], event["result"])
        self.save_control()  # before sending: a crash must not make our own change look like somebody else's
        # Off first: it frees power for what is switched on.
        for target in sorted(orders, key=lambda t: t.wish != "выключить"):
            await self.send(target)

    async def loop(self) -> None:
        while True:
            await self.update()
            await asyncio.sleep(INTERVAL)

    def car_ruled(self) -> bool:
        control = self.store.settings["control"]
        return control["enabled"] and control["charger"] and bool(self.store.settings["charger"]["current"])

    async def car_loop(self) -> None:
        """Faster than the plan: the voltage has to be answered before the heat pump drops out."""
        while True:
            if self.car_ruled():
                try:
                    await self.drive_car()
                except HAError as err:
                    _LOGGER.warning("Car charger: %s", err)
                except Exception:
                    _LOGGER.exception("Car charger failed")
            else:
                self.car, self.car_reason = Charger(), ""
            await asyncio.sleep(CAR_INTERVAL)

    async def drive_car(self) -> None:
        settings = self.store.settings
        rules, grid = settings["charger"], settings["grid"]
        names = {"a": rules["current"], "kw": rules["power"], "v": grid[f"volts_{rules['phase']}"], "own_v": rules["volts"], "total": grid["power"],
                 "phase_a": grid[f"amps_{rules['phase']}"]}
        items = await asyncio.gather(*(self.ha.state(e) for e in names.values() if e))
        states = {item["entity_id"]: item for item in items if item}
        self.states.update(states)  # the panel shows what the decision was made on
        now = datetime.now(timezone.utc)
        volts = _lowest(states, (names["v"], names["own_v"]), now)
        squeezed = bool(self.result) and any(not d["want"] and "лимит" in d["reason"] for r in self.result["rooms"] for d in r["devices"])
        before = number(states, names["a"])
        order, why = self.car.step(rules, before, volts, kilowatts(states, names["kw"]) if names["kw"] else None,
                                   kilowatts(states, names["total"]), grid["limit_kw"], squeezed, time.time(),
                                   settings["control"]["manual_hours"] * 3600,
                                   number(states, names["phase_a"]) if names["phase_a"] else None, grid["phase_limit_a"])
        self.car_reason = why
        if order is None:
            return
        way = "down" if order < before else "up"
        await self.set_car(rules["current"], order)
        if way == "down" or way != self.car_way:  # not every step up
            self.log.action(int(time.time()), "Зарядка машины", f"{order:g} А", why, "отправлено")
        self.car_way = way

    async def set_car(self, entity: str, amps: float) -> None:
        domain = entity.split(".")[0]
        if domain == "select":
            options = (self.states.get(entity) or {}).get("attributes", {}).get("options") or []
            option = next((o for o in options if re.sub(r"[^0-9.]", "", str(o)) == f"{amps:g}"), None)
            if option is None:
                raise HAError(f"у зарядки нет тока {amps:g} А")
            await self.ha.call_service(domain, "select_option", {"entity_id": entity, "option": option})
        else:
            await self.ha.call_service(domain, "set_value", {"entity_id": entity, "value": amps})

    async def park_car(self) -> None:
        """Nobody watches the voltage while the add-on is stopped."""
        rules = self.store.settings["charger"]
        now_a = number(self.states, rules["current"])
        if self.car_ruled() and now_a is not None and now_a > rules["min_a"]:
            try:
                await self.set_car(rules["current"], rules["min_a"])
            except HAError as err:
                _LOGGER.warning("Could not lower the car's current: %s", err)

    def phases(self) -> list[dict[str, Any]]:
        grid = self.store.settings["grid"]
        rows = [{"name": p.upper(), "volts": number(self.states, grid[f"volts_{p}"]), "amps": number(self.states, grid[f"amps_{p}"]),
                 "kw": kilowatts(self.states, grid[f"phase_{p}"]) if grid[f"phase_{p}"] else None} for p in "abc"]
        missing, total = [r for r in rows if r["kw"] is None], kilowatts(self.states, grid["power"]) if grid["power"] else None
        if len(missing) == 1 and total is not None:  # the meter gives the total and two phases
            missing[0]["kw"] = total - sum(r["kw"] for r in rows if r["kw"] is not None)
        return [r for r in rows if any(r[k] is not None for k in ("volts", "amps", "kw"))]

    def car_report(self) -> dict[str, Any] | None:
        rules = self.store.settings["charger"]
        if not rules["current"]:
            return None
        return {"amps": number(self.states, rules["current"]), "kw": kilowatts(self.states, rules["power"]) if rules["power"] else None,
                "volts": number(self.states, rules["volts"]) if rules["volts"] else None,
                "phase": rules["phase"].upper(), "min_a": rules["min_a"], "max_a": rules["max_a"], "low_v": rules["low_v"],
                "ruled": self.car_ruled(), "reason": self.car_reason}

    def log_settings(self) -> None:
        """What is ruled from the start, so that the add-on's log shows whether imported settings were taken."""
        s = self.store.settings
        water, car, control = s["water"], s["charger"], s["control"]
        _LOGGER.info("HeatAI %s: control %s, %d rooms, limit %s kW", VERSION,
                     "on" if control["enabled"] else "off", len(s["rooms"]), s["grid"]["limit_kw"])
        _LOGGER.info("Hot water: %s, element %s, at night below %s, cut-off at %s (%s)", "ruled" if control["water"] else "not ruled",
                     water["ten"] or "-", water["night_below"], water["alarm"], "on" if water["alarm_on"] else "off")
        _LOGGER.info("Car: %s, %s, %s-%s A, phase %s not below %s V, lowered from %s V", "ruled" if control["charger"] else "not ruled",
                     car["current"] or "-", car["min_a"], car["max_a"], car["phase"], car["low_v"], car["low_v"] + car["spare_v"])
        if self.store.error:
            _LOGGER.warning("Settings: %s", self.store.error)

    async def run(self, app: web.Application):
        self.log_settings()
        async with aiohttp.ClientSession() as session:
            self.ha = HomeAssistant(session)
            tasks = [asyncio.create_task(self.loop()), asyncio.create_task(self.car_loop())]
            yield
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await self.park_car()
            if self.store.settings["control"]["enabled"]:
                try:
                    await self.release(await self.ha.states(), "отправлено перед остановкой", stopping=True)
                except HAError as err:
                    _LOGGER.warning("Could not release the devices: %s", err)

    async def status(self, _: web.Request) -> web.Response:
        return web.json_response({
            "version": VERSION, "error": self.error or self.store.error,
            "plan": self.result, "banya": self.store.settings["banya"]["occupied"], "log": self.log.recent(), "actions": self.log.actions(),
            "control": self.store.settings["control"]["enabled"],
            "water_trip": self.trip, "pumps": {"ruled": self.store.settings["control"]["pumps"], "items": self.pump_report}, "phases": self.phases(), "car": self.car_report(),
            "views": self.views(), "english": self.store.settings["english"],
            "fans": fans.report(self.store.settings, self.states, self.stages),
            "learned": self.learner.report(self.store.settings),
            "manual": {e: t for e, t in self.controller.data["manual"].items() if t > time.time()},
        })

    def views(self) -> list[dict[str, Any]]:
        """The display-only screens with live states."""
        out = []
        for view in self.store.settings["views"]:
            groups = []
            for group in view["groups"]:
                items = []
                for item in group["items"]:
                    state = self.states.get(item["entity"])
                    attributes = (state or {}).get("attributes") or {}
                    items.append({**item, "name": item["name"] or attributes.get("friendly_name") or item["entity"],
                                  "state": state.get("state") if state else None, "unit": attributes.get("unit_of_measurement") or "",
                                  "since": (state or {}).get("last_changed"), "temperature": attributes.get("current_temperature"),
                                  "target": attributes.get("temperature"), "class": attributes.get("device_class") or ""})
                groups.append({**group, "items": items})
            out.append({**view, "groups": groups})
        return out

    async def get_views(self, _: web.Request) -> web.Response:
        """A day of history for everything on those screens."""
        items = [i for v in self.store.settings["views"] for g in v["groups"] for i in g["items"]]
        async with self.history_lock:
            made, result = self.histories.get(-1, (0.0, {}))
            if time.time() - made > HISTORY_AGE or result.get("ids") != sorted({i["entity"] for i in items}):
                end = datetime.now(timezone.utc)
                start, ids = end - timedelta(hours=24), sorted({i["entity"] for i in items})
                try:
                    rows = await self.ha.history(ids, start, end) if ids else {}
                except HAError as err:
                    return web.json_response({"error": str(err)}, status=502)
                result = {"ids": ids, "from": round(start.timestamp()), "to": round(end.timestamp()),
                          "items": {i["entity"]: history.view(i, rows, start.timestamp(), end.timestamp()) for i in items}}
                self.histories[-1] = (time.time(), result)
        return web.json_response(result)

    async def get_history(self, request: web.Request) -> web.Response:
        hours = int(request.query.get("hours", "24")) if request.query.get("hours", "24").isdigit() else 24
        if hours not in history.HOURS:
            hours = 24
        async with self.history_lock:  # one recorder query at a time, shared by all open panels
            made, result = self.histories.get(hours, (0.0, {}))
            if time.time() - made > HISTORY_AGE:
                settings, end = self.store.settings, datetime.now(timezone.utc)
                start, ids = end - timedelta(hours=hours), history.entities(settings)
                try:
                    rows = await self.ha.history(ids, start, end) if ids else {}
                except HAError as err:
                    return web.json_response({"error": str(err)}, status=502)
                for entity in self.climates():
                    if not rows.get(entity):
                        rows[entity] = self.log.climate_rows(entity, start.timestamp())
                result = await asyncio.to_thread(history.build, settings, rows, start.timestamp(), end.timestamp())
                self.histories[hours] = (time.time(), result)
        return web.json_response(result)

    async def get_fan_history(self, request: web.Request) -> web.Response:
        hours = int(request.query.get("hours", "24")) if request.query.get("hours", "24").isdigit() else 24
        if hours not in history.HOURS:
            hours = 24
        async with self.history_lock:
            made, result = self.histories.get(("fans", hours), (0.0, {}))
            if time.time() - made > HISTORY_AGE:
                settings, end = self.store.settings, datetime.now(timezone.utc)
                start, ids = end - timedelta(hours=hours), fans.entities(settings)
                try:
                    rows = await self.ha.history(ids, start, end) if ids else {}
                except HAError as err:
                    return web.json_response({"error": str(err)}, status=502)
                result = await asyncio.to_thread(fans.build, settings, rows, start.timestamp(), end.timestamp())
                self.histories[("fans", hours)] = (time.time(), result)
        return web.json_response(result)

    async def press_fan(self, request: web.Request) -> web.Response:
        """{"name", "action"}: a person pressed a button. Works whether or not HeatAI controls the heating."""
        try:
            body = await request.json()
            action = str(body["action"])
            fan = next(f for f in self.store.settings["fans"] if f["name"] == body["name"])
        except (ValueError, KeyError, TypeError, StopIteration):
            return web.json_response({"error": "Неверный запрос"}, status=400)
        words = {"on": "включить", "off": "выключить", "speed": "следующая скорость"}
        async with self.fan_lock:  # two presses in a row would start and stop the same unit
            try:
                self.states = await self.ha.states()  # not a minute old: the same button starts and stops
                domain, service, data = fans.command(fan, action, self.states)
                await self.ha.call_service(domain, service, data)
                result = "отправлено"
                for _ in range(6):  # until it shows
                    await asyncio.sleep(2)
                    self.states = await self.ha.states()
                    now = next(f for f in fans.report(self.store.settings, self.states, self.stages) if f["name"] == fan["name"])
                    if action in ("on", "off") and now["on"] is (action == "on") or action == now.get("mode") or action == "Turbo" and now.get("turbo"):
                        result = "выполнено"
                    elif action == "speed":  # there is nothing to compare with but the power
                        await asyncio.sleep(2)
                        self.states = await self.ha.states()
                    else:
                        continue
                    break
                else:
                    if fan["kind"] == "exchanger":
                        result = "не отвечает"
            except ValueError as err:
                return web.json_response({"error": f"{fan['name']}: {err}"}, status=409)
            except HAError as err:
                result = str(err)
            self.log.action(int(time.time()), fan["name"], words.get(action, action), "кнопка в панели", result)
        self.histories = {k: v for k, v in self.histories.items() if not isinstance(k, tuple)}
        return web.json_response({"result": result, "ok": result in ("отправлено", "выполнено")})

    async def get_settings(self, _: web.Request) -> web.Response:
        entities = [{"id": e, "name": (s.get("attributes") or {}).get("friendly_name", ""), "state": s.get("state")}
                    for e, s in sorted(self.states.items())
                    if e.split(".")[0] in ("sensor", "climate", "switch", "binary_sensor", "number", "input_number", "calendar", "input_boolean", "select")]
        return web.json_response({"settings": self.store.settings, "entities": entities})

    async def switch_control(self, request: web.Request) -> web.Response:
        try:
            enabled = (await request.json())["enabled"] is True
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "Неверный запрос"}, status=400)
        async with self.lock:
            settings = copy.deepcopy(self.store.settings)
            if settings["control"]["enabled"] != enabled:
                settings["control"]["enabled"] = enabled
                self.store.save(settings)
                self.log.action(int(time.time()), "HeatAI", "управление включено" if enabled else "только наблюдение", "переключатель в панели", "готово")
        await self.update()
        return web.json_response({"ok": True})

    async def presence(self, request: web.Request) -> web.Response:
        """{"name": room, or "" for the bathhouse, "occupied": bool}. Changes only the add-on's own settings."""
        settings = copy.deepcopy(self.store.settings)
        try:
            body = await request.json()
            name, occupied = body["name"], body["occupied"] is True
            target = next(r for r in settings["rooms"] if r["name"] == name) if name else settings["banya"]
        except (ValueError, KeyError, TypeError, StopIteration):
            return web.json_response({"error": "Нет такого переключателя"}, status=400)
        target["occupied"] = occupied
        self.store.save(settings)
        await self.update()
        return web.json_response({"ok": True})

    async def set_limit(self, request: web.Request) -> web.Response:
        """{"limit_kw": number}: the grid limit, set from the main screen."""
        settings = copy.deepcopy(self.store.settings)
        try:
            settings["grid"]["limit_kw"] = float((await request.json())["limit_kw"])
            self.store.save(settings)
        except Invalid as err:
            return web.json_response({"error": str(err)}, status=400)
        except (ValueError, KeyError, TypeError):
            return web.json_response({"error": "Лимит сети: нужно число"}, status=400)
        await self.update()
        return web.json_response({"ok": True})

    async def save_settings(self, request: web.Request) -> web.Response:
        try:
            self.store.save(await request.json())
        except (Invalid, json.JSONDecodeError) as err:
            return web.json_response({"error": str(err)}, status=400)
        self.memory = Memory(values=self.memory.values, rest=self.memory.rest, deaf=self.memory.deaf)
        self.histories.clear()
        await self.update()
        return web.json_response({"settings": self.store.settings})


@web.middleware
async def ingress_only(request: web.Request, handler):
    if request.remote not in INGRESS and not os.environ.get("HEATING_DEV"):
        raise web.HTTPForbidden()
    response = await handler(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _lowest(states: dict[str, dict[str, Any]], entities: tuple[str, ...], now: datetime) -> float | None:
    """The lower of the fresh voltages: the charger's own meter answers faster and sees the loss in its cable too."""
    seen = [number(states, e) for e in entities if e and not _stale(states.get(e), now)]
    return min((v for v in seen if v is not None and v > 100), default=None)  # an idle charger may report 0


def _stale(item: dict[str, Any] | None, now: datetime) -> bool:
    """A meter that has not reported for minutes: its last voltage says nothing."""
    stamp = (item or {}).get("last_reported") or (item or {}).get("last_updated")
    return bool(stamp) and (now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds() > 180


def make_app() -> web.Application:
    state = App()
    app = web.Application(middlewares=[ingress_only], client_max_size=2**20)
    app.cleanup_ctx.append(state.run)

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC / "index.html")

    app.router.add_get("/", index)
    app.router.add_get("/api/status", state.status)
    app.router.add_get("/api/history", state.get_history)
    app.router.add_get("/api/views", state.get_views)
    app.router.add_get("/api/fans", state.get_fan_history)
    app.router.add_post("/api/fans", state.press_fan)
    app.router.add_get("/api/settings", state.get_settings)
    app.router.add_post("/api/settings", state.save_settings)
    app.router.add_post("/api/control", state.switch_control)
    app.router.add_post("/api/presence", state.presence)
    app.router.add_post("/api/limit", state.set_limit)
    app.router.add_static("/static/", STATIC)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    web.run_app(make_app(), port=8099, print=None)
