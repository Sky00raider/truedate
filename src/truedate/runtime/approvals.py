"""State-bound approvals. Recompute state_hash at execution; mismatch -> ApprovalInvalidated.

Owner: Subhash | PRD: 11.4

An approval is bound to `state_hash = sha256(p50, p_miss_ros, ledger_version, payload)`
(see contracts.keys.state_hash) plus a human-readable `snapshot` of those facts.
Before an irreversible action executes, the caller passes the CURRENT hash + snapshot:
- expired           -> ApprovalInvalidated(status=expired) and a fresh request
- MATERIAL change   -> ApprovalInvalidated(status=invalidated, diff) and a fresh request
                       carrying the diff ("p50: 2027-04-24 -> 2027-05-02")
- no material change-> True, the action may execute (P50 and the vendor's own date moved
                       < 7 days, P(miss) moved < 0.15, no new proof / admitted slip / security flag). Day-to-day forecast
                       noise must not void a human's decision.
- no longer wanted  -> (item delivered, or risk fell well below the trigger) the approval is
                       withdrawn and the action CANCELLED instead of re-requested
A pending approval that expires is re-requested bound to the CURRENT facts when the caller passes
`state_fn` (the same one execution uses), with the diff if they moved materially. Without it the
re-request would carry the facts from the original request, which a later approval then invalidates.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

from truedate.contracts import Approval, ApprovalStatus, Event, EventType
from truedate.contracts.keys import _h

from .event_store import EventStore
from .projector import ReadModel

DEFAULT_TTL_DAYS = 7  # a pending approval is re-confirmed weekly while still needed
P50_TOLERANCE_DAYS = 7
RISK_TOLERANCE = 0.15  # P(miss ROS) must move this much (bands flip on noise at their edges)


def material_change(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Why the facts behind an approval changed enough to ask the human again ([] = not materially)."""
    if not old or not new:
        return ["no snapshot to compare"]
    why = []
    try:
        shift = abs((date.fromisoformat(str(new["p50"])) - date.fromisoformat(str(old["p50"]))).days)
        if shift >= P50_TOLERANCE_DAYS:
            why.append(f"P50 moved {shift} days ({old['p50']} -> {new['p50']})")
    except (KeyError, ValueError):
        why.append("P50 missing")
    oc, nc = old.get("vendor_claim"), new.get("vendor_claim")
    if oc != nc and (oc is None or nc is None
                     or abs((date.fromisoformat(str(nc)) - date.fromisoformat(str(oc))).days) >= P50_TOLERANCE_DAYS):
        why.append(f"vendor's date changed ({oc} -> {nc})")
    po, pn = old.get("p_miss_ros"), new.get("p_miss_ros")
    if (po is None) != (pn is None) or (po is not None and abs(pn - po) >= RISK_TOLERANCE):
        why.append(f"risk changed ({po} -> {pn})")
    key = "evidence_version" if ("evidence_version" in old and "evidence_version" in new) else "ledger_version"
    if old.get(key) != new.get(key):
        why.append(f"new evidence ({key} {old.get(key)} -> {new.get(key)})")
    return why


StillWanted = Callable[[str], bool]  # action_id -> should this action still happen?
StateFn = Callable[[Any], tuple[str, dict]]  # action -> (current state_hash, current snapshot)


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
                    diff: Optional[dict], rerequest_snapshot: Optional[dict] = None,
                    cancel_action: bool = False, why: Optional[str] = None) -> Optional[Approval]:
        """Invalidate `ap`; with `rerequest_snapshot`, request a fresh approval in the SAME transaction,
        so a crash can never leave the action waiting with no pending approval. With `cancel_action`
        the action is cancelled instead (nothing left waiting, nothing re-requested)."""
        stream = self._stream(ap.action_id)
        inv = Event(stream=stream, type=EventType.APPROVAL_INVALIDATED, sim_time=now,
                    payload={"approval_id": ap.id, "status": status, "old_hash": ap.state_hash,
                             "new_hash": new_hash, "diff": diff, "cancel_action": cancel_action, "why": why})
        if cancel_action:
            rerequest_snapshot = None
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
                                current_snapshot: Optional[dict] = None,
                                still_wanted: Optional[StillWanted] = None) -> bool:
        """True only if the approval is APPROVED, unexpired and the facts have not MATERIALLY changed.
        Otherwise invalidates it and, if the action is still wanted, requests a fresh approval
        (with the diff) atomically; if not, cancels the action."""
        ap = self.rm.approvals.get(approval_id)
        if ap is None or ap.status != ApprovalStatus.APPROVED:
            return False
        wanted = still_wanted(ap.action_id) if still_wanted else True
        old_snap = self.rm.approval_meta.get(approval_id, {}).get("snapshot", {})
        snap = current_snapshot if current_snapshot is not None else old_snap
        if now <= ap.expires_at and wanted:
            if ap.state_hash == current_state_hash or not material_change(old_snap, snap):
                return True
        why = material_change(old_snap, snap)
        changed = ap.state_hash != current_state_hash and bool(why)
        self._invalidate(ap, now, status="invalidated" if changed else "expired", new_hash=current_state_hash,
                         diff=diff_snapshots(old_snap, snap) if changed else None, rerequest_snapshot=snap,
                         cancel_action=not wanted, why="; ".join(why) if changed else
                         ("no longer needed" if not wanted else "expired"))
        return False

    def expire_stale(self, now: datetime, still_wanted: Optional[StillWanted] = None,
                     state_fn: Optional[StateFn] = None) -> list[str]:
        """Pending approvals past their deadline expire (never auto-approved). Re-requested only if
        the action is still wanted; otherwise the action is cancelled. With `state_fn` the re-request
        is bound to the current facts (and shows the diff when they moved materially)."""
        out = []
        for ap in self.rm.pending_approvals():
            if now > ap.expires_at:
                old_snap = self.rm.approval_meta.get(ap.id, {}).get("snapshot", {})
                new_hash, snap, diff = ap.state_hash, old_snap, None
                action = self.rm.actions.get(ap.action_id)
                if state_fn is not None and action is not None:
                    cur_hash, cur_snap = state_fn(action)
                    if cur_snap:  # no forecast yet -> keep the old facts
                        new_hash, snap = cur_hash, cur_snap
                        if material_change(old_snap, cur_snap):
                            diff = diff_snapshots(old_snap, cur_snap)
                wanted = still_wanted(ap.action_id) if still_wanted else True
                self._invalidate(ap, now, status="expired", new_hash=new_hash, diff=diff,
                                 rerequest_snapshot=snap, cancel_action=not wanted,
                                 why="expired" if wanted else "expired, no longer needed")
                out.append(ap.id)
        return out

    def withdraw_unwanted(self, now: datetime, still_wanted: StillWanted) -> list[str]:
        """Withdraw pending approvals whose action is no longer needed (e.g. the item was delivered)."""
        out = []
        for ap in self.rm.pending_approvals():
            if not still_wanted(ap.action_id):
                self._invalidate(ap, now, status="invalidated", new_hash=ap.state_hash, diff=None,
                                 cancel_action=True, why="no longer needed")
                out.append(ap.id)
        return out

    def pending(self) -> list[Approval]:
        return self.rm.pending_approvals()

    def current_for(self, action_id: str) -> Optional[Approval]:
        aps = [ap for ap in self.rm.approvals.values() if ap.action_id == action_id]
        return max(aps, key=lambda a: (a.requested_at, a.id)) if aps else None
