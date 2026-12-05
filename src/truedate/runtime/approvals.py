"""State-bound approvals. Recompute state_hash at execution; mismatch -> ApprovalInvalidated.

Owner: Subhash | PRD: 11.4

An approval is bound to `state_hash = sha256(p50, p_miss_ros, ledger_version, payload)`
(see contracts.keys.state_hash) plus a human-readable `snapshot` of those facts.
Before an irreversible action executes, the caller passes the CURRENT hash + snapshot:
- expired           -> ApprovalInvalidated(status=expired) and a fresh request
- hash changed      -> ApprovalInvalidated(status=invalidated, diff) and a fresh request
                       carrying the diff ("p50: 2027-04-24 -> 2027-05-02")
- still the same    -> True, the action may execute
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from truedate.contracts import Approval, ApprovalStatus, Event, EventType
from truedate.contracts.keys import _h

from .event_store import EventStore
from .projector import ReadModel

DEFAULT_TTL_DAYS = 3


class ApprovalError(Exception):
    pass


def diff_snapshots(old: dict[str, Any], new: dict[str, Any]) -> dict[str, list]:
    keys = sorted(set(old) | set(new))
    return {k: [old.get(k), new.get(k)] for k in keys if old.get(k) != new.get(k)}


def new_approval(action_id: str, n: int, state_hash: str, now: datetime, ttl_days: float) -> Approval:
    return Approval(id="apr_" + _h(action_id, n)[:16], action_id=action_id, state_hash=state_hash,
                    requested_at=now, expires_at=now + timedelta(days=ttl_days))


def approval_requested_event(stream: str, ap: Approval, snapshot: dict, diff: Optional[dict] = None,
                             replaces: Optional[str] = None, reason: Optional[str] = None) -> Event:
    return Event(stream=stream, type=EventType.APPROVAL_REQUESTED, sim_time=ap.requested_at,
                 payload={"approval": ap.model_dump(mode="json"), "snapshot": snapshot, "diff": diff,
                          "replaces": replaces, "reason": reason})


class Approvals:
    def __init__(self, store: EventStore, rm: ReadModel, ttl_days: float = DEFAULT_TTL_DAYS):
        self.store, self.rm, self.ttl_days = store, rm, ttl_days

    def _stream(self, action_id: str) -> str:
        a = self.rm.actions[action_id]
        return f"item:{a.item_id}" if a.item_id else "job:approvals"

    def _n_for(self, action_id: str) -> int:
        return sum(1 for ap in self.rm.approvals.values() if ap.action_id == action_id)

    def request(self, action_id: str, state_hash: str, now: datetime, snapshot: Optional[dict] = None,
                reason: Optional[str] = None) -> Approval:
        """Request (or re-request) approval for an existing action. The outbox requests the
        first approval itself, in the same transaction that proposes the action."""
        ap = new_approval(action_id, self._n_for(action_id), state_hash, now, self.ttl_days)
        self.store.append(approval_requested_event(self._stream(action_id), ap, snapshot or {}, reason=reason))
        return ap

    def decide(self, approval_id: str, decision: str, now: datetime, decided_by: str = "human",
               note: Optional[str] = None) -> Approval:
        if decision not in ("approved", "rejected"):
            raise ApprovalError("decision must be 'approved' or 'rejected'")
        ap = self.rm.approvals.get(approval_id)
        if ap is None:
            raise ApprovalError(f"unknown approval {approval_id}")
        if ap.status != ApprovalStatus.PENDING:
            raise ApprovalError(f"approval {approval_id} is {ap.status.value}, not pending")
        if now > ap.expires_at:
            snap = self.rm.approval_meta.get(ap.id, {}).get("snapshot", {})
            self._invalidate(ap, now, status="expired", new_hash=ap.state_hash, diff=None, rerequest_snapshot=snap)
            raise ApprovalError(f"approval {approval_id} expired at {ap.expires_at.isoformat()}")
        self.store.append(Event(stream=self._stream(ap.action_id), type=EventType.APPROVAL_DECIDED, sim_time=now,
                                payload={"approval_id": approval_id, "decision": decision,
                                         "decided_by": decided_by, "note": note}))
        return self.rm.approvals[approval_id]

    def _invalidate(self, ap: Approval, now: datetime, status: str, new_hash: Optional[str],
                    diff: Optional[dict], rerequest_snapshot: Optional[dict] = None) -> Optional[Approval]:
        """Invalidate `ap`; with `rerequest_snapshot`, request a fresh approval in the SAME transaction,
        so a crash can never leave the action waiting with no pending approval."""
        stream = self._stream(ap.action_id)
        inv = Event(stream=stream, type=EventType.APPROVAL_INVALIDATED, sim_time=now,
                    payload={"approval_id": ap.id, "status": status, "old_hash": ap.state_hash,
                             "new_hash": new_hash, "diff": diff})
        fresh = None
        with self.store.transaction() as tx:
            tx.append(inv)
            if rerequest_snapshot is not None:
                fresh = new_approval(ap.action_id, self._n_for(ap.action_id), new_hash or ap.state_hash, now,
                                     self.ttl_days)
                reason = "facts changed since approval" if status == "invalidated" else "approval expired"
                tx.append(approval_requested_event(stream, fresh, rerequest_snapshot, diff=diff,
                                                   replaces=ap.id, reason=reason))
        return fresh

    def validate_before_execute(self, approval_id: str, current_state_hash: str, now: datetime,
                                current_snapshot: Optional[dict] = None) -> bool:
        """True only if the approval is APPROVED, unexpired and the facts are unchanged.
        Otherwise invalidates it and requests a fresh approval (with the diff) atomically."""
        ap = self.rm.approvals.get(approval_id)
        if ap is None or ap.status != ApprovalStatus.APPROVED:
            return False
        if ap.state_hash == current_state_hash and now <= ap.expires_at:
            return True
        old_snap = self.rm.approval_meta.get(approval_id, {}).get("snapshot", {})
        changed = ap.state_hash != current_state_hash
        snap = current_snapshot if current_snapshot is not None else old_snap
        self._invalidate(ap, now, status="invalidated" if changed else "expired", new_hash=current_state_hash,
                         diff=diff_snapshots(old_snap, snap) if changed else None, rerequest_snapshot=snap)
        return False

    def expire_stale(self, now: datetime) -> list[str]:
        """Pending approvals past their deadline expire (never auto-approved) and are re-requested."""
        out = []
        for ap in self.rm.pending_approvals():
            if now > ap.expires_at:
                snap = self.rm.approval_meta.get(ap.id, {}).get("snapshot", {})
                self._invalidate(ap, now, status="expired", new_hash=ap.state_hash, diff=None,
                                 rerequest_snapshot=snap)
                out.append(ap.id)
        return out

    def pending(self) -> list[Approval]:
        return self.rm.pending_approvals()

    def current_for(self, action_id: str) -> Optional[Approval]:
        aps = [ap for ap in self.rm.approvals.values() if ap.action_id == action_id]
        return max(aps, key=lambda a: (a.requested_at, a.id)) if aps else None
