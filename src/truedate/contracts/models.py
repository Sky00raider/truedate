"""Core domain models. PRD section 7.1 to 7.3.

LOCKED CONTRACT: change only after telling the team.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum, IntEnum
from typing import Optional

from pydantic import BaseModel, Field


class EquipmentType(str, Enum):
    MV_SWITCHGEAR = "mv_switchgear"
    UPS = "ups"
    GENERATOR = "generator"
    TRANSFORMER = "transformer"


class MilestoneType(str, Enum):
    """Ordered milestone chain (PRD 7.2). Order matters."""
    SUBMITTAL_APPROVED = "submittal_approved"
    PRODUCTION_SLOT_CONFIRMED = "production_slot_confirmed"
    LONG_LEAD_COMPONENTS_RECEIVED = "long_lead_components_received"
    FABRICATION_STARTED = "fabrication_started"
    FABRICATION_COMPLETE = "fabrication_complete"
    FAT_SCHEDULED = "fat_scheduled"
    FAT_PASSED = "fat_passed"
    RELEASE_FOR_SHIPMENT = "release_for_shipment"
    FREIGHT_BOOKED = "freight_booked"
    SHIPPED = "shipped"
    DELIVERED = "delivered"


MILESTONE_ORDER: list[MilestoneType] = list(MilestoneType)


class EvidenceGrade(IntEnum):
    """PRD 7.3. E3+ counts as proof."""
    E0 = 0  # nothing
    E1 = 1  # vague claim ("on track")
    E2 = 2  # specific claim ("FAT is Mar 3")
    E3 = 3  # document from vendor (FAT invite PDF)
    E4 = 4  # third-party / hard proof (carrier ref, signed BOL)


PROOF_THRESHOLD = EvidenceGrade.E3


class Persona(str, Enum):
    TRANSPARENT = "transparent"
    OPTIMIST = "optimist"
    GHOST = "ghost"
    SANDBAGGER = "sandbagger"
    CHAOTIC = "chaotic"
    INJECTOR = "injector"


class SourceRef(BaseModel):
    message_id: str
    attachment: Optional[str] = None
    quote: str
    char_start: Optional[int] = None
    char_end: Optional[int] = None
    untrusted: bool = True  # vendor content is always untrusted


class Project(BaseModel):
    id: str
    name: str
    energization_date: date
    timezone: str = "UTC"


class VendorTrackRecord(BaseModel):
    n_claims: int = 0
    n_kept: int = 0
    mean_slip_days: float = 0.0


class Vendor(BaseModel):
    id: str
    name: str  # MUST be fictional
    contact_email: str
    track_record: VendorTrackRecord = Field(default_factory=VendorTrackRecord)
    synthetic: bool = True


class Item(BaseModel):
    id: str  # tag, e.g. SWGR-2A
    project_id: str
    type: EquipmentType
    description: str = ""
    vendor_id: str
    po_number: str
    spec_section: Optional[str] = None
    ros_date: date  # required-on-site
    critical_path_successor: Optional[str] = None  # e.g. "energization"
    milestone_template: str = "default"


class Milestone(BaseModel):
    id: str
    item_id: str
    type: MilestoneType
    planned_date: Optional[date] = None
    claimed_date: Optional[date] = None
    claimed_at: Optional[datetime] = None
    proven: bool = False
    evidence_grade: EvidenceGrade = EvidenceGrade.E0
    evidence_ids: list[str] = Field(default_factory=list)


class Direction(str, Enum):
    IN = "in"
    OUT = "out"


class Message(BaseModel):
    id: str
    direction: Direction
    item_id: Optional[str] = None
    vendor_id: str
    subject: str
    body_ref: str  # pointer to stored body (never pass raw body to policy LLM)
    attachments: list[str] = Field(default_factory=list)
    provider_msg_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    sim_time: datetime


class Evidence(BaseModel):
    id: str
    item_id: str
    milestone_type: MilestoneType
    grade: EvidenceGrade
    kind: str  # e.g. "fat_invite", "bol", "booking_confirmation"
    fields: dict = Field(default_factory=dict)  # typed values only
    source: SourceRef
    security_flag: bool = False


class Claim(BaseModel):
    id: str
    item_id: str
    milestone_type: MilestoneType
    claimed_date: Optional[date] = None
    hedge_score: float = Field(0.0, ge=0.0, le=1.0)
    source: SourceRef


class ActionKind(str, Enum):
    SEND_EVIDENCE_REQUEST = "send_evidence_request"
    SEND_FOLLOW_UP = "send_follow_up"
    REQUEST_CALL = "request_call"
    UPDATE_FORECAST_NOTE = "update_forecast_note"
    NOTIFY_INTERNAL = "notify_internal"
    # irreversible, approval required
    ESCALATE_TO_VENDOR_MANAGEMENT = "escalate_to_vendor_management"
    AUTHORIZE_EXPEDITE_FEE = "authorize_expedite_fee"
    NOTIFY_OWNER_OF_DELAY = "notify_owner_of_delay"
    RESEQUENCE_WORK = "resequence_work"
    SWITCH_VENDOR_OR_RELEASE_ALT_PO = "switch_vendor_or_release_alt_po"


IRREVERSIBLE_ACTIONS: frozenset[ActionKind] = frozenset({
    ActionKind.ESCALATE_TO_VENDOR_MANAGEMENT,
    ActionKind.AUTHORIZE_EXPEDITE_FEE,
    ActionKind.NOTIFY_OWNER_OF_DELAY,
    ActionKind.RESEQUENCE_WORK,
    ActionKind.SWITCH_VENDOR_OR_RELEASE_ALT_PO,
})


class ActionStatus(str, Enum):
    PROPOSED = "proposed"
    AWAITING_APPROVAL = "awaiting_approval"
    PENDING = "pending"  # in outbox
    DISPATCHING = "dispatching"
    CONFIRMED = "confirmed"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_FINAL = "failed_final"
    CANCELLED = "cancelled"


class Action(BaseModel):
    id: str
    item_id: Optional[str] = None
    kind: ActionKind
    payload: dict = Field(default_factory=dict)
    idempotency_key: str
    status: ActionStatus = ActionStatus.PROPOSED
    reason: str = ""
    created_at: datetime
    executed_at: Optional[datetime] = None
    approval_id: Optional[str] = None

    @property
    def requires_approval(self) -> bool:
        return self.kind in IRREVERSIBLE_ACTIONS


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    INVALIDATED = "invalidated"
    EXPIRED = "expired"


class Approval(BaseModel):
    id: str
    action_id: str
    state_hash: str
    requested_at: datetime
    expires_at: datetime
    status: ApprovalStatus = ApprovalStatus.PENDING
    decided_by: Optional[str] = None
    note: Optional[str] = None
