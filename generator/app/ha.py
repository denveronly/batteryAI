"""Read-only Home Assistant client. There is deliberately no way to call a service from here."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp

# s6-overlay does not pass the container environment to CMD, only through these files.
S6_ENV_DIRS = ("/run/s6/container_environment", "/var/run/s6/container_environment")


class HAError(Exception):
    pass


def find_token() -> str:
    for name in ("SUPERVISOR_TOKEN", "HA_TOKEN"):
        if os.environ.get(name):
            return os.environ[name].strip()
    for directory in S6_ENV_DIRS:
        try:
            return Path(directory, "SUPERVISOR_TOKEN").read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return ""


class HomeAssistant:
    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        # HA_URL / HA_TOKEN allow running outside the Supervisor for development.
        url = os.environ.get("HA_URL", "").rstrip("/")
        self._api = (url or "http://supervisor/core") + "/api"
        self._ws = url + "/api/websocket" if url else "http://supervisor/core/websocket"
        self._token = find_token()
        self._headers = {"Authorization": f"Bearer {self._token}"}

    async def _json(self, method: str, path: str, timeout: int = 20, **kwargs: Any) -> Any:
        try:
            async with self._session.request(method, self._api + path, headers=self._headers,
                                             timeout=aiohttp.ClientTimeout(total=timeout), **kwargs) as response:
                if response.status != 200:
                    raise HAError(f"Home Assistant ответил HTTP {response.status}")
                return json.loads(await response.text())
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise HAError(f"Нет связи с Home Assistant: {err or type(err).__name__}") from err

    async def states(self, entities: list[str]) -> dict[str, str]:
        """One light request instead of all entities of the house."""
        template = "{% set out = namespace(d={}) %}{% for e in " + json.dumps(entities) + \
                   " %}{% set out.d = dict(out.d, **{e: states(e)}) %}{% endfor %}{{ out.d | to_json }}"
        return await self._json("POST", "/template", json={"template": template})

    async def history(self, entities: list[str], start: datetime, end: datetime) -> dict[str, list[tuple[float, str]]]:
        query = urlencode({"filter_entity_id": ",".join(entities), "end_time": end.isoformat(),
                           "significant_changes_only": "0"}) + "&minimal_response&no_attributes"
        rows = await self._json("GET", f"/history/period/{quote(start.isoformat())}?{query}", timeout=120)
        out: dict[str, list[tuple[float, str]]] = {}
        for item in rows:
            if item:
                out[item[0]["entity_id"]] = [
                    (datetime.fromisoformat((r.get("last_updated") or r["last_changed"]).replace("Z", "+00:00")).timestamp(), r["state"])
                    for r in item]
        return out

    async def statistics(self, entities: list[str], start: datetime) -> dict[str, list[dict[str, Any]]]:
        """Hourly long-term statistics; Home Assistant never deletes these."""
        try:
            async with self._session.ws_connect(self._ws, max_msg_size=0, timeout=aiohttp.ClientWSTimeout(ws_close=10)) as ws:
                async with asyncio.timeout(120):
                    await ws.receive_json()
                    await ws.send_json({"type": "auth", "access_token": self._token})
                    if (await ws.receive_json()).get("type") != "auth_ok":
                        raise HAError("Home Assistant не принял ключ доступа")
                    await ws.send_json({"id": 1, "type": "recorder/statistics_during_period", "start_time": start.isoformat(),
                                        "statistic_ids": entities, "period": "hour", "types": ["mean", "min", "max", "state"]})
                    while (answer := await ws.receive_json()).get("id") != 1:
                        pass
        except (aiohttp.ClientError, asyncio.TimeoutError, TypeError, ValueError) as err:
            raise HAError(f"Статистика недоступна: {err or type(err).__name__}") from err
        if not answer.get("success"):
            raise HAError(f"Статистика недоступна: {answer.get('error')}")
        return answer["result"]

    async def time_zone(self) -> str:
        return (await self._json("GET", "/config")).get("time_zone") or "UTC"
