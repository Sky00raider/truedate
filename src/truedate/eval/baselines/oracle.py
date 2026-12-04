"""Oracle agent: reads the hidden truth. ONLY for testing the metrics code
(it must score perfectly). Never part of the benchmark table. Owner: Niranjan
"""
from __future__ import annotations

from datetime import datetime

from truedate.contracts import Confidence, Forecast, TrueDateBand
from truedate.contracts.scenario import Scenario
from truedate.sim.truth import TruthTimeline


class OracleAgent:
    name = "oracle"

    def __init__(self, scenario: Scenario):
        self.tt = {it.id: TruthTimeline(it) for it in scenario.items}

    def start(self, view, mailbox, agent_email, clock) -> None: ...
    def step(self, now: datetime) -> None: ...
    def crash(self) -> None: ...
    def restart(self) -> None: ...

    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        out = {}
        for k, tt in self.tt.items():
            d = tt.true_delivery
            out[k] = Forecast(item_id=k, as_of=now.date(), truedate=TrueDateBand(p10=d, p50=d, p90=d),
                              ros_date=tt.item.ros_date, p_miss_ros=1.0 if tt.misses_ros else 0.0,
                              confidence=Confidence.HIGH)
        return out

    def escalations(self) -> list[dict]:
        return []

    def usage(self) -> dict:
        return {"cost_usd": 0.0, "llm_calls": 0}
