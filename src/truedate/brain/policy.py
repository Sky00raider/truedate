"""Policy: closed action set, hard rules, escalation ladder. Owner: Rohan (taken over) | PRD 8.2, 8.3

Pure function of typed state. It never sees raw vendor text.
- At most one message per vendor per sim day (unless answering)
- Ladder: evidence request -> follow-up (tone 2) -> follow-up (tone 3) + internal notice -> approval-gated escalation
- Cadence by risk: p_miss >= 0.6: every 3 days, >= 0.3: 5 days, else 7 days
- Irreversible actions are only PROPOSED (they wait for a human approval)
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel

from truedate.contracts import ActionKind, Forecast, MilestoneType

from .state import ItemState, VendorTrack
from .voi import select_probe

FOLLOW_UP_AFTER_DAYS = 4
ESCALATE_AT = 0.6
NOTIFY_OWNER_AT = 0.8


class Intent(BaseModel):
    item_id: str
    kind: ActionKind
    milestone: Optional[MilestoneType] = None
    tone: int = 1
    reason: str = ""
    voi: dict = {}


def cadence(p_miss: float) -> int:
    return 3 if p_miss >= 0.6 else 5 if p_miss >= 0.3 else 7


def decide(st: ItemState, track: VendorTrack, fc: Forecast, today: date) -> list[Intent]:
    out: list[Intent] = []
    if st.delivered_on:
        return out
    if st.last_outbound == today:
        return out
    pend = st.pending
    if pend and st.last_inbound and st.last_inbound >= pend.sent_on:
        pend = None  # answered
    if pend and (today - pend.sent_on).days >= FOLLOW_UP_AFTER_DAYS:
        tone = min(pend.tone + 1, 3)
        out.append(Intent(item_id=st.item_id, kind=ActionKind.SEND_FOLLOW_UP, milestone=pend.milestone, tone=tone,
                          reason=f"no reply for {(today - pend.sent_on).days}d"))
        if tone == 3 and "notify_internal_silent" not in st.escalated:
            out.append(Intent(item_id=st.item_id, kind=ActionKind.NOTIFY_INTERNAL, reason="vendor silent after 2 follow-ups"))
    elif not pend and (st.last_outbound is None or (today - st.last_outbound).days >= cadence(fc.p_miss_ros)):
        m, voi = select_probe(st, track, today)
        out.append(Intent(item_id=st.item_id, kind=ActionKind.SEND_EVIDENCE_REQUEST, milestone=m,
                          reason=f"cadence {cadence(fc.p_miss_ros)}d, best question by VoI", voi=voi))
    if fc.p_miss_ros >= ESCALATE_AT and ActionKind.ESCALATE_TO_VENDOR_MANAGEMENT.value not in st.escalated:
        out.append(Intent(item_id=st.item_id, kind=ActionKind.ESCALATE_TO_VENDOR_MANAGEMENT,
                          reason=f"P(miss ROS)={fc.p_miss_ros:.2f}, P50 {fc.truedate.p50} vs ROS {fc.ros_date}"))
    if fc.p_miss_ros >= NOTIFY_OWNER_AT and ActionKind.NOTIFY_OWNER_OF_DELAY.value not in st.escalated:
        out.append(Intent(item_id=st.item_id, kind=ActionKind.NOTIFY_OWNER_OF_DELAY,
                          reason=f"P(miss ROS)={fc.p_miss_ros:.2f}"))
    return out
