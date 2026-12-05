"""Brain state: everything the agent believes, as plain serializable models.

PRD 7.2, 7.3, 9. The runtime persists this (or rebuilds it from events); the brain
functions are pure: (state, input) -> new state + decisions.
"""
from __future__ import annotations

import datetime as _dt
from datetime import date
from typing import Optional

from pydantic import BaseModel, Field

from truedate.contracts import MILESTONE_ORDER, EvidenceGrade, MilestoneType

M = MilestoneType


class Source(BaseModel):
    message_id: str
    quote: str
    attachment: Optional[str] = None


class MState(BaseModel):
    planned: Optional[date] = None
    claimed: Optional[date] = None          # latest vendor-stated date
    claimed_on: Optional[date] = None       # when they said it
    claim_done: bool = False                # vendor says it already happened
    claim_hedge: float = 0.0                # how vague the latest dated claim was (0..1)
    promise: Optional[_dt.date] = None      # last forward-looking date the vendor gave
    promise_on: Optional[_dt.date] = None
    proven: bool = False
    proven_date: Optional[date] = None
    grade: EvidenceGrade = EvidenceGrade.E0
    sources: list[Source] = Field(default_factory=list)


class DeliveryClaim(BaseModel):
    on: date
    date: _dt.date
    hedge: float = 0.0
    message_id: str = ""


class PendingAsk(BaseModel):
    milestone: Optional[MilestoneType]
    sent_on: date
    tone: int = 1
    key: str = ""


class ItemState(BaseModel):
    item_id: str
    type: str
    vendor_email: str
    vendor_name: str
    po_number: str = ""
    ros: date
    milestones: dict[MilestoneType, MState]
    delivery_claims: list[DeliveryClaim] = Field(default_factory=list)
    admitted_slip_on: Optional[date] = None
    admitted_delivery: Optional[date] = None
    last_inbound: Optional[date] = None
    last_outbound: Optional[date] = None
    pending: Optional[PendingAsk] = None
    asks: dict[str, int] = Field(default_factory=dict)
    unanswered: int = 0
    hedge_ema: float = 0.0
    security_flags: list[dict] = Field(default_factory=list)
    delivered_on: Optional[date] = None
    escalated: list[str] = Field(default_factory=list)
    seen_refs: dict[str, str] = Field(default_factory=dict)  # doc ref -> milestone
    tracking_since: Optional[_dt.date] = None

    def planned_chain(self) -> dict[MilestoneType, Optional[date]]:
        return {m: self.milestones[m].planned for m in MILESTONE_ORDER}

    def last_proven(self) -> Optional[MilestoneType]:
        last = None
        for m in MILESTONE_ORDER:
            if self.milestones[m].proven:
                last = m
        return last

    def next_unproven(self) -> Optional[MilestoneType]:
        lp = self.last_proven()
        idx = MILESTONE_ORDER.index(lp) + 1 if lp else 0
        return MILESTONE_ORDER[idx] if idx < len(MILESTONE_ORDER) else None

    def latest_delivery_claim(self) -> Optional[DeliveryClaim]:
        return self.delivery_claims[-1] if self.delivery_claims else None


class VendorTrack(BaseModel):
    """Claims vs outcomes for one vendor (PRD 9.1 step 3)."""
    errors_days: list[float] = Field(default_factory=list)  # proven - claimed (positive = late)
    replies: int = 0
    asks: int = 0

    def bias(self) -> float:
        if not self.errors_days:
            return 0.0
        # shrink toward 0 with a weak prior (1 pseudo-observation)
        return sum(self.errors_days) / (len(self.errors_days) + 1)

    def reply_rate(self) -> float:
        return (self.replies + 1) / (self.asks + 1)


def new_item_state(item: dict, chain: dict[MilestoneType, date], since: Optional[date] = None) -> ItemState:
    return ItemState(tracking_since=since,
        item_id=item["id"], type=item["type"], vendor_email=item["vendor"]["contact_email"],
        vendor_name=item["vendor"]["name"], po_number=item.get("po_number", ""),
        ros=date.fromisoformat(str(item["ros_date"])),
        milestones={m: MState(planned=chain.get(m)) for m in MILESTONE_ORDER},
    )
