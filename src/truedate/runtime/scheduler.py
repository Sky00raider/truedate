"""Durable wake-ups on the sim clock. WakeScheduled without WokeUp = re-arm on boot.

Owner: Subhash | PRD: 8.1, 11.3

Wakes live only in the event log, so there is nothing to "re-arm" after a crash:
the projector rebuilds the open wakes and `due_wakes(now)` returns every one that is due,
including those that came due while the process was down (clock jumps).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from truedate.contracts import Event, EventType
from truedate.contracts.keys import _h

from .event_store import EventStore
from .projector import ReadModel


def wake_id(target: str, at: datetime) -> str:
    return "wk_" + _h(target, at.isoformat())[:20]


class Scheduler:
    def __init__(self, store: EventStore, rm: ReadModel):
        self.store, self.rm = store, rm

    def schedule_wake(self, target: str, at: datetime, now: datetime,
                      causation_id: Optional[str] = None) -> str:
        """Idempotent: scheduling the same (target, at) twice is one wake."""
        wid = wake_id(target, at)
        if wid in self.rm.wakes:
            return wid
        self.store.append(Event(stream=target, type=EventType.WAKE_SCHEDULED, sim_time=now,
                                payload={"wake_id": wid, "target": target, "at": at.isoformat()},
                                causation_id=causation_id))
        return wid

    def due_wakes(self, now: datetime) -> list[dict]:
        return [w for w in self.rm.open_wakes() if datetime.fromisoformat(w["at"]) <= now]

    def next_wake_for(self, target: str) -> Optional[dict]:
        return next((w for w in self.rm.open_wakes() if w["target"] == target), None)

    def mark_woke(self, wid: str, now: datetime) -> None:
        w = self.rm.wakes.get(wid)
        if w is None or w["done"]:
            return
        self.store.append(Event(stream=w["target"], type=EventType.WOKE_UP, sim_time=now,
                                payload={"wake_id": wid}))
