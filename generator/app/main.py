"""GeneratorAI: collects what the generator did and shows hours, fuel, cost, imbalance and events. Read-only."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

import model
import price
from config import ENTITIES, PROFILES, Invalid, Store
from db import Database
from ha import HAError, HomeAssistant

_LOGGER = logging.getLogger("generator")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
STATIC = Path(__file__).parent / "static"
INGRESS = {"172.30.32.2"}  # the Supervisor's ingress proxy; nothing else may open the panel
LIVE_S, SAMPLE_S, STATS_S, PRICE_S = 10, 60, 600, 12 * 3600
BACKFILL_DAYS = 10
STAT_NAMES = ("hours", "energy", "fuel", "rpm", "p", "a1", "a2", "a3")
SAMPLE_NAMES = ("rpm", "energy", "fuel", "hz", "v1", "v2", "v3", "a1", "a2", "a3", "p", "p1", "p2", "p3", "dp", "dp1", "dp2", "dp3")


def _version() -> str:
    given = os.environ.get("GENERATOR_VERSION", "")
    if given and given != "dev":
        return given
    for path in (Path(__file__).with_name("addon_config.yaml"), Path(__file__).parents[1] / "config.yaml"):
        if path.is_file() and (found := re.search(r'^version:\s*"?([^"\s]+)', path.read_text(encoding="utf-8"), re.M)):
            return found[1]
    return "dev"


VERSION = _version()


class App:
    def __init__(self) -> None:
        self.store = Store(DATA / "settings.json")
        self.db = Database(DATA / "generator.db")
        self.zone: Any = timezone.utc
        self.live: dict[str, str] = {}
        self.live_ts = 0.0
        self.errors: dict[str, str] = {}
        self.scanned = 0.0

    # Collecting -------------------------------------------------------------
    async def run(self, _: web.Application):
        async with aiohttp.ClientSession() as session:
            self.session, self.ha = session, HomeAssistant(session)
            tasks = [asyncio.create_task(self.every(name, seconds, work)) for name, seconds, work in (
                ("live", LIVE_S, self.read_live), ("history", SAMPLE_S, self.read_history),
                ("statistics", STATS_S, self.read_statistics), ("price", PRICE_S, self.read_price))]
            yield
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def every(self, name: str, seconds: int, work) -> None:
        while True:
            pause = seconds
            try:
                await work()
                self.errors.pop(name, None)
            except (HAError, aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                text = str(err) or type(err).__name__
                if self.errors.get(name) != text:
                    _LOGGER.warning("%s: %s", name, text)
                self.errors[name] = text
                pause = min(seconds, 600)
            except Exception as err:  # one bad reading must not stop collecting for good
                _LOGGER.exception("%s", name)
                self.errors[name] = f"Внутренняя ошибка: {type(err).__name__}"
            await asyncio.sleep(pause)

    def entity(self, name: str) -> str:
        return self.store.data["entities"][name]

    async def read_live(self) -> None:
        if self.zone is timezone.utc:
            self.zone = ZoneInfo(await self.ha.time_zone())
        found = await self.ha.states([e for e in self.store.data["entities"].values() if e])
        self.live = {name: found.get(self.entity(name), "unknown") for name in ENTITIES}
        self.live_ts = time.time()

    async def read_history(self) -> None:
        """Runs and minute samples come from the recorder, so a restart of the add-on leaves no hole."""
        now = time.time()
        newest = next(iter(self.db.runs(1)), None)
        if newest and not newest["end"]:
            since = max(now - BACKFILL_DAYS * 86400, newest["start"] - 60)
        else:  # nothing before the end of the last run can change; after a full scan the last hour is enough
            since = max(now - BACKFILL_DAYS * 86400, newest["ended"] if newest else 0, self.scanned - 3600)
        names = {n: self.entity(n) for n in SAMPLE_NAMES if self.entity(n)}
        state = self.entity("engine_state")
        start = since
        rows: list[tuple[float, str]] = []
        while start < now:  # in days, so that the first reading does not load the recorder with everything at once
            end = min(start + 86400, now)
            got = await self.ha.history([state], *(datetime.fromtimestamp(t, timezone.utc) for t in (start, end)))
            rows += got.get(state, [])
            start = end
        found = model.runs(rows, now)
        self.db.put_runs(found, since)
        for run in found:
            a, b = run["start"], run.get("ended") or now
            have = self.db.samples(a, b)
            if have and run["end"] and b - have[-1]["ts"] < 180:
                continue
            a = max(a, have[-1]["ts"] - 60) if have else a
            got = await self.ha.history(sorted(set(names.values())), datetime.fromtimestamp(a - 1, timezone.utc), datetime.fromtimestamp(b, timezone.utc))
            self.db.put_samples(model.resample(got, names, a, b))
        self.scanned = now

    async def read_statistics(self) -> None:
        last = self.db.last_stat()
        start = datetime.fromtimestamp(last - 86400, timezone.utc) if last else datetime(2020, 1, 1, tzinfo=timezone.utc)
        ids = {name: self.entity(name) for name in STAT_NAMES if self.entity(name)}
        found = await self.ha.statistics(sorted(set(ids.values())), start)
        for name, entity in ids.items():
            self.db.put_stats(name, found.get(entity, []))

    async def read_price(self) -> None:
        value, page_day = await price.fetch(self.session)
        self.db.put_price(datetime.now(self.zone).strftime("%Y-%m-%d"), value, page_day)

    # Working out ------------------------------------------------------------
    def price_on(self, day: str) -> float | None:
        settings = self.store.data
        if settings["price_mode"] == "manual":
            return settings["price_manual"]
        found = None
        for when, value, _ in self.db.prices():
            if found is None or when <= day:  # before the first known price, the first known one
                found = value
        return round(found - settings["price_discount"], 2) if found else None

    def figures(self) -> dict[str, Any]:
        settings, profile = self.store.data, self.store.profile
        line = model.sheet_line(profile["sheet"])
        stats = self.db.stats()
        hours = model.hourly(stats)
        edges = model.fuel_edges(hours)  # finished hours only, so that a refuel keeps its time
        hours = model.hourly(model.with_live(stats, {n: model.number(self.live.get(n)) for n in STAT_NAMES}, self.live_ts))
        found = model.calibrate(edges, settings["tank_l"], line)
        full = model.full_to_full(edges, self.db.refuels(), line)
        measured = (full or found)["ratio"] if settings["fuel_basis"] == "gauge" else None
        return {"line": line, "hours": hours, "edges": edges, "calibration": found, "full": full, "ratio": measured or 1.0,
                "basis": "sheet" if not measured else "full" if full else "gauge"}

    def today(self) -> str:
        return datetime.now(self.zone).strftime("%Y-%m-%d")

    async def get_state(self, _: web.Request) -> web.Response:
        settings, profile, f = self.store.data, self.store.profile, self.figures()
        live = {name: value if name in ("engine_state", "mode", "coolant", "oil", "charger") else model.number(value) for name, value in self.live.items()}
        fresh = time.time() - self.live_ts < 60 and bool(self.live)
        known = fresh and str(live.get("engine_state", "")).lower() not in model.NO_DATA
        running = known and (live.get("rpm") or 0) > model.RUN_RPM
        kw = live.get("p") or 0.0
        runs = self.db.runs()
        cost_price = self.price_on(self.today())
        total_h, total_kwh = sum(r["run"] for r in f["hours"]), sum(r["kwh"] for r in f["hours"])
        mean_kw = total_kwh / total_h if total_h else 0.0
        fuel = model.fuel_now(live.get("fuel"), f["edges"], f["hours"], settings["tank_l"], f["line"], f["ratio"]) if known else None
        load = kw if running and kw else mean_kw
        l_h = model.litres(1, load, f["line"], f["ratio"])
        due = model.service_due(live.get("hours"), settings, profile)
        amps = [live.get(f"a{i}") for i in (1, 2, 3)]
        off = model.imbalance(amps) if running else None
        days = model.by_day(f["hours"], self.zone, f["line"], f["ratio"], self.price_on)
        mean_l_h = model.litres(total_h, total_kwh, f["line"], f["ratio"]) / total_h if total_h else 0
        prices = self.db.prices()
        out = {
            "version": VERSION, "profile": {**profile, "id": settings["profile"]}, "live": live, "known": known, "running": running,
            "errors": self.errors, "imbalance": off, "imbalance_warn": settings["imbalance_warn"], "fuel": fuel, "tank": settings["tank_l"],
            "left_h": round(fuel["litres"] / l_h, 1) if fuel and l_h else None, "left_kw": round(load, 1),
            "now_l_h": round(l_h, 1) if running else None, "basis": f["basis"],
            "price": {"value": cost_price, "mode": settings["price_mode"], "discount": settings["price_discount"],
                      "page_day": prices[-1][2] if prices else None, "url": price.URL},
            "cost": model.hour_cost(mean_l_h, mean_kw, cost_price, settings) if total_h else None,
            "service": due, "days": days, "runs": [self.summary(r) for r in runs[:100]],
            "today": self.today(),
        }
        out["notes"] = self.notes(out)
        return web.json_response(out)

    def summary(self, run: dict[str, Any]) -> dict[str, Any]:
        rows = self.db.samples(run["start"], run.get("ended") or time.time())
        out = {**run, "a": [max((r.get(f"a{i}") or 0 for r in rows), default=None) for i in (1, 2, 3)],
               "p": max((r.get("p") or 0 for r in rows), default=None)}
        energy = [r["energy"] for r in rows if r.get("energy") is not None]
        out["kwh"] = round(energy[-1] - energy[0], 1) if energy and energy[-1] >= energy[0] else None
        off = [x for r in rows if (x := model.imbalance([r.get(f"a{i}") for i in (1, 2, 3)]))]
        warn = self.store.data["imbalance_warn"]
        out["imbalance"] = {"mean": round(sum(x["percent"] for x in off) / len(off), 1), "minutes": len(off),
                            "above": sum(x["percent"] >= warn for x in off), "max": max(x["percent"] for x in off)} if off else None
        return out

    def notes(self, s: dict[str, Any]) -> list[dict[str, str]]:
        """Plain rules, worst first. Each one says what was seen, not a guess about the cause."""
        out, live, rated = [], s["live"], s["profile"]["rated_a"]

        def n(value: float) -> str:
            return f"{value:g}".replace(".", ",")

        def add(level: str, text: str) -> None:
            out.append({"level": level, "text": text})
        if not s["known"]:
            add("error", "Нет данных с контроллера генератора: показания ниже могут быть старыми.")
        for name, title in (("oil", "Давление масла"), ("coolant", "Температура охлаждающей жидкости")):
            if s["known"] and live.get(name) not in ("OK", None) and str(live.get(name)).lower() not in model.NO_DATA:
                add("error", f"{title}: контроллер показывает {live[name]}.")
        due = s["service"]
        if due and due["left"] <= 25:
            what = "Первая замена масла и фильтра" if due["first"] else "ТО"
            tail = f"осталось {n(due['left'])} ч" if due["left"] > 0 else f"просрочено на {n(-due['left'])} ч"
            add("warn", f"{what} по паспорту на {n(due['at'])} моточасах: {tail}.")
        amps = [live.get(f"a{i}") or 0 for i in (1, 2, 3)]
        if s["running"] and max(amps) >= rated * 0.85:
            add("warn", f"Фаза L{amps.index(max(amps)) + 1} нагружена на {max(amps) / rated * 100:.0f}% от номинала ({n(max(amps))} из {n(rated)} А).")
        if s["imbalance"] and s["imbalance"]["percent"] >= s["imbalance_warn"]:
            x = s["imbalance"]
            add("warn", f"Перекос фаз {n(x['percent'])}%: L{x['phase']} {'выше' if x['higher'] else 'ниже'} среднего.")
        week = time.time() - 7 * 86400
        drops = [e for r in s["runs"] for e in r["events"] if e["kind"] == "load_drop" and e["ts"] > week]
        if drops:
            add("warn", f"За 7 дней нагрузка пропадала при работающем двигателе: {len(drops)} раз, до {max(e['seconds'] for e in drops)} с.")
        if s["left_h"] is not None and s["left_h"] < 6:
            add("warn", f"Топлива примерно на {n(s['left_h'])} ч при {n(s['left_kw'])} кВт.")
        if live.get("charger") == "Error":
            add("info", "Контроллер показывает Error у зарядного генератора: проверьте, заряжается ли аккумулятор стартера.")
        return out

    async def get_fuel(self, _: web.Request) -> web.Response:
        f, tank, known = self.figures(), self.store.data["tank_l"], self.db.refuels()
        refuels = []
        for edge in reversed(f["edges"]):
            if edge["kind"] == "refuel":
                poured = known.get(edge["ts"])
                percent = edge["to"] - edge["from"]
                refuels.append({"ts": edge["ts"], "from": edge["from"], "to": edge["to"], "gauge_litres": round(percent * tank / 100, 1), "litres": poured,
                                "tank": model.tank_range(edge, poured) if poured else None})
        ratio = f["calibration"]["ratio"]
        points = [[r["ts"], r["fuel"][1]] for r in f["hours"] if r["fuel"][1] is not None]
        return web.json_response({
            "tank": tank, "basis": f["basis"], "calibration": f["calibration"], "full": f["full"], "refuels": refuels,
            "sheet_tank": round(tank / ratio) if ratio else None, "line": f["line"],
            "table": [{"kw": kw, "sheet": round(model.litres(1, kw, f["line"]), 1), "gauge": round(model.litres(1, kw, f["line"], ratio), 1) if ratio else None}
                      for kw in (0, 4, 8, 12, 16)],
            "level": [p for i, p in enumerate(points) if i in (0, len(points) - 1) or p[1] != points[i - 1][1] or p[1] != points[i + 1][1]]})

    async def post_refuel(self, request: web.Request) -> web.Response:
        body = await request.json()
        ts, value = body.get("ts"), body.get("litres")
        if ts not in {e["ts"] for e in self.figures()["edges"] if e["kind"] == "refuel"}:
            raise web.HTTPBadRequest(text="Такой заправки нет")
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 2000):
            raise web.HTTPBadRequest(text="Литры: нужно число от 0 до 2000")
        self.db.put_refuel(ts, value)
        return await self.get_fuel(request)

    async def get_chart(self, request: web.Request) -> web.Response:
        try:
            start, end = float(request.query["from"]), float(request.query["to"])
        except (KeyError, ValueError) as err:
            raise web.HTTPBadRequest(text="Нужны from и to") from err
        rows = self.db.samples(start, min(end, start + 7 * 86400))
        step = max(1, len(rows) // 720 + 1)
        return web.json_response({"rows": rows[::step], "rated_a": self.store.profile["rated_a"]})

    async def get_settings(self, _: web.Request) -> web.Response:
        return web.json_response({"settings": self.store.data, "profiles": {k: v["name"] for k, v in PROFILES.items()}, "values": self.live})

    async def post_settings(self, request: web.Request) -> web.Response:
        before = dict(self.store.data["entities"])
        try:
            self.store.save(await request.json())
        except (Invalid, ValueError, AttributeError) as err:
            raise web.HTTPBadRequest(text=str(err)) from err
        if any(before[n] != self.entity(n) for n in STAT_NAMES):
            self.db.clear_stats()
            await self.read_statistics()
        return await self.get_settings(request)


@web.middleware
async def ingress_only(request: web.Request, handler):
    if request.remote not in INGRESS and not os.environ.get("GENERATOR_DEV"):
        raise web.HTTPForbidden()
    response = await handler(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def make_app() -> web.Application:
    state = App()
    app = web.Application(middlewares=[ingress_only], client_max_size=2**18)
    app["state"] = state
    app.cleanup_ctx.append(state.run)

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC / "index.html")

    app.router.add_get("/", index)
    app.router.add_get("/api/state", state.get_state)
    app.router.add_get("/api/fuel", state.get_fuel)
    app.router.add_post("/api/refuel", state.post_refuel)
    app.router.add_get("/api/chart", state.get_chart)
    app.router.add_get("/api/settings", state.get_settings)
    app.router.add_post("/api/settings", state.post_settings)
    app.router.add_static("/static", STATIC)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _LOGGER.info("GeneratorAI %s", VERSION)
    web.run_app(make_app(), port=8099, access_log=None)
