"""Hours of one generator, as Home Assistant's statistics would give them."""
from datetime import datetime, timezone
from pathlib import Path


def stats():
    out = {name: {} for name in ("hours", "energy", "fuel", "rpm", "p", "a1", "a2", "a3")}
    for line in Path(__file__).with_name("fd20_hours.csv").read_text().splitlines():
        if line.startswith("#"):
            continue
        when, low, mean, high, kwh, hours, rpm = line.split(",")
        ts = datetime.strptime(when, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp()
        out["hours"][ts], out["energy"][ts] = {"state": float(hours)}, {"state": float(kwh)}
        out["fuel"][ts], out["rpm"][ts] = {"min": float(low), "mean": float(mean), "max": float(high)}, {"mean": float(rpm)}
    return out
