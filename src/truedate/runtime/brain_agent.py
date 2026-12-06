"""TrueDate brain on the event-sourced runtime ("truedate_live"): what the API and MCP serve.

Owner: Subhash (runtime) + Rohan/Niranjan (brain) | PRD: 8, 9, 11, 13

The brain modules (extractor, ledger, forecaster, VoI, policy, comms) are unchanged and pure.
This adapter replaces `TrueDateAgent`'s JSON snapshot ("LiteStore") with the runtime:

- Brain state (an `ItemState` per item, a `VendorTrack` per vendor) is a *fold over the event
  log*, never stored on its own. `BrainFold.apply` handles three event types:
    EvidenceExtracted  -> ledger.apply(...)       (the extractor's output, recorded once:
                                                   an LLM extraction is never re-run on replay)
    ActionProposed     -> escalation bookkeeping  (policy never proposes the same escalation twice)
    ActionConfirmed    -> "we asked on day D"     (pending ask, ask counts, follow-up tone)
  A crash drops the fold; recovery rebuilds it from SQLite, so replay == live state by construction.
- Every effect goes through the outbox (idempotency key per intent per sim-day, write-ahead
  DISPATCHING, reconcile by key after a crash). Irreversible intents wait for a state-bound
  approval whose snapshot is the brain's own P50 / P(miss ROS) / ledger version.
- Read models for the API: ForecastComputed (when the band changes), LedgerUpdated (claim vs proof
  per milestone), SecurityFlagged (injection / suspicious documents).
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import date, datetime, timedelta

from truedate.brain import ledger
from truedate.brain.comms import draft
from truedate.brain.extractor import Extraction, RuleExtractor
from truedate.brain.forecaster import forecast
from truedate.brain.planner import fill_chain
from truedate.brain.policy import ESCALATE_AT, NOTIFY_OWNER_AT, decide
from truedate.brain.state import ItemState, PendingAsk, VendorTrack, new_item_state
from truedate.contracts import (
    IRREVERSIBLE_ACTIONS,
    MILESTONE_ORDER,
    ActionKind,
    Event,
    EventType,
    Forecast,
    LLMUsage,
    MilestoneType,
    state_hash,
)
from truedate.eval.agent_protocol import register_agent

from .probe_agent import RuntimeProbeAgent
from .recovery import Runtime

SEND_KINDS = {ActionKind.SEND_EVIDENCE_REQUEST, ActionKind.SEND_FOLLOW_UP}
IRREVERSIBLE = {k.value for k in IRREVERSIBLE_ACTIONS}


def _plan_chain(item: dict) -> dict[MilestoneType, date]:
    known = {MilestoneType(k): date.fromisoformat(str(v)) for k, v in (item.get("planned") or {}).items()}
    return fill_chain(known)


def brain_forecast(st: ItemState, track: VendorTrack, today: date) -> Forecast:
    fc = forecast(st, track, today)
    if fc.model_version == "v0":  # the forecaster leaves delivered items unlabelled
        fc = fc.model_copy(update={"model_version": "delivered-proven"})
    return fc


def _json(x):
    return json.loads(json.dumps(x, default=str))


class BrainFold:
    """Brain state as a pure function of the event log (see module docstring)."""

    def __init__(self, items: dict[str, dict], since: date):
        self.items: dict[str, ItemState] = {iid: new_item_state(it, _plan_chain(it), since=since)
                                            for iid, it in items.items()}
        self.tracks: dict[str, VendorTrack] = {st.vendor_email: VendorTrack() for st in self.items.values()}
        self.seq = 0
        self.extracted: set[str] = set()                       # message ids already in the ledger
        self.versions: dict[str, int] = {iid: 0 for iid in self.items}
        self.evidence_versions: dict[str, int] = {iid: 0 for iid in self.items}  # material evidence only
        self.last_ledger_events: dict[str, list[dict]] = {}
        self._actions: dict[str, dict] = {}                    # action_id -> what _after_send needs
        self.content_seen: dict[str, str] = {}                 # content fingerprint -> first message id

    def catch_up(self, store) -> None:
        for e in store.read_all(after_seq=self.seq):
            self.apply(e)
            self.seq = e.seq

    def apply(self, e: Event) -> None:
        p = e.payload
        if e.type == EventType.EVIDENCE_EXTRACTED:
            st = self.items.get(p.get("item_id"))
            if st is None or p["message_id"] in self.extracted:
                return
            self.extracted.add(p["message_id"])
            if p.get("content_fp"):
                self.content_seen.setdefault(p["content_fp"], p["message_id"])
            if p.get("repeat_of"):
                return  # word-for-word repeat of an earlier reply: no new information
            ex = Extraction.model_validate(p["extraction"])
            evs = ledger.apply(st, self.tracks[st.vendor_email], ex, date.fromisoformat(p["day"]))
            self.versions[st.item_id] += 1
            if any(x["kind"] in ("proven", "vendor_admitted_slip", "security_flag")
                   or (x["kind"] == "doc_check" and x.get("verdict") != "verified") for x in evs):
                self.evidence_versions[st.item_id] += 1
            self.last_ledger_events[st.item_id] = evs
        elif e.type == EventType.ACTION_PROPOSED:
            a = p["action"]
            self._actions[a["id"]] = {"item_id": a["item_id"], "kind": a["kind"], "milestone": p.get("milestone"),
                                      "tone": int((a.get("payload") or {}).get("tone", 1)),
                                      "day": str(a["created_at"])[:10], "key": a["idempotency_key"]}
            st = self.items.get(a["item_id"])
            if st is not None and a["kind"] in IRREVERSIBLE:
                st.escalated.append(a["kind"])
            elif st is not None and a["kind"] == ActionKind.NOTIFY_INTERNAL.value:
                st.escalated.append("notify_internal_silent")
        elif e.type == EventType.ACTION_CONFIRMED:
            a = self._actions.get(p.get("action_id"))
            if a and a["kind"] in {k.value for k in SEND_KINDS}:
                sent = p.get("executed_at") or e.sim_time.isoformat()
                self._after_send({**a, "day": str(sent)[:10]})  # the day it actually left, not the day decided

    def _after_send(self, a: dict) -> None:
        st = self.items.get(a["item_id"])
        if st is None:
            return
        day = date.fromisoformat(a["day"])
        ms = MilestoneType(a["milestone"]) if a["milestone"] else None
        st.last_outbound = day
        st.pending = PendingAsk(milestone=ms, sent_on=day, tone=a["tone"], key=a["key"])
        if ms:
            st.asks[ms.value] = st.asks.get(ms.value, 0) + 1
        if a["kind"] == ActionKind.SEND_FOLLOW_UP.value:
            st.unanswered += 1
        self.tracks[st.vendor_email].asks += 1

    def state(self) -> dict:
        """Comparable dump (replay check)."""
        return {"items": {k: v.model_dump(mode="json") for k, v in sorted(self.items.items())},
                "tracks": {k: v.model_dump(mode="json") for k, v in sorted(self.tracks.items())},
                "versions": dict(sorted(self.versions.items())),
                "evidence_versions": dict(sorted(self.evidence_versions.items()))}

    def ledger_view(self, item_id: str) -> dict:
        st = self.items[item_id]
        claim = st.latest_delivery_claim()
        return _json({
            "item_id": item_id, "version": self.versions[item_id], "source": "brain",
            "milestones": [{"type": m.value, "planned_date": ms.planned, "claimed_date": ms.claimed,
                            "claim_done": ms.claim_done, "proven": ms.proven, "proven_date": ms.proven_date,
                            "evidence_grade": int(ms.grade),
                            "sources": [s.model_dump(mode="json") for s in ms.sources[-2:]]}
                           for m in MILESTONE_ORDER for ms in [st.milestones[m]]],
            "latest_delivery_claim": claim.model_dump(mode="json") if claim else None,
            "admitted_slip_on": st.admitted_slip_on, "pending_ask": st.pending.model_dump(mode="json") if st.pending else None,
            "unanswered": st.unanswered, "last_events": self.last_ledger_events.get(item_id, []),
        })


class BrainRuntimeAgent(RuntimeProbeAgent):
    """The real brain on the real runtime. Same lifecycle and kill model as the probe agent."""
    name = "truedate_live"

    def __init__(self, extractor=None, **kw):
        super().__init__(**kw)
        self.extractor = extractor or RuleExtractor()
        self.fold: BrainFold | None = None
        self._fold_ids: tuple[str, ...] = ()
        self._decided_on: dict[str, date] = {}  # item -> day its recorded forecast was last (re)confirmed

    def crash(self) -> None:
        super().crash()
        self.fold = None  # brain state is in-memory only: rebuilt from the log on the next step

    # ---- brain state ---------------------------------------------------------------
    def _since(self, rt: Runtime, now: datetime) -> date:
        job = rt.rm.jobs.get(self.job_id) if self.job_id else None
        at = (job or {}).get("confirmed_at") or (job or {}).get("created_at")
        return date.fromisoformat(at[:10]) if at else now.date()

    def brain(self, rt: Runtime, now: datetime) -> BrainFold:
        ids = tuple(sorted(self.items))
        if self.fold is None or self._fold_ids != ids:
            self.fold, self._fold_ids = BrainFold(self.items, self._since(rt, now)), ids
        self.fold.catch_up(rt.store)
        return self.fold

    def _ledger_version(self, rt: Runtime, item_id: str) -> int:
        return self.brain(rt, self.clock.now()).versions.get(item_id, 0)

    def _snapshot(self, rt: Runtime, item_id: str, fc: Forecast) -> dict:
        snap = super()._snapshot(rt, item_id, fc)
        fold = self.brain(rt, self.clock.now())
        snap["evidence_version"] = fold.evidence_versions.get(item_id, 0)
        claim = fold.items[item_id].latest_delivery_claim() if item_id in fold.items else None
        snap["vendor_claim"] = claim.date.isoformat() if claim else None
        return snap

    def _still_wanted(self, rt: Runtime, fold: BrainFold, now: datetime):
        """An irreversible action stays wanted while its item is undelivered and still clearly at risk
        (0.1 below the trigger, so small forecast wiggles don't flip it)."""
        triggers = {ActionKind.ESCALATE_TO_VENDOR_MANAGEMENT.value: ESCALATE_AT,
                    ActionKind.NOTIFY_OWNER_OF_DELAY.value: NOTIFY_OWNER_AT}
        today = now.date()

        def fn(action_id: str) -> bool:
            a = rt.rm.actions.get(action_id)
            st = fold.items.get(a.item_id) if a else None
            if a is None or st is None:
                return True
            if st.delivered_on:
                return False
            rec = rt.rm.forecasts.get(a.item_id)
            p = rec["p_miss_ros"] if rec else brain_forecast(st, fold.tracks[st.vendor_email], today).p_miss_ros
            return p >= triggers.get(a.kind.value, 0.0) - 0.1
        return fn

    def forecast_now(self, item_id: str, today: date) -> Forecast:
        rt = self._ensure_runtime_quiet(datetime.combine(today, datetime.min.time()))
        fold = self.brain(rt, datetime.combine(today, datetime.min.time()))
        st = fold.items[item_id]
        return brain_forecast(st, fold.tracks[st.vendor_email], today)

    # ---- one wake-up ------------------------------------------------------------------
    def step(self, now: datetime) -> None:
        self._armed = True
        try:
            rt = self._ensure_runtime(now)
            self._ensure_job(rt, now)
            rt.ingest_inbound(now, lambda m: self.by_vendor.get(m.from_addr))
            fold = self.brain(rt, now)
            self._extract_pending(rt, fold, now)
            self._publish_ledger(rt, fold, now)
            for wake in rt.scheduler.due_wakes(now):
                rt.scheduler.mark_woke(wake["wake_id"], now)
            for item_id in list(self.items):  # plan order
                self._think(rt, fold, item_id, now)
            if self.auto_approve:
                for ap in rt.approvals.pending():
                    if now - ap.requested_at >= timedelta(days=1) and now <= ap.expires_at:
                        rt.approvals.decide(ap.id, "approved", now, decided_by="sim-human")
            wanted = self._still_wanted(rt, fold, now)
            rt.approvals.withdraw_unwanted(now, wanted)
            rt.approvals.expire_stale(now, still_wanted=wanted, state_fn=self._state_fn(rt))
            rt.outbox.dispatch_pending(now, self._state_fn(rt), still_wanted=wanted)
        finally:
            self._armed = False

    def _extract_pending(self, rt: Runtime, fold: BrainFold, now: datetime) -> None:
        """Every new, non-duplicate vendor message -> one EvidenceExtracted event (recorded, never re-run)."""
        msgs = sorted((m for m in rt.rm.messages.values()
                       if m.get("direction") == "in" and not m.get("duplicate_of")
                       and m.get("item_id") in fold.items and m["message_id"] not in fold.extracted),
                      key=lambda m: m.get("mail_seq") or 0)
        for m in msgs:
            atts = [(a["filename"], rt.store.get_blob(a["ref"]) or b"") for a in m.get("attachments", [])]
            body = rt.body(m["body_ref"])
            fp = hashlib.sha1(f"{m.get('from')}|{m.get('subject')}|{body}|{[a[0] for a in atts]}".encode()).hexdigest()[:16]
            if fp in fold.content_seen:  # same words again (re-sent or a copy-paste reply): nothing new to learn
                rt.record(EventType.EVIDENCE_EXTRACTED, f"item:{m['item_id']}", now,
                          {"item_id": m["item_id"], "message_id": m["message_id"], "day": now.date().isoformat(),
                           "content_fp": fp, "repeat_of": fold.content_seen[fp]})
                fold.catch_up(rt.store)
                continue
            before = dict(getattr(self.extractor, "usage", {}) or {})
            t0 = time.perf_counter()
            ex = self.extractor.extract(message_id=m["message_id"], subject=m.get("subject", ""),
                                        body=body, attachments=atts)
            ms = int((time.perf_counter() - t0) * 1000)
            after = getattr(self.extractor, "usage", {}) or {}
            llm = None
            if after.get("llm_calls", 0) > before.get("llm_calls", 0):
                llm = LLMUsage(model=getattr(self.extractor, "model", self.extractor.name),
                               input_tokens=after.get("input_tokens", 0) - before.get("input_tokens", 0),
                               output_tokens=after.get("output_tokens", 0) - before.get("output_tokens", 0),
                               latency_ms=ms)
            rt.record(EventType.EVIDENCE_EXTRACTED, f"item:{m['item_id']}", now,
                      {"item_id": m["item_id"], "message_id": m["message_id"], "day": now.date().isoformat(),
                       "extractor": getattr(self.extractor, "name", "rule"), "content_fp": fp,
                       "extraction": ex.model_dump(mode="json")}, llm=llm)
            fold.catch_up(rt.store)

    def _publish_ledger(self, rt: Runtime, fold: BrainFold, now: datetime) -> None:
        """Read models for the API: ledger per item, and security flags the ledger raised."""
        for item_id, st in fold.items.items():
            prev = rt.rm.ledger.get(item_id)
            recorded_flags = [f for f in rt.rm.security_flags if f.get("item_id") == item_id]
            new_flags = st.security_flags[len(recorded_flags):]
            if prev is not None and prev.get("version") == fold.versions[item_id] and not new_flags:
                continue
            with rt.store.transaction() as tx:
                for f in new_flags:
                    tx.append(Event(stream=f"item:{item_id}", type=EventType.SECURITY_FLAGGED, sim_time=now,
                                    payload=_json({"item_id": item_id, **f})))
                if prev is None or prev.get("version") != fold.versions[item_id]:
                    tx.append(Event(stream=f"item:{item_id}", type=EventType.LEDGER_UPDATED, sim_time=now,
                                    payload=fold.ledger_view(item_id)))

    def _think(self, rt: Runtime, fold: BrainFold, item_id: str, now: datetime) -> None:
        today = now.date()
        st = fold.items[item_id]
        track = fold.tracks[st.vendor_email]
        fc = brain_forecast(st, track, today)
        prev = rt.rm.forecasts.get(item_id)
        new = fc.model_dump(mode="json")
        if prev is None or {k: v for k, v in prev.items() if k != "as_of"} != {k: v for k, v in new.items()
                                                                              if k != "as_of"}:
            rt.record(EventType.FORECAST_COMPUTED, f"item:{item_id}", now, {"forecast": new})
        self._decided_on[item_id] = today
        open_send = any(rt.outbox.open_for(item_id, k) for k in SEND_KINDS)
        for intent in decide(st, track, fc, today):
            ms = intent.milestone.value if intent.milestone else None
            if intent.kind in SEND_KINDS:
                if open_send:  # one in flight (e.g. SMTP retrying): never stack a second ask
                    continue
                subject, body = draft(item_id=item_id, po_number=st.po_number, milestone=intent.milestone,
                                      tone=intent.tone, vendor_name=st.vendor_name)
                rt.outbox.enqueue(job_id=self.job_id, item_id=item_id, kind=intent.kind, sim_time=now,
                                  milestone=ms, reason=intent.reason,
                                  payload={"to": st.vendor_email, "subject": subject, "body": body, "ask": ms,
                                           "tone": intent.tone, "voi": _json(intent.voi)})
                open_send = True
            elif intent.kind in IRREVERSIBLE_ACTIONS:
                payload = {"new_date": fc.truedate.p50.isoformat(), "ros_date": fc.ros_date.isoformat()}
                snap = self._snapshot(rt, item_id, fc)
                rt.outbox.enqueue(job_id=self.job_id, item_id=item_id, kind=intent.kind, sim_time=now,
                                  payload=payload, reason=intent.reason, snapshot=snap,
                                  state_hash=state_hash(fc.truedate.p50, fc.p_miss_ros, snap["ledger_version"],
                                                        payload))
            else:  # notify_internal: reversible, internal effect
                rt.outbox.enqueue(job_id=self.job_id, item_id=item_id, kind=intent.kind, sim_time=now,
                                  payload={"note": intent.reason}, reason=intent.reason)
        if not rt.scheduler.next_wake_for(f"item:{item_id}"):
            nxt = datetime.combine(today + timedelta(days=1), now.time())
            rt.scheduler.schedule_wake(f"item:{item_id}", nxt, now)

    # ---- outputs -----------------------------------------------------------------------
    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        """The forecast each item was *decided on* today (recorded in the log); fresh only if none yet."""
        rt = self._ensure_runtime_quiet(now)
        armed, self._armed = self._armed, False
        try:
            fold = self.brain(rt, now)
        finally:
            self._armed = armed
        today, out = now.date(), {}
        for iid, st in fold.items.items():
            rec = rt.rm.forecasts.get(iid)
            if rec is not None and self._decided_on.get(iid) == today:
                out[iid] = Forecast.model_validate({**rec, "as_of": today.isoformat()})
            else:
                out[iid] = brain_forecast(st, fold.tracks[st.vendor_email], today)
        return out


register_agent("truedate_live", BrainRuntimeAgent)
