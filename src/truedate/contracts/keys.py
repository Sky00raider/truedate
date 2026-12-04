"""Deterministic keys. PRD sections 11.2 and 11.4.

idempotency_key: same intent on replay -> same key -> never re-sent.
state_hash: approval is bound to the facts it was based on.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime


def _h(*parts: object) -> str:
    raw = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def intent_window(sim_time: datetime | date) -> str:
    """Sim-day bucket."""
    d = sim_time.date() if isinstance(sim_time, datetime) else sim_time
    return d.isoformat()


def idempotency_key(job_id: str, item_id: str | None, action_kind: str,
                    milestone: str | None, sim_time: datetime | date) -> str:
    return _h(job_id, item_id, action_kind, milestone, intent_window(sim_time))


def state_hash(p50: date, p_miss_ros: float, ledger_version: int, action_payload: dict) -> str:
    payload = json.dumps(action_payload, sort_keys=True, default=str)
    return _h(p50.isoformat(), round(p_miss_ros, 2), ledger_version, payload)
