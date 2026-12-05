"""Rebuild read models (items, milestones, actions, approvals, forecasts) from events.

Owner: Subhash | PRD: 11.1

The read model is a pure function of the event log: `project(events)` from scratch and an
incrementally-updated `Projector` must always agree (invariant 4, PRD 11.5).

Payload conventions for runtime-owned events (brain-owned events are stored as given):

  JobCreated          {job_id, text}
  PlanProposed        {job_id, plan}
  PlanConfirmed       {job_id, plan?}
  WakeScheduled       {wake_id, target, at}
  WokeUp              {wake_id}
  InboundReceived     {message_id, address, mail_seq, from, to, subject, body_ref, attachments[],
                       item_id, fingerprint, duplicate_of, in_reply_to}
  DecisionMade        {decision_key, ...}             recorded LLM / policy decision
  ForecastComputed    {forecast: <Forecast json>}
  LedgerUpdated       {item_id, version, ...}
  ActionProposed      {action: <Action json>, milestone}
  ApprovalRequested   {approval: <Approval json>, snapshot}
  ApprovalDecided     {approval_id, decision: approved|rejected, decided_by, note}
  ApprovalInvalidated {approval_id, status: invalidated|expired, old_hash, new_hash, diff}
  ActionDispatched    {action_id, attempt}
  ActionConfirmed     {action_id, provider_msg_id, reconciled, executed_at, effect}
  ActionFailed        {action_id, error, retryable, attempt, next_attempt_at}
  ToolCallFailed      {tool, error, action_id?}
  SecurityFlagged     {item_id, ...}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from truedate.contracts import (
    Action, ActionStatus, Approval, ApprovalStatus, Event, EventType, IRREVERSIBLE_ACTIONS,
)


@dataclass
class ReadModel:
    last_seq: int = 0
    jobs: dict[str, dict] = field(default_factory=dict)
    actions: dict[str, Action] = field(default_factory=dict)
    outbox_meta: dict[str, dict] = field(default_factory=dict)  # action_id -> attempts, errors, effect...
    approvals: dict[str, Approval] = field(default_factory=dict)
    approval_meta: dict[str, dict] = field(default_factory=dict)  # approval_id -> snapshot, diff, reason
    wakes: dict[str, dict] = field(default_factory=dict)  # wake_id -> {target, at, done}
    forecasts: dict[str, dict] = field(default_factory=dict)  # item_id -> latest Forecast json
    forecast_history: dict[str, list[dict]] = field(default_factory=dict)
    ledger: dict[str, dict] = field(default_factory=dict)  # item_id -> latest LedgerUpdated payload
    messages: dict[str, dict] = field(default_factory=dict)  # inbound + outbound, by id
    inbound_cursor: dict[str, int] = field(default_factory=dict)  # address -> last mail seq
    fingerprints: dict[str, str] = field(default_factory=dict)  # inbound fingerprint -> first message id
    decisions: dict[str, dict] = field(default_factory=dict)  # decision_key -> payload
    security_flags: list[dict] = field(default_factory=list)
    tool_failures: int = 0
    usage: dict[str, float] = field(default_factory=lambda: {
        "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "llm_calls": 0, "latency_ms": 0})

    # ---- queries ------------------------------------------------------------
    def actions_with_status(self, *statuses: ActionStatus) -> list[Action]:
        return sorted((a for a in self.actions.values() if a.status in statuses), key=lambda a: a.created_at)

    def pending_approvals(self) -> list[Approval]:
        return sorted((a for a in self.approvals.values() if a.status == ApprovalStatus.PENDING),
                      key=lambda a: a.requested_at)

    def open_wakes(self) -> list[dict]:
        return sorted((w for w in self.wakes.values() if not w["done"]), key=lambda w: (w["at"], w["wake_id"]))

    def snapshot(self) -> dict[str, Any]:
        """JSON-comparable dump, used by the replay invariant."""
        return {
            "last_seq": self.last_seq, "jobs": self.jobs,
            "actions": {k: v.model_dump(mode="json") for k, v in sorted(self.actions.items())},
            "outbox_meta": dict(sorted(self.outbox_meta.items())),
            "approvals": {k: v.model_dump(mode="json") for k, v in sorted(self.approvals.items())},
            "approval_meta": dict(sorted(self.approval_meta.items())),
            "wakes": dict(sorted(self.wakes.items())), "forecasts": dict(sorted(self.forecasts.items())),
            "ledger": dict(sorted(self.ledger.items())), "messages": dict(sorted(self.messages.items())),
            "inbound_cursor": self.inbound_cursor, "fingerprints": self.fingerprints,
            "decisions": dict(sorted(self.decisions.items())), "security_flags": self.security_flags,
            "tool_failures": self.tool_failures, "usage": self.usage,
        }


def _dt(s: str | datetime | None) -> datetime | None:
    if s is None or isinstance(s, datetime):
        return s
    return datetime.fromisoformat(s)


class Projector:
    def __init__(self, rm: ReadModel | None = None):
        self.rm = rm or ReadModel()

    def apply_all(self, events: Iterable[Event]) -> ReadModel:
        for e in events:
            self.apply(e)
        return self.rm

    def apply(self, e: Event) -> None:
        rm = self.rm
        if e.seq is not None:
            if e.seq <= rm.last_seq:
                return  # already applied (listener + catch-up overlap)
            rm.last_seq = e.seq
        if e.llm:
            u = rm.usage
            u["input_tokens"] += e.llm.input_tokens
            u["output_tokens"] += e.llm.output_tokens
            u["cost_usd"] = round(u["cost_usd"] + e.llm.cost_usd, 6)
            u["llm_calls"] += 1
            u["latency_ms"] += e.llm.latency_ms
        p = e.payload
        handler = getattr(self, "_on_" + e.type.value, None)
        if handler:
            handler(e, p)

    # ---- jobs ---------------------------------------------------------------
    def _on_JobCreated(self, e, p):
        self.rm.jobs[p["job_id"]] = {"job_id": p["job_id"], "text": p.get("text", ""), "status": "planning",
                                     "plan": None, "created_at": e.sim_time.isoformat()}

    def _on_PlanProposed(self, e, p):
        job = self.rm.jobs.setdefault(p["job_id"], {"job_id": p["job_id"], "text": "", "created_at": None})
        job.update(plan=p.get("plan"), status="plan_proposed")

    def _on_PlanConfirmed(self, e, p):
        job = self.rm.jobs.setdefault(p["job_id"], {"job_id": p["job_id"], "text": "", "created_at": None})
        if p.get("plan") is not None:
            job["plan"] = p["plan"]
        job.update(status="running", confirmed_at=e.sim_time.isoformat())

    # ---- scheduler ----------------------------------------------------------
    def _on_WakeScheduled(self, e, p):
        self.rm.wakes.setdefault(p["wake_id"], {"wake_id": p["wake_id"], "target": p["target"], "at": p["at"],
                                                "done": False})

    def _on_WokeUp(self, e, p):
        w = self.rm.wakes.get(p["wake_id"])
        if w:
            w["done"] = True

    # ---- inbound / brain ----------------------------------------------------
    def _on_InboundReceived(self, e, p):
        rm = self.rm
        rm.messages[p["message_id"]] = {**p, "direction": "in", "sim_time": e.sim_time.isoformat()}
        addr = p.get("address")
        if addr is not None and p.get("mail_seq") is not None:
            rm.inbound_cursor[addr] = max(rm.inbound_cursor.get(addr, 0), int(p["mail_seq"]))
        if p.get("fingerprint") and not p.get("duplicate_of"):
            rm.fingerprints.setdefault(p["fingerprint"], p["message_id"])

    def _on_DecisionMade(self, e, p):
        if "decision_key" in p:
            self.rm.decisions[p["decision_key"]] = p

    def _on_ForecastComputed(self, e, p):
        fc = p.get("forecast", p)
        item = fc.get("item_id")
        if item:
            self.rm.forecasts[item] = fc
            self.rm.forecast_history.setdefault(item, []).append(fc)

    def _on_LedgerUpdated(self, e, p):
        if p.get("item_id"):
            self.rm.ledger[p["item_id"]] = p

    def _on_SecurityFlagged(self, e, p):
        self.rm.security_flags.append({**p, "sim_time": e.sim_time.isoformat()})

    def _on_ToolCallFailed(self, e, p):
        self.rm.tool_failures += 1

    # ---- actions + outbox ---------------------------------------------------
    def _on_ActionProposed(self, e, p):
        a = Action.model_validate(p["action"])
        self.rm.actions[a.id] = a
        self.rm.outbox_meta[a.id] = {"attempts": 0, "next_attempt_at": None, "last_error": None,
                                     "reconciled": False, "provider_msg_id": None,
                                     "milestone": p.get("milestone"), "job_id": p.get("job_id"),
                                     "irreversible": a.kind in IRREVERSIBLE_ACTIONS}

    def _set(self, action_id: str, **kw) -> Action | None:
        a = self.rm.actions.get(action_id)
        if a is None:
            return None
        self.rm.actions[action_id] = a.model_copy(update=kw)
        return self.rm.actions[action_id]

    def _on_ActionDispatched(self, e, p):
        self._set(p["action_id"], status=ActionStatus.DISPATCHING)
        meta = self.rm.outbox_meta.get(p["action_id"])
        if meta is not None:
            meta["attempts"] = int(p.get("attempt", meta["attempts"] + 1))

    def _on_ActionConfirmed(self, e, p):
        a = self._set(p["action_id"], status=ActionStatus.CONFIRMED,
                      executed_at=_dt(p.get("executed_at")) or e.sim_time)
        meta = self.rm.outbox_meta.get(p["action_id"])
        if meta is not None:
            meta.update(reconciled=bool(p.get("reconciled")), provider_msg_id=p.get("provider_msg_id"),
                        effect=p.get("effect"))
        if a is not None and p.get("provider_msg_id") and a.payload.get("to"):
            self.rm.messages[p["provider_msg_id"]] = {
                "message_id": p["provider_msg_id"], "direction": "out", "item_id": a.item_id,
                "to": a.payload.get("to"), "subject": a.payload.get("subject"),
                "idempotency_key": a.idempotency_key, "action_id": a.id, "sim_time": e.sim_time.isoformat()}

    def _on_ActionFailed(self, e, p):
        status = ActionStatus.FAILED_RETRYABLE if p.get("retryable") else ActionStatus.FAILED_FINAL
        self._set(p["action_id"], status=status)
        meta = self.rm.outbox_meta.get(p["action_id"])
        if meta is not None:
            meta.update(last_error=p.get("error"), next_attempt_at=p.get("next_attempt_at"))

    # ---- approvals ----------------------------------------------------------
    def _on_ApprovalRequested(self, e, p):
        ap = Approval.model_validate(p["approval"])
        self.rm.approvals[ap.id] = ap
        self.rm.approval_meta[ap.id] = {"snapshot": p.get("snapshot", {}), "diff": p.get("diff"),
                                        "replaces": p.get("replaces"), "reason": p.get("reason")}
        self._set(ap.action_id, status=ActionStatus.AWAITING_APPROVAL, approval_id=ap.id)

    def _on_ApprovalDecided(self, e, p):
        ap = self.rm.approvals.get(p["approval_id"])
        if ap is None:
            return
        approved = p["decision"] == "approved"
        self.rm.approvals[ap.id] = ap.model_copy(update={
            "status": ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED,
            "decided_by": p.get("decided_by"), "note": p.get("note")})
        self.rm.approval_meta.setdefault(ap.id, {})["decided_at"] = e.sim_time.isoformat()
        self._set(ap.action_id, status=ActionStatus.PENDING if approved else ActionStatus.CANCELLED)

    def _on_ApprovalInvalidated(self, e, p):
        ap = self.rm.approvals.get(p["approval_id"])
        if ap is None:
            return
        status = ApprovalStatus.EXPIRED if p.get("status") == "expired" else ApprovalStatus.INVALIDATED
        self.rm.approvals[ap.id] = ap.model_copy(update={"status": status})
        meta = self.rm.approval_meta.setdefault(ap.id, {})
        meta.update(invalidated_at=e.sim_time.isoformat(), diff=p.get("diff"), new_hash=p.get("new_hash"),
                    why=p.get("why"))
        a = self.rm.actions.get(ap.action_id)
        if a is not None and a.status in (ActionStatus.PENDING, ActionStatus.AWAITING_APPROVAL):
            self._set(ap.action_id, status=ActionStatus.CANCELLED if p.get("cancel_action")
                      else ActionStatus.AWAITING_APPROVAL)


def project(events: Iterable[Event]) -> ReadModel:
    return Projector().apply_all(events)


def rebuild(store) -> ReadModel:
    return project(store.read_all())
