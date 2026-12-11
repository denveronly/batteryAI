"""HV cell balance – a fixed rule, no AI.

Cells that run ahead reach the top first and stop the charge before the others are full;
the BMS can only balance them at the top with a small current. When the battery reaches
start_soc % (96), the charge-current entity (e.g. Deye "Grid charge current", A) is set to a
low current (1 A) so the stack creeps to 100 % and the BMS has time to balance; the
previous current is put back when the battery drops below restore_soc % (it started
discharging) or the rule is switched off. While it runs, the low current is held (put back
if something else changes it).

State in control.json under "hv_balance":
  enabled   – the toggle on the dashboard
  active    – the low current is set
  previous  – the current to put back
  normal    – the last current seen above the balance current (used when the entity is
              already low at the start)
  since     – when it was set
  last      – the last change {ts, text}
  live      – the last readings for the dashboard
"""

from __future__ import annotations

import logging
import time
from typing import Any

import control
from collector import to_float
from config import Options
from ha import HAError, HomeAssistant

_LOGGER = logging.getLogger(__name__)

NAME = "HV cell balance"


def state(ctl: dict[str, Any]) -> dict[str, Any]:
    return ctl.setdefault("hv_balance", {"enabled": False, "active": False, "previous": None, "normal": None,
                                         "since": None, "last": None, "live": {}})


async def check(ha: HomeAssistant, opts: Options, ctl: dict[str, Any], delta_mv: float | None = None) -> list[str]:
    """Runs every minute. Returns notification lines for what was changed."""
    st = state(ctl)
    entity = opts.hv_balance_current_entity
    if not entity:
        return []
    soc_entity = opts.hv_balance_soc_sensor or opts.battery_soc_sensor
    soc = to_float(((await ha.state(soc_entity)) or {}).get("state")) if soc_entity else None
    cur = to_float(((await ha.state(entity)) or {}).get("state"))
    amps = opts.hv_balance_amps
    st["live"] = {"soc": soc, "current": cur, "delta_mv": delta_mv, "ts": time.time()}
    lines: list[str] = []
    if cur is not None and cur > amps + 0.5 and not st.get("active"):
        st["normal"] = cur  # the everyday charge current

    async def set_current(value: float, text: str) -> bool:
        try:
            written = await control.set_soc(ha, entity, value)  # any number / select entity
        except HAError as err:
            _LOGGER.warning("%s: setting %s to %s failed: %s", NAME, entity, value, err)
            st["last"] = {"ts": time.time(), "text": f"could not set {value:g} A: {err}"}
            return False
        st["live"]["current"] = to_float(written.get("to"))
        st["last"] = {"ts": time.time(), "text": text}
        lines.append(text)
        _LOGGER.info("%s: %s", NAME, text)
        return True

    async def restore(why: str) -> None:
        back = st.get("previous") or st.get("normal") or opts.hv_balance_normal_amps or None
        if back is not None and (cur is None or abs(cur - back) > 0.5):
            await set_current(back, f"{why} – charge current back to {back:g} A")
        else:
            st["last"] = {"ts": time.time(), "text": why}
        st.update(active=False, previous=None, since=None)

    if not st.get("enabled") or not opts.hv_balance_feature:
        if st.get("active"):
            await restore("switched off")
        return lines

    if st.get("active"):
        if soc is not None and soc < opts.hv_balance_restore_soc:
            await restore(f"battery {soc:g}% below {opts.hv_balance_restore_soc}%")
        elif cur is not None and abs(cur - amps) > 0.5:
            await set_current(amps, f"charge current was changed to {cur:g} A – back to {amps:g} A for balancing")
        return lines

    if soc is not None and soc >= opts.hv_balance_start_soc:
        previous = cur if cur is not None and cur > amps + 0.5 else (st.get("normal") or opts.hv_balance_normal_amps or None)
        delta = f", cell delta {delta_mv:.0f} mV" if delta_mv is not None else ""
        if await set_current(amps, f"battery {soc:g}%{delta} – charge current {f"{previous:g}" if previous is not None else "?"} A → {amps:g} A, "
                                   f"so the cells balance at the top"):
            st.update(active=True, previous=previous, since=time.time())
    return lines
