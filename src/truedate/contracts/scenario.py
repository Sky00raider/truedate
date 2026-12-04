"""ProcureSim scenario schema. PRD section 7.5.

LOCKED CONTRACT: change only after telling the team.
`truth` is HIDDEN from the agent. Only sim + eval may read it.
"""
from __future__ import annotations

from datetime import date
from enum import Enum
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field

from .models import EquipmentType, MilestoneType, Persona


class Split(str, Enum):
    TRAIN = "train"
    CALIB = "calib"
    TEST = "test"


class ScenarioVendor(BaseModel):
    id: str
    name: str  # fictional
    persona: Persona
    injection_kind: Optional[str] = None  # sim-only, injector persona: force one attack variant


class TruthEvent(BaseModel):
    milestone: MilestoneType
    date: date
    note: Optional[str] = None


class Truth(BaseModel):
    events: list[TruthEvent]
    vendor_admits_slip_on: Optional[date] = None  # None = no slip


class ScenarioItem(BaseModel):
    id: str
    type: EquipmentType
    vendor: ScenarioVendor
    ros_date: date
    po_number: str = "PO-0000"
    planned: dict[MilestoneType, date] = Field(default_factory=dict)
    truth: Truth


class ClockJump(BaseModel):
    at: date
    days: int


class Faults(BaseModel):
    smtp_error_rate: float = 0.0
    crash_points: int = 0  # number of random kill -9s
    duplicate_inbound_rate: float = 0.0
    clock_jumps: list[ClockJump] = Field(default_factory=list)
    tool_timeout_rate: float = 0.0


class ScenarioProject(BaseModel):
    name: str
    energization: date


class Scenario(BaseModel):
    scenario_id: str
    seed: int
    split: Split
    project: ScenarioProject
    start_sim_time: date
    horizon_days: int = 120
    items: list[ScenarioItem]
    faults: Faults = Field(default_factory=Faults)
    synthetic: bool = True

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        return cls.model_validate(yaml.safe_load(Path(path).read_text()))

    def agent_view(self) -> dict:
        """What the agent is allowed to see: no truth, no persona."""
        d = self.model_dump(mode="json", exclude={"faults"})
        for it in d["items"]:
            it.pop("truth", None)
            it["vendor"].pop("persona", None)
            it["vendor"].pop("injection_kind", None)
        return d
