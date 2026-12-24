"""Heating add-on: reads Home Assistant every minute, plans, shows the plan. Controls nothing."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

from config import Invalid, Store
from engine import Memory, decisions, plan
from ha import HAError, HomeAssistant

_LOGGER = logging.getLogger("heating")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
STATIC = Path(__file__).parent / "static"
INGRESS = {"172.30.32.2"}  # the Supervisor's ingress proxy; nothing else may open the panel
INTERVAL = 60
KEEP_DAYS = 30
SAMPLE = 300


class Log:
    """Every change of a decision, so the plan can be compared with what really happened."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS log (ts INTEGER, what TEXT, decision TEXT, reason TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS log_ts ON log (ts)")
        self.db.execute("CREATE TABLE IF NOT EXISTS temps (ts INTEGER, room TEXT, value REAL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS temps_ts ON temps (ts)")
        self.last: dict[str, str] = {}
        self.sampled = 0

    def record(self, ts: int, items: dict[str, tuple[str, str]]) -> None:
        rows = [(ts, what, decision, reason) for what, (decision, reason) in items.items()
                if self.last.get(what) != decision]
        self.last = {what: decision for what, (decision, _) in items.items()}
        with self.db:
            self.db.executemany("INSERT INTO log VALUES (?, ?, ?, ?)", rows)
            self.db.execute("DELETE FROM log WHERE ts < ?", (ts - KEEP_DAYS * 86400,))

    def sample(self, ts: int, rooms: list[dict[str, Any]]) -> None:
        if ts - self.sampled < SAMPLE:
            return
        self.sampled = ts
        with self.db:
            self.db.executemany("INSERT INTO temps VALUES (?, ?, ?)",
                                [(ts, r["name"], r["temperature"]) for r in rooms if r["temperature"] is not None])
            self.db.execute("DELETE FROM temps WHERE ts < ?", (ts - KEEP_DAYS * 86400,))

    def temperatures(self, since: int) -> dict[str, list[list[float]]]:
        out: dict[str, list[list[float]]] = {}
        for ts, room, value in self.db.execute("SELECT ts, room, value FROM temps WHERE ts >= ? ORDER BY ts", (since,)):
            out.setdefault(room, []).append([ts, value])
        return out

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT ts, what, decision, reason FROM log ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,))
        return [dict(zip(("ts", "what", "decision", "reason"), row)) for row in rows]


class App:
    def __init__(self) -> None:
        self.store = Store(DATA / "settings.json", DATA / "options.json")
        self.log = Log(DATA / "heating.db")
        self.memory = Memory()
        self.ha: HomeAssistant | None = None
        self.zone: ZoneInfo | None = None
        self.states: dict[str, dict[str, Any]] = {}
        self.result: dict[str, Any] | None = None
        self.error: str | None = None
        self.lock = asyncio.Lock()

    async def update(self) -> None:
        async with self.lock:
            try:
                if self.zone is None:
                    self.zone = ZoneInfo(await self.ha.time_zone())
                self.states = await self.ha.states()
                self.result = plan(self.store.settings, self.states, datetime.now(self.zone), self.memory)
                self.log.record(int(time.time()), decisions(self.result))
                self.log.sample(int(time.time()), self.result["rooms"])
                self.error = None
            except HAError as err:
                self.error = str(err)
                _LOGGER.warning("%s", err)
            except Exception:  # the loop must survive one bad reading
                self.error = "Ошибка расчёта, подробности в журнале аддона"
                _LOGGER.exception("Planning failed")

    async def loop(self) -> None:
        while True:
            await self.update()
            await asyncio.sleep(INTERVAL)

    async def run(self, app: web.Application):
        async with aiohttp.ClientSession() as session:
            self.ha = HomeAssistant(session)
            task = asyncio.create_task(self.loop())
            yield
            task.cancel()

    async def status(self, _: web.Request) -> web.Response:
        return web.json_response({
            "version": os.environ.get("HEATING_VERSION", "dev"), "error": self.error or self.store.error,
            "plan": self.result, "log": self.log.recent(),
            "history": self.log.temperatures(int(time.time()) - 86400),
        })

    async def get_settings(self, _: web.Request) -> web.Response:
        entities = [{"id": e, "name": (s.get("attributes") or {}).get("friendly_name", ""), "state": s.get("state")}
                    for e, s in sorted(self.states.items())
                    if e.split(".")[0] in ("sensor", "climate", "switch", "binary_sensor", "number", "input_number")]
        return web.json_response({"settings": self.store.settings, "entities": entities})

    async def save_settings(self, request: web.Request) -> web.Response:
        try:
            self.store.save(await request.json())
        except (Invalid, json.JSONDecodeError) as err:
            return web.json_response({"error": str(err)}, status=400)
        self.memory = Memory()
        await self.update()
        return web.json_response({"settings": self.store.settings})


@web.middleware
async def ingress_only(request: web.Request, handler):
    if request.remote not in INGRESS and not os.environ.get("HEATING_DEV"):
        raise web.HTTPForbidden()
    response = await handler(request)
    response.headers["Cache-Control"] = "no-cache"
    return response


def make_app() -> web.Application:
    state = App()
    app = web.Application(middlewares=[ingress_only], client_max_size=2**20)
    app.cleanup_ctx.append(state.run)

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC / "index.html")

    app.router.add_get("/", index)
    app.router.add_get("/api/status", state.status)
    app.router.add_get("/api/settings", state.get_settings)
    app.router.add_post("/api/settings", state.save_settings)
    app.router.add_static("/static/", STATIC)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    web.run_app(make_app(), port=8099, print=None)
