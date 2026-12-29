"""Home Assistant REST client. call_service is used only while control is enabled in the settings."""

from __future__ import annotations

import asyncio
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
        self._api = os.environ.get("HA_URL", "http://supervisor/core").rstrip("/") + "/api"
        self._headers = {"Authorization": f"Bearer {find_token()}"}

    async def _get(self, path: str, timeout: int = 20) -> Any:
        try:
            async with self._session.get(
                self._api + path, headers=self._headers, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                if response.status != 200:
                    raise HAError(f"Home Assistant ответил HTTP {response.status}")
                return await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise HAError(f"Нет связи с Home Assistant: {err or type(err).__name__}") from err

    async def call_service(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            async with self._session.post(f"{self._api}/services/{domain}/{service}", headers=self._headers, json=data,
                                          timeout=aiohttp.ClientTimeout(total=20)) as response:
                if response.status >= 400:
                    raise HAError(f"Home Assistant отказал: HTTP {response.status}")
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HAError(f"Нет связи с Home Assistant: {err or type(err).__name__}") from err

    async def state(self, entity: str) -> dict[str, Any] | None:
        try:
            return await self._get(f"/states/{quote(entity)}", timeout=8)
        except HAError:
            return None  # one that is missing or late counts as unknown

    async def states(self) -> dict[str, dict[str, Any]]:
        return {item["entity_id"]: item for item in await self._get("/states")}

    async def history(self, entities: list[str], start: datetime, end: datetime) -> dict[str, list[dict[str, Any]]]:
        """State changes with attributes (a thermostat's action is an attribute)."""
        query = urlencode({"filter_entity_id": ",".join(entities), "end_time": end.isoformat(),
                           "significant_changes_only": "0"})
        rows = await self._get(f"/history/period/{quote(start.isoformat())}?{query}", timeout=90)
        return {item[0]["entity_id"]: item for item in rows if item}

    async def time_zone(self) -> str:
        return (await self._get("/config")).get("time_zone") or "UTC"
