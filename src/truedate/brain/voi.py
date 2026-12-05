"""Value-of-information probe selection. Owner: Rohan (taken over) | PRD 9.3

Pick the milestone whose answer is expected to narrow the P10 to P90 band the most,
minus a small cost for asking the same thing again. Outcomes simulated per candidate:
  A) the vendor sends proof (milestone proven around plan or claim)
  B) the vendor confirms it's not done (a new date ~a week out)
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from truedate.contracts import MILESTONE_ORDER, EvidenceGrade, MilestoneType

from .forecaster import band_width
from .state import ItemState, VendorTrack

M = MilestoneType
LOOKAHEAD_DAYS = 21
ASK_COST_DAYS = 1.5


def candidates(st: ItemState, today: date, k: int = 3) -> list[MilestoneType]:
    lp = st.last_proven()
    start = MILESTONE_ORDER.index(lp) + 1 if lp else 0
    out = []
    for m in MILESTONE_ORDER[start:]:
        if m == M.DELIVERED:
            continue
        p = st.milestones[m].planned
        if p and p > today + timedelta(days=LOOKAHEAD_DAYS) and out:
            break
        out.append(m)
        if len(out) >= k:
            break
    return out or [M.DELIVERED]


def _what_if(st: ItemState, m: MilestoneType, today: date, proven: bool) -> ItemState:
    x = st.model_copy(deep=True)
    ms = x.milestones[m]
    if proven:
        when = min(today, ms.claimed or ms.planned or today)
        ms.proven, ms.proven_date, ms.grade = True, when, EvidenceGrade.E3
        for e in MILESTONE_ORDER[:MILESTONE_ORDER.index(m)]:
            x.milestones[e].proven = True
    else:
        ms.claimed, ms.claimed_on = today + timedelta(days=7), today
        ms.claim_done = False
    return x


def select_probe(st: ItemState, track: VendorTrack, today: date) -> tuple[Optional[MilestoneType], dict]:
    cands = candidates(st, today)
    base = band_width(st, track, today, salt="voi")
    scores = {}
    for m in cands:
        p = st.milestones[m].planned
        p_done = 0.7 if (p and p <= today) else 0.3
        wa = band_width(_what_if(st, m, today, True), track, today, salt="voi")
        wb = band_width(_what_if(st, m, today, False), track, today, salt="voi")
        gain = base - (p_done * wa + (1 - p_done) * wb)
        scores[m.value] = round(gain - ASK_COST_DAYS * st.asks.get(m.value, 0), 2)
    best = max(cands, key=lambda m: scores[m.value]) if cands else None
    return best, {"band_days": round(base, 1), "expected_gain_days": scores}
