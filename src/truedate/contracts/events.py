"""Event schema. PRD section 7.4. Append-only.

LOCKED CONTRACT: change only after telling the team.
Rule: every LLM decision is stored as an event so replay never re-calls the LLM.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


class EventType(str, Enum):
    JOB_CREATED = "JobCreated"
    PLAN_PROPOSED = "PlanProposed"
    PLAN_CONFIRMED = "PlanConfirmed"
    WAKE_SCHEDULED = "WakeScheduled"
    WOKE_UP = "WokeUp"
    INBOUND_RECEIVED = "InboundReceived"
    EVIDENCE_EXTRACTED = "EvidenceExtracted"
    CLAIM_EXTRACTED = "ClaimExtracted"
    LEDGER_UPDATED = "LedgerUpdated"
    FORECAST_COMPUTED = "ForecastComputed"
    DECISION_MADE = "DecisionMade"
    ACTION_PROPOSED = "ActionProposed"
    APPROVAL_REQUESTED = "ApprovalRequested"
    APPROVAL_DECIDED = "ApprovalDecided"
    APPROVAL_INVALIDATED = "ApprovalInvalidated"
    ACTION_DISPATCHED = "ActionDispatched"
    ACTION_CONFIRMED = "ActionConfirmed"
    ACTION_FAILED = "ActionFailed"
    TOOL_CALL_FAILED = "ToolCallFailed"
    ESCALATED = "Escalated"
    SPECIALIST_CALLED = "SpecialistCalled"
    SECURITY_FLAGGED = "SecurityFlagged"


class LLMUsage(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


class Event(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    seq: Optional[int] = None  # assigned by the event store
    stream: str  # "job:J1" | "item:SWGR-2A" | "vendor:V1"
    type: EventType
    sim_time: datetime
    wall_time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None))  # naive UTC
    payload: dict[str, Any] = Field(default_factory=dict)
    causation_id: Optional[str] = None
    llm: Optional[LLMUsage] = None
