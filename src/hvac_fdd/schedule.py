"""Occupancy schedule on the local wall clock. On a daylight saving change day the schedule
still means local time: 06:00 is 06:00 on the clock, whatever the UTC offset."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from hvac_fdd.model import ScheduleRow


class Schedule:
    def __init__(self, rows: list[ScheduleRow]) -> None:
        self.by_unit: dict[str, dict[date, list[ScheduleRow]]] = {}
        for r in rows:
            self.by_unit.setdefault(r.unit, {}).setdefault(r.effective_from, []).append(r)
        self._cache: dict[tuple[str, date], list[tuple[int, int]]] = {}

    def changes(self, unit: str) -> list[date]:
        return sorted(self.by_unit.get(unit, {}))

    def rows_on(self, unit: str, day: date) -> list[ScheduleRow]:
        sets = self.by_unit.get(unit, {})
        eff = [d for d in sets if d <= day]
        return sets[max(eff)] if eff else []

    def windows(self, unit: str, day: date) -> list[tuple[int, int]]:
        """Occupied (start, end) minutes after local midnight on one day."""
        key = (unit, day)
        if key not in self._cache:
            wd = day.weekday()
            self._cache[key] = sorted((r.start, r.end) for r in self.rows_on(unit, day)
                                      if wd in r.days)
        return self._cache[key]

    def occupied(self, unit: str, local: datetime) -> bool:
        m = local.hour * 60 + local.minute
        return any(a <= m < b for a, b in self.windows(unit, local.date()))

    def allowed(self, unit: str, local: datetime, warmup: float, cooldown: float) -> bool:
        """Occupied, or within the early start before or the run-on after occupied hours,
        including windows that cross midnight."""
        m = local.hour * 60 + local.minute
        d = local.date()
        for k in (-1, 0, 1):
            for a, b in self.windows(unit, d + timedelta(days=k)):
                if k * 1440 + a - warmup <= m < k * 1440 + b + cooldown:
                    return True
        return False

    def text_on(self, unit: str, day: date) -> str:
        return "; ".join(r.text for r in self.rows_on(unit, day)) or "no scheduled hours"
