"""Document check result. PRD section 7.7. Output of the Document Verifier specialist (Sagar).

LOCKED CONTRACT: change only after telling the team.
Ledger rule (Rohan): a document can raise a milestone to E3/E4 only if verdict == VERIFIED.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from .models import EvidenceGrade, MilestoneType


class CheckStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class Verdict(str, Enum):
    VERIFIED = "verified"
    MISMATCH = "mismatch"
    SUSPICIOUS = "suspicious"
    UNREADABLE = "unreadable"


class DocCheck(BaseModel):
    name: str  # kind_matches_milestone | item_tag_matches | po_matches | date_plausible | ref_not_reused | no_hidden_instructions
    status: CheckStatus
    detail: str = ""


class DocSource(BaseModel):
    attachment: str
    page: int = 1
    quote: str


class DocCheckResult(BaseModel):
    check_id: str
    message_id: str
    attachment: str
    item_id: str
    claimed_milestone: Optional[MilestoneType] = None
    detected_kind: Optional[str] = None
    fields: dict = Field(default_factory=dict)
    checks: list[DocCheck] = Field(default_factory=list)
    verdict: Verdict
    max_grade: EvidenceGrade = EvidenceGrade.E2
    security_flags: list[str] = Field(default_factory=list)
    sources: list[DocSource] = Field(default_factory=list)
