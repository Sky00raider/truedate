"""Sim clock with time-warp and clock jumps.

Owner: Niranjan | PRD: 10

The whole world (vendors, agent, faults) reads time ONLY from a SimClock,
so a 120-day scenario runs in seconds and is fully reproducible.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta


class SimClock:
    def __init__(self, start: date | datetime, hour: int = 9):
        if isinstance(start, datetime):
            self._now = start
        else:
            self._now = datetime.combine(start, time(hour=hour))
        self.start = self._now

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def day_index(self) -> int:
        return (self._now.date() - self.start.date()).days

    def advance(self, days: float = 1.0) -> datetime:
        if days < 0:
            raise ValueError("SimClock never goes backwards")
        self._now += timedelta(days=days)
        return self._now

    def jump(self, days: int) -> datetime:
        """Fault: sudden clock jump (e.g. process was down for a few days)."""
        return self.advance(days)

    def set(self, when: datetime) -> None:
        if when < self._now:
            raise ValueError("SimClock never goes backwards")
        self._now = when
