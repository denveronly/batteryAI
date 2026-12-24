"""Home Assistant REST client. Read-only on purpose: this version has no way to call a service."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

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

    async def _get(self, path: str) -> Any:
        try:
            async with self._session.get(
                self._api + path, headers=self._headers, timeout=aiohttp.ClientTimeout(total=20)
            ) as response:
                if response.status != 200:
                    raise HAError(f"Home Assistant ответил HTTP {response.status}")
                return await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise HAError(f"Нет связи с Home Assistant: {err or type(err).__name__}") from err

    async def states(self) -> dict[str, dict[str, Any]]:
        return {item["entity_id"]: item for item in await self._get("/states")}

    async def time_zone(self) -> str:
        return (await self._get("/config")).get("time_zone") or "UTC"
