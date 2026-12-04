"""Fault injection. Seeded, so every agent sees the SAME faults on the same scenario.

Owner: Niranjan | PRD: 10.4

- SMTP errors on agent sends (InMemoryMailbox.fail_next_sends, or Mailpit chaos)
- Agent kill: armed on chosen days; fires right AFTER a send succeeds and BEFORE the
  agent can record it (the classic double-send window), or at end of step if no send
- Duplicate inbound delivery of vendor mail
- Clock jumps (process "down" for N days)
"""
from __future__ import annotations

import random
from datetime import date

from truedate.contracts.scenario import Scenario


class FaultInjector:
    def __init__(self, scenario: Scenario):
        f = scenario.faults
        self.f = f
        self.rng = random.Random(f"faults:{scenario.seed}:{scenario.scenario_id}")
        horizon = scenario.horizon_days
        pool = list(range(3, max(4, horizon - 3)))
        k = min(f.crash_points, len(pool))
        self.crash_days: set[int] = set(self.rng.sample(pool, k)) if k else set()
        self.jumps: dict[date, int] = {j.at: j.days for j in f.clock_jumps}

    def smtp_failures_today(self) -> int:
        if self.f.smtp_error_rate <= 0:
            return 0
        n = 0
        while n < 3 and self.rng.random() < self.f.smtp_error_rate:
            n += 1
        return n

    def crash_today(self, day_index: int) -> bool:
        return day_index in self.crash_days

    def duplicate_inbound(self) -> bool:
        return self.f.duplicate_inbound_rate > 0 and self.rng.random() < self.f.duplicate_inbound_rate

    def clock_jump(self, today: date) -> int:
        return self.jumps.get(today, 0)
