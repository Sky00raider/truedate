"""Outbox + Effect Gateway. PENDING -> DISPATCHING -> CONFIRMED|FAILED. UNIQUE(idempotency_key). Sends with X-TrueDate-Key header.

Owner: Subhash | PRD: 11.2

Exactly-once, step by step:
  enqueue   one transaction: claim UNIQUE(idempotency_key) + ActionProposed (+ ApprovalRequested
            for irreversible actions). The same intent replayed -> same key -> existing action
            returned ("dedup hit"), nothing new is recorded or sent.
  dispatch  1. commit ActionDispatched (status DISPATCHING)
            2. perform the effect; mail carries X-TrueDate-Key and Message-ID <key@truedate.local>
            3. commit ActionConfirmed
  recover   any action still DISPATCHING crashed between 1 and 3. Ask the provider
            (mailbox.find_by_key): found -> ActionConfirmed(reconciled=True), NOT resent;
            not found -> sent again with the same key. If the provider cannot be asked,
            the action stays DISPATCHING: we never send while unsure.

Effects: an action whose payload has `to` is an email (to/subject/body). Anything else is an
internal effect (logged only, e.g. request_call, update_forecast_note), confirmed directly.
Irreversible actions only execute with a valid, state-bound approval (approvals.py).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable, Optional

from truedate.contracts import (
    Action, ActionKind, ActionStatus, Event, EventType, IRREVERSIBLE_ACTIONS, idempotency_key,
)
from truedate.sim.mailbox import SmtpError

from .approvals import Approvals, approval_requested_event, new_approval
from .event_store import EventStore
from .projector import ReadModel

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
# returns (current_state_hash, snapshot) for an irreversible action about to execute
StateFn = Callable[[Action], tuple[str, dict]]


def action_id_for(key: str) -> str:
    return "act_" + key[:16]


class Outbox:
    def __init__(self, store: EventStore, rm: ReadModel, approvals: Approvals, mailbox, agent_email: str,
                 max_attempts: int = MAX_ATTEMPTS):
        self.store, self.rm, self.approvals = store, rm, approvals
        self.mailbox, self.agent_email, self.max_attempts = mailbox, agent_email, max_attempts
        self.dedup_hits = 0  # in-memory counter for the UI; correctness never depends on it

    # ---- enqueue --------------------------------------------------------------
    def enqueue(self, *, job_id: str, item_id: Optional[str], kind: ActionKind, sim_time: datetime,
                milestone: Optional[str] = None, payload: Optional[dict] = None, reason: str = "",
                state_hash: Optional[str] = None, snapshot: Optional[dict] = None,
                causation_id: Optional[str] = None, key: Optional[str] = None) -> tuple[Action, bool]:
        """Record an intent exactly once. Returns (action, created). Irreversible kinds need
        `state_hash` (+ `snapshot` for the approval card) and start AWAITING_APPROVAL."""
        kind = ActionKind(kind)
        key = key or idempotency_key(job_id, item_id, kind.value, milestone, sim_time)
        irreversible = kind in IRREVERSIBLE_ACTIONS
        if irreversible and not state_hash:
            raise ValueError(f"{kind.value} is irreversible: enqueue needs a state_hash")
        stream = f"item:{item_id}" if item_id else f"job:{job_id}"
        with self.store.transaction() as tx:
            existing = tx.idem_lookup(key)
            if existing:
                self.dedup_hits += 1
                return self.rm.actions[existing], False
            action = Action(id=action_id_for(key), item_id=item_id, kind=kind, payload=dict(payload or {}),
                            idempotency_key=key, status=ActionStatus.PENDING, reason=reason, created_at=sim_time)
            ev = tx.append(Event(stream=stream, type=EventType.ACTION_PROPOSED, sim_time=sim_time,
                                 causation_id=causation_id,
                                 payload={"action": action.model_dump(mode="json"), "milestone": milestone,
                                          "job_id": job_id}))
            tx.idem_claim(key, action.id, ev.seq)
            if irreversible:
                ap = new_approval(action.id, 0, state_hash, sim_time, self.approvals.ttl_days)
                tx.append(approval_requested_event(stream, ap, snapshot or {}, reason=reason))
        return self.rm.actions[action.id], True

    # ---- dispatch -------------------------------------------------------------
    def _due(self, now: datetime) -> list[Action]:
        out = []
        for a in self.rm.actions_with_status(ActionStatus.PENDING, ActionStatus.FAILED_RETRYABLE):
            nxt = self.rm.outbox_meta.get(a.id, {}).get("next_attempt_at")
            if nxt is None or datetime.fromisoformat(nxt) <= now:
                out.append(a)
        return out

    def dispatch_pending(self, now: datetime, state_fn: Optional[StateFn] = None,
                         still_wanted=None) -> list[Action]:
        """Dispatch every due action. Irreversible ones re-check their approval against
        `state_fn(action)` first; without `state_fn` they are not executed."""
        done = []
        for a in self._due(now):
            if a.kind in IRREVERSIBLE_ACTIONS:
                if state_fn is None or not a.approval_id:
                    continue
                cur_hash, snap = state_fn(a)
                if not self.approvals.validate_before_execute(a.approval_id, cur_hash, now, snap,
                                                              still_wanted=still_wanted):
                    continue
            self._dispatch(a, now)
            done.append(self.rm.actions[a.id])
        return done

    def _stream(self, a: Action) -> str:
        return f"item:{a.item_id}" if a.item_id else "job:outbox"

    def _dispatch(self, a: Action, now: datetime) -> None:
        attempt = int(self.rm.outbox_meta.get(a.id, {}).get("attempts", 0)) + 1
        self.store.append(Event(stream=self._stream(a), type=EventType.ACTION_DISPATCHED, sim_time=now,
                                payload={"action_id": a.id, "attempt": attempt}))
        self._perform(a, now, attempt)

    def _perform(self, a: Action, now: datetime, attempt: int) -> None:
        p = a.payload
        if not p.get("to"):
            self._confirm(a, now, provider_msg_id=None, reconciled=False, effect="internal")
            return
        headers = {"X-TrueDate-Key": a.idempotency_key}
        if a.item_id:
            headers["X-TrueDate-Item"] = a.item_id
        ask = p.get("ask") or self.rm.outbox_meta.get(a.id, {}).get("milestone")
        if ask:
            headers["X-TrueDate-Ask"] = ask
        try:
            mail = self.mailbox.send(sim_time=now, from_addr=self.agent_email, to_addr=p["to"],
                                     subject=p.get("subject", ""), body=p.get("body", ""), headers=headers,
                                     in_reply_to=p.get("in_reply_to"))
        except SmtpError as e:  # never catch AgentKilled / BaseException: a kill must stay a kill
            retryable = attempt < self.max_attempts
            backoff = timedelta(hours=min(2 ** (attempt - 1), 24))
            self.store.append_many([
                Event(stream=self._stream(a), type=EventType.TOOL_CALL_FAILED, sim_time=now,
                      payload={"tool": "mailbox.send", "error": str(e), "action_id": a.id, "attempt": attempt}),
                Event(stream=self._stream(a), type=EventType.ACTION_FAILED, sim_time=now,
                      payload={"action_id": a.id, "error": str(e), "retryable": retryable, "attempt": attempt,
                               "next_attempt_at": (now + backoff).isoformat() if retryable else None}),
            ])
            return
        self._confirm(a, now, provider_msg_id=mail.id, reconciled=False, effect="email")

    def _confirm(self, a: Action, now: datetime, provider_msg_id: Optional[str], reconciled: bool,
                 effect: str) -> None:
        self.store.append(Event(stream=self._stream(a), type=EventType.ACTION_CONFIRMED, sim_time=now,
                                payload={"action_id": a.id, "provider_msg_id": provider_msg_id,
                                         "reconciled": reconciled, "executed_at": now.isoformat(),
                                         "effect": effect}))

    # ---- recovery -------------------------------------------------------------
    def reconcile_dispatching(self, now: datetime) -> dict[str, int]:
        """Close the crashed-after-send window. Never double-sends."""
        stats = {"reconciled": 0, "resent": 0, "unknown": 0}
        for a in self.rm.actions_with_status(ActionStatus.DISPATCHING):
            if not a.payload.get("to"):
                self._confirm(a, now, provider_msg_id=None, reconciled=True, effect="internal")
                stats["reconciled"] += 1
                continue
            try:
                hits = self.mailbox.find_by_key(a.idempotency_key)
            except Exception as e:  # provider unreachable: stay DISPATCHING, do not guess
                self.store.append(Event(stream=self._stream(a), type=EventType.TOOL_CALL_FAILED, sim_time=now,
                                        payload={"tool": "mailbox.find_by_key", "error": str(e),
                                                 "action_id": a.id}))
                stats["unknown"] += 1
                continue
            sent = [m for m in hits if m.from_addr == self.agent_email]
            if sent:
                self._confirm(a, now, provider_msg_id=sent[0].id, reconciled=True, effect="email")
                stats["reconciled"] += 1
            else:
                attempt = int(self.rm.outbox_meta.get(a.id, {}).get("attempts", 1))
                self._perform(a, now, attempt)
                stats["resent"] += 1
        return stats

    # ---- views ----------------------------------------------------------------
    def open_for(self, item_id: str, kind: Optional[ActionKind] = None) -> list[Action]:
        live = (ActionStatus.PENDING, ActionStatus.DISPATCHING, ActionStatus.FAILED_RETRYABLE,
                ActionStatus.AWAITING_APPROVAL, ActionStatus.PROPOSED)
        return [a for a in self.rm.actions_with_status(*live)
                if a.item_id == item_id and (kind is None or a.kind == kind)]
