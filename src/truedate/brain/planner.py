"""Plain-English job -> plan. Owner: Rohan (taken over) | PRD 8.1, 8.4

Rule planner (deterministic): picks the items the job mentions (by tag or equipment
type; all items if none named), reads an energization date if given, and builds the
full 11-milestone plan per item from the PO schedule. LLMPlanner (live demo) only
interprets the text; the plan itself is always built by code.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from pydantic import BaseModel

from truedate.contracts import MILESTONE_ORDER, MilestoneType

from .extractor import parse_date

TYPE_WORDS = {
    "mv_switchgear": r"switch ?gear|swgr",
    "ups": r"\bups\b|uninterruptible",
    "generator": r"generator|genset|\bgen\b",
    "transformer": r"transformer|xfmr",
}
GAP_DAYS = 7


def fill_chain(known: dict[MilestoneType, date]) -> dict[MilestoneType, date]:
    """Complete the milestone chain from the PO's planned dates (interpolate, extrapolate by 7d)."""
    idx = {m: i for i, m in enumerate(MILESTONE_ORDER)}
    anchors = sorted(((idx[m], d) for m, d in known.items()), key=lambda t: t[0])
    if not anchors:
        return {}
    out: dict[MilestoneType, date] = {}
    for i, m in enumerate(MILESTONE_ORDER):
        if m in known:
            out[m] = known[m]
            continue
        before = [a for a in anchors if a[0] < i]
        after = [a for a in anchors if a[0] > i]
        if before and after:
            (j0, d0), (j1, d1) = before[-1], after[0]
            out[m] = d0 + timedelta(days=round((d1 - d0).days * (i - j0) / (j1 - j0)))
        elif before:
            out[m] = before[-1][1] + timedelta(days=GAP_DAYS * (i - before[-1][0]))
        else:
            out[m] = after[0][1] - timedelta(days=GAP_DAYS * (after[0][0] - i))
    prev = None
    for m in MILESTONE_ORDER:
        if prev and out[m] < prev:
            out[m] = prev
        prev = out[m]
    return out


class PlanItem(BaseModel):
    item_id: str
    type: str
    vendor_name: str
    ros_date: date
    planned: dict[MilestoneType, date]
    cadence_days: int = 5


class Plan(BaseModel):
    job_text: str
    energization: Optional[date] = None
    items: list[PlanItem]
    skipped: list[str] = []
    notes: list[str] = []


def propose_plan(job_text: str, view: dict) -> Plan:
    text = job_text.lower()
    named_tags = {it["id"] for it in view["items"] if it["id"].lower() in text}
    named_types = {t for t, pat in TYPE_WORDS.items() if re.search(pat, text)}
    items, skipped = [], []
    for it in view["items"]:
        if (named_tags or named_types) and it["id"] not in named_tags and it["type"] not in named_types:
            skipped.append(it["id"])
            continue
        known = {MilestoneType(k): date.fromisoformat(str(v)) for k, v in (it.get("planned") or {}).items()}
        items.append(PlanItem(item_id=it["id"], type=it["type"], vendor_name=it["vendor"]["name"],
                              ros_date=date.fromisoformat(str(it["ros_date"])), planned=fill_chain(known)))
    ds = parse_date(job_text)
    energ = ds[0] if ds else (date.fromisoformat(str(view["project"]["energization"]))
                              if view.get("project", {}).get("energization") else None)
    notes = [f"{len(items)} items, check-ins every 5 days, faster when risk rises"]
    return Plan(job_text=job_text, energization=energ, items=items, skipped=skipped, notes=notes)


def default_job_text(view: dict) -> str:
    p = view.get("project", {})
    return (f"Keep all long-lead equipment for {p.get('name', 'the project')} on track for energization on "
            f"{p.get('energization', 'schedule')}. Chase vendors for proof and flag risks.")
