"""What the add-on keeps itself. Home Assistant drops detailed history after some days; this does not."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS stats (name TEXT, ts REAL, row TEXT, PRIMARY KEY (name, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS samples (ts INTEGER PRIMARY KEY, row TEXT);
CREATE TABLE IF NOT EXISTS runs (start INTEGER PRIMARY KEY, row TEXT);
CREATE TABLE IF NOT EXISTS prices (day TEXT PRIMARY KEY, price REAL, page_day TEXT);
CREATE TABLE IF NOT EXISTS refuels (ts INTEGER PRIMARY KEY, litres REAL);
"""


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def put_stats(self, name: str, rows: list[dict[str, Any]]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO stats VALUES (?, ?, ?)", [
                (name, r["start"] / 1000, json.dumps({k: r.get(k) for k in ("mean", "min", "max", "state") if r.get(k) is not None})) for r in rows])

    def stats(self) -> dict[str, dict[float, dict[str, Any]]]:
        out: dict[str, dict[float, dict[str, Any]]] = {}
        for name, ts, row in self.db.execute("SELECT name, ts, row FROM stats"):
            out.setdefault(name, {})[ts] = json.loads(row)
        return out

    def last_stat(self) -> float | None:
        return self.db.execute("SELECT MAX(ts) FROM stats").fetchone()[0]

    def clear_stats(self) -> None:
        with self.db:
            self.db.execute("DELETE FROM stats")

    def put_samples(self, rows: list[dict[str, Any]]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO samples VALUES (?, ?)", [(r["ts"], json.dumps(r)) for r in rows])

    def samples(self, start: float, end: float) -> list[dict[str, Any]]:
        return [json.loads(r) for r, in self.db.execute("SELECT row FROM samples WHERE ts BETWEEN ? AND ? ORDER BY ts", (start, end))]

    def put_runs(self, rows: list[dict[str, Any]], since: float) -> None:
        """Runs that began after `since` are replaced as a whole: they were worked out again from the same history."""
        with self.db:
            self.db.execute("DELETE FROM runs WHERE start >= ?", (since,))
            self.db.executemany("INSERT OR REPLACE INTO runs VALUES (?, ?)", [(r["start"], json.dumps(r)) for r in rows if r["start"] >= since])

    def runs(self, limit: int = 1000) -> list[dict[str, Any]]:
        return [json.loads(r) for r, in self.db.execute("SELECT row FROM runs ORDER BY start DESC LIMIT ?", (limit,))]

    def put_price(self, day: str, price: float, page_day: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO prices VALUES (?, ?, ?)", (day, price, page_day))

    def prices(self) -> list[tuple[str, float, str]]:
        return self.db.execute("SELECT day, price, page_day FROM prices ORDER BY day").fetchall()

    def put_refuel(self, ts: int, litres: float | None) -> None:
        with self.db:
            if litres is None:
                self.db.execute("DELETE FROM refuels WHERE ts = ?", (ts,))
            else:
                self.db.execute("INSERT OR REPLACE INTO refuels VALUES (?, ?)", (ts, litres))

    def refuels(self) -> dict[int, float]:
        return dict(self.db.execute("SELECT ts, litres FROM refuels").fetchall())
