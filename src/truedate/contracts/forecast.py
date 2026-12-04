"""Forecast output. PRD section 7.6. Returned by API + MCP.

LOCKED CONTRACT: change only after telling the team.
"""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import BaseModel, Field, model_validator

from .models import SourceRef


class Confidence(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TrueDateBand(BaseModel):
    p10: date
    p50: date
    p90: date

    @model_validator(mode="after")
    def ordered(self) -> "TrueDateBand":
        if not (self.p10 <= self.p50 <= self.p90):
            raise ValueError("p10 <= p50 <= p90 required")
        return self


class Driver(BaseModel):
    signal: str  # e.g. "fat_not_scheduled_6w_before_ship"
    effect_days: float
    evidence_ids: list[str] = Field(default_factory=list)


class Forecast(BaseModel):
    item_id: str
    as_of: date
    vendor_claimed_delivery: date | None = None
    truedate: TrueDateBand
    ros_date: date
    p_miss_ros: float = Field(ge=0.0, le=1.0)
    confidence: Confidence
    needs_human: bool = False
    drivers: list[Driver] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    model_version: str = "v0"
