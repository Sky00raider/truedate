"""Hidden truth for one scenario item. Only sim + eval may use this.

Owner: Niranjan | PRD: 10.1

Fills the full 11-milestone chain for both `planned` and `truth`, so vendor bots
and metrics can ask "has milestone X really happened by date D?".
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from truedate.contracts import MILESTONE_ORDER, MilestoneType
from truedate.contracts.scenario import ScenarioItem

DEFAULT_GAP_DAYS = 7


def _fill_chain(known: dict[MilestoneType, date]) -> dict[MilestoneType, date]:
    """Fill missing milestones by linear interpolation; extrapolate with DEFAULT_GAP_DAYS."""
    if not known:
        raise ValueError("need at least one dated milestone")
    idx = {m: i for i, m in enumerate(MILESTONE_ORDER)}
    anchors = sorted(((idx[m], d) for m, d in known.items()), key=lambda t: t[0])
    out: dict[MilestoneType, date] = {}
    for i, m in enumerate(MILESTONE_ORDER):
        if m in known:
            out[m] = known[m]
            continue
        before = [(j, d) for j, d in anchors if j < i]
        after = [(j, d) for j, d in anchors if j > i]
        if before and after:
            (j0, d0), (j1, d1) = before[-1], after[0]
            frac = (i - j0) / (j1 - j0)
            out[m] = d0 + timedelta(days=round((d1 - d0).days * frac))
        elif before:
            j0, d0 = before[-1]
            out[m] = d0 + timedelta(days=DEFAULT_GAP_DAYS * (i - j0))
        else:
            j1, d1 = after[0]
            out[m] = d1 - timedelta(days=DEFAULT_GAP_DAYS * (j1 - i))
    # enforce non-decreasing
    prev: Optional[date] = None
    for m in MILESTONE_ORDER:
        if prev and out[m] < prev:
            out[m] = prev
        prev = out[m]
    return out


class TruthTimeline:
    def __init__(self, item: ScenarioItem):
        self.item = item
        self.truth: dict[MilestoneType, date] = _fill_chain({e.milestone: e.date for e in item.truth.events})
        planned_known = dict(item.planned) or {e.milestone: e.date for e in item.truth.events}
        self.planned: dict[MilestoneType, date] = _fill_chain(planned_known)
        self.admits_on: Optional[date] = item.truth.vendor_admits_slip_on
        self.notes = {e.milestone: e.note for e in item.truth.events if e.note}

    # --- facts --------------------------------------------------------------
    @property
    def true_delivery(self) -> date:
        return self.truth[MilestoneType.DELIVERED]

    @property
    def planned_delivery(self) -> date:
        return self.planned[MilestoneType.DELIVERED]

    @property
    def slip_days(self) -> int:
        return (self.true_delivery - self.planned_delivery).days

    @property
    def misses_ros(self) -> bool:
        return self.true_delivery > self.item.ros_date

    def achieved(self, m: MilestoneType, on: date) -> bool:
        return self.truth[m] <= on

    def achieved_list(self, on: date) -> list[MilestoneType]:
        return [m for m in MILESTONE_ORDER if self.achieved(m, on)]

    def next_milestone(self, on: date) -> Optional[MilestoneType]:
        for m in MILESTONE_ORDER:
            if not self.achieved(m, on):
                return m
        return None

    def vendor_knows_slip(self, on: date) -> bool:
        return self.admits_on is not None and on >= self.admits_on
