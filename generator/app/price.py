"""The price of diesel at KLO, from the table on index.minfin.com.ua (data of the A-95 consulting group)."""

from __future__ import annotations

import re

import aiohttp

URL = "https://index.minfin.com.ua/ua/markets/fuel/tm/klo/"


def parse(page: str) -> tuple[float, str]:
    """(UAH per litre, the date the page gives as YYYY-MM-DD)."""
    row = re.search(r"Дизельне\s+паливо\s*</td>(.*?)</tr>", page, re.S)
    price = re.search(r"<big>\s*(\d{2,3}[.,]\d{1,2})\s*</big>", row[1]) if row else None
    if not price:
        raise ValueError("на странице нет цены дизеля")
    day = re.search(r"на(?:&nbsp;|\s)+(\d{2})\.(\d{2})\.(\d{4})", page)
    return float(price[1].replace(",", ".")), f"{day[3]}-{day[2]}-{day[1]}" if day else ""


async def fetch(session: aiohttp.ClientSession) -> tuple[float, str]:
    async with session.get(URL, headers={"User-Agent": "Mozilla/5.0 (GeneratorAI)"}, timeout=aiohttp.ClientTimeout(total=30)) as response:
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        return parse(await response.text())
