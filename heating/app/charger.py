"""The car's charging current: as much as the phase and the grid limit bear. Pure, like the engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from typing import Any

RISE_S = 60       # s between two steps up, 1 A each
REST_S = 180      # s without a step up after a step down
LOST_S = 30       # s without a reading of the voltage before the current goes to its minimum
SETTLE_S = 8      # s the meter needs to show what a step has done
BACK_V = 3.0      # so much above the threshold must the voltage be before the current rises
IDLE_KW = 0.3


@dataclass
class Charger:
    """`rules`: min_a, max_a, low_v, spare_v. The threshold is low_v + spare_v: the regulation needs time to act."""
    order: float | None = None      # the current set here last
    before: float | None = None     # and the one it replaced
    cap: float | None = None        # a current chosen by a person: not exceeded until cap_until
    cap_until: float = 0.0
    down_ts: float = 0.0
    step_ts: float = 0.0
    seen_ts: float = 0.0
    per_a: float = 0.5              # V the phase loses for each A, measured on the way
    past: tuple[float, float] | None = field(default=None)  # V and A before the last step down

    def step(self, rules: dict[str, Any], now_a: float | None, volts: float | None, kw: float | None, total: float | None,
             limit: float | None, squeezed: bool, ts: float, manual_s: float = 7200.0) -> tuple[float | None, str]:
        """Returns the current to set, or None to leave it, and why. `squeezed`: heating has no room in the limit."""
        if now_a is None:
            return None, "нет связи с зарядкой"
        if self.order is not None and abs(now_a - self.order) >= 0.5:
            if self.before is not None and abs(now_a - self.before) < 0.5:
                if ts - self.step_ts < SETTLE_S * 3:
                    return None, "ждём, когда зарядка примет ток"  # otherwise it is sent again below
            else:
                self.cap, self.cap_until = now_a, ts + manual_s
        if self.cap is not None and ts >= self.cap_until:
            self.cap = None
        self.order = now_a
        top = min(rules["max_a"], self.cap) if self.cap is not None else rules["max_a"]
        low = min(rules["min_a"], top)
        if volts is not None:
            self.seen_ts = ts
        if self.past and volts is not None and ts - self.step_ts >= SETTLE_S:
            before, amps = self.past
            if amps - now_a >= 2 and volts > before:
                self.per_a = min(2.0, max(0.1, 0.5 * self.per_a + 0.5 * (volts - before) / (amps - now_a)))
            self.past = None

        def to(amps: float, why: str) -> tuple[float | None, str]:
            amps = float(max(low, min(top, amps)))
            if abs(amps - now_a) < 0.5:
                return None, why
            if amps < now_a:
                self.down_ts = ts
                self.past = (volts, now_a) if volts is not None else None
            self.before, self.order, self.step_ts = now_a, amps, ts
            return amps, why

        if now_a > rules["max_a"]:
            return to(rules["max_a"], f"не больше {rules['max_a']:g} А")
        if volts is None:
            if ts - self.seen_ts >= LOST_S:
                return to(low, "нет данных о напряжении, ставим минимум")
            return None, "ждём данных о напряжении"
        if kw is not None and kw < IDLE_KW:
            return to(low, "машина не заряжается, начнём с минимума")
        if ts - self.step_ts < SETTLE_S:
            return None, "ждём, что покажет напряжение"
        edge = rules["low_v"] + rules["spare_v"]
        if volts < rules["low_v"]:
            return to(low, f"фаза {volts:.0f} В, ниже {rules['low_v']:g} В")
        if volts < edge:
            return to(now_a - max(2, ceil((edge - volts) / self.per_a)), f"фаза {volts:.0f} В, близко к {rules['low_v']:g} В")
        if total is not None and limit is not None and total > limit:
            return to(now_a - ceil((total - limit) * 1000 / volts) - 1, f"превышен лимит сети: {total:.1f} из {limit:g} кВт")
        if squeezed:
            return to(now_a - 2, "место в лимите нужно отоплению") if ts - self.step_ts >= RISE_S else (None, "место в лимите нужно отоплению")
        if now_a >= top:
            return None, "выбрано вручную" if self.cap is not None and top < rules["max_a"] else "напряжения хватает"
        if ts - self.down_ts < REST_S or ts - self.step_ts < RISE_S:
            return None, "ждём, потом прибавим"
        if volts < edge + BACK_V + self.per_a:
            return None, f"фаза {volts:.0f} В, больше не прибавляем"
        if total is not None and limit is not None and total + 2 * volts / 1000 > limit:
            return None, "лимит сети почти выбран"
        return to(now_a + 1, f"фаза {volts:.0f} В, прибавляем")
