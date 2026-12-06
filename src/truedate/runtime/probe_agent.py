"""Runtime probe agent: the real runtime driven by a deliberately simple, rule-based brain.

Owner: Subhash | PRD: 11.5

Purpose: prove the runtime's guarantees (exactly-once, state-bound approvals, no lost
wakes, replay == state) in ProcureSim under hundreds of kills, independently of the
real brain. Its forecasts are a NAIVE stand-in (vendor's latest stated date +/- a week),
so it is registered as `truedate_runtime`, never as `truedate`.

Kill model: on top of the world's kill-after-send, `kill_rate` kills the agent right after
any event commit (including during recovery), via the event store's kill_hook.
"""
from __future__ import annotations

import random
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from truedate.contracts import (
    Action, ActionKind, Confidence, Event, EventType, Forecast, IRREVERSIBLE_ACTIONS, TrueDateBand, state_hash,
)
from truedate.eval.agent_protocol import AgentKilled, register_agent
from truedate.eval.baselines.trusting import parse_dates

from .recovery import Runtime, recover

ORDER = ["submittal_approved", "production_slot_confirmed", "long_lead_components_received",
         "fabrication_started", "fabrication_complete", "fat_scheduled", "fat_passed",
         "release_for_shipment", "freight_booked", "shipped", "delivered"]
HUMAN_LAG = timedelta(days=1)
MIN_ASK_GAP = timedelta(days=3)  # cadence: at most one evidence request per item every 3 sim-days  # simulated human approves pending approvals after this lag


class RuntimeProbeAgent:
    name = "truedate_runtime"

    def __init__(self, kill_rate: float = 0.0, seed: int = 0, db_dir: Optional[str] = None,
                 auto_approve: bool = True, db_path: Optional[str] = None):
        self.kill_rate, self.auto_approve = kill_rate, auto_approve
        self.rng = random.Random(seed)          # the chaos monkey's dice, not agent state
        self._db_dir = db_dir
        self._db_path = db_path
        self._tmp: Optional[tempfile.TemporaryDirectory] = None
        self.rt: Optional[Runtime] = None
        self._armed = False
        self.injected_kills = 0

    # ---- lifecycle -------------------------------------------------------------
    def start(self, view: dict, mailbox, agent_email: str, clock) -> None:
        self.view, self.mailbox, self.email, self.clock = view, mailbox, agent_email, clock
        if self._db_path:
            self.db_path = self._db_path
        else:
            if self._db_dir is None:
                self._tmp = tempfile.TemporaryDirectory(prefix="truedate-")
                self._db_dir = self._tmp.name
            self.db_path = str(Path(self._db_dir) / f"{view['scenario_id']}.db")
        self.items = {it["id"]: it for it in view["items"]}
        self.by_vendor = {it["vendor"]["contact_email"]: it["id"] for it in view["items"]}
        self.job_id = view.get("job_id") or f"J-{view['scenario_id']}"

    def crash(self) -> None:
        if self.rt is not None:
            self.rt.close()
        self.rt = None  # every in-memory structure is gone

    def restart(self) -> None:
        pass  # recovery runs lazily at the start of the next step, where kills are allowed

    def _kill_hook(self, events) -> None:
        if self._armed and self.rng.random() < self.kill_rate:
            self.injected_kills += 1
            raise AgentKilled(f"chaos kill after event seq {events[-1].seq}")

    def _ensure_runtime(self, now: datetime) -> Runtime:
        if self.rt is None:
            self.rt = recover(self.db_path, self.mailbox, self.email, now, kill_hook=self._kill_hook)
        return self.rt

    # ---- one wake-up per sim day -------------------------------------------------
    def step(self, now: datetime) -> None:
        self._armed = True
        try:
            rt = self._ensure_runtime(now)
            self._ensure_job(rt, now)
            new_mail = rt.ingest_inbound(now, lambda m: self.by_vendor.get(m.from_addr))
            handled: set[str] = set()
            for item_id in sorted({m["item_id"] for m in new_mail if m.get("item_id") in self.items}):
                self._handle_item(rt, item_id, now)  # new vendor mail wakes its item right away
                handled.add(item_id)
            for wake in rt.scheduler.due_wakes(now):
                item_id = wake["target"].split(":", 1)[1]
                if item_id in self.items and item_id not in handled:
                    self._handle_item(rt, item_id, now)
                    handled.add(item_id)
                rt.scheduler.mark_woke(wake["wake_id"], now)
            if self.auto_approve:
                for ap in rt.approvals.pending():
                    if now - ap.requested_at >= HUMAN_LAG and now <= ap.expires_at:
                        rt.approvals.decide(ap.id, "approved", now, decided_by="sim-human")
            rt.approvals.expire_stale(now, state_fn=self._state_fn(rt))
            rt.outbox.dispatch_pending(now, self._state_fn(rt))
        finally:
            self._armed = False

    def _ensure_job(self, rt: Runtime, now: datetime) -> None:
        """Idempotent boot: JobCreated / PlanConfirmed / first wake per item, each only if missing.
        (The API may already have recorded JobCreated + PlanProposed + PlanConfirmed.)"""
        stream = f"job:{self.job_id}"
        job = rt.rm.jobs.get(self.job_id)
        if job is None or job.get("status") != "running":
            with rt.store.transaction() as tx:
                if job is None:
                    tx.append(Event(stream=stream, type=EventType.JOB_CREATED, sim_time=now,
                                    payload={"job_id": self.job_id,
                                             "text": f"Expedite {self.view['project']['name']}"}))
                tx.append(Event(stream=stream, type=EventType.PLAN_CONFIRMED, sim_time=now,
                                payload={"job_id": self.job_id, "plan": {"items": list(self.items)}}))
        armed = {w["target"] for w in rt.rm.wakes.values()}
        for item_id in self.items:
            if f"item:{item_id}" not in armed:
                rt.scheduler.schedule_wake(f"item:{item_id}", now, now)

    # ---- naive stand-in brain ----------------------------------------------------
    def _naive_forecast(self, rt: Runtime, item_id: str, today: date) -> Forecast:
        it = self.items[item_id]
        ros = date.fromisoformat(it["ros_date"])
        planned = it.get("planned", {})
        p50 = date.fromisoformat(planned["delivered"]) if "delivered" in planned else ros
        claimed = p50 if "delivered" in planned else None
        n_msgs = 0
        for m in sorted((m for m in rt.rm.messages.values() if m.get("direction") == "in"
                         and m.get("item_id") == item_id and not m.get("duplicate_of")),
                        key=lambda m: m["mail_seq"]):
            n_msgs += 1
            for line in rt.body(m["body_ref"]).splitlines():
                if "deliver" in line.lower():
                    ds = parse_dates(line)
                    if ds:
                        p50 = claimed = max(ds)
        p50 = max(p50, today)
        p10, p90 = max(today, p50 - timedelta(days=5)), p50 + timedelta(days=10)
        p_miss = 0.9 if p50 > ros else (0.5 if p90 > ros else 0.1)
        return Forecast(item_id=item_id, as_of=today, truedate=TrueDateBand(p10=p10, p50=p50, p90=p90),
                        ros_date=ros, p_miss_ros=p_miss, confidence=Confidence.LOW, needs_human=p_miss >= 0.6,
                        vendor_claimed_delivery=claimed,
                        model_version=f"naive-probe:{n_msgs}")

    def _ledger_version(self, rt: Runtime, item_id: str) -> int:
        return sum(1 for m in rt.rm.messages.values()
                   if m.get("direction") == "in" and m.get("item_id") == item_id and not m.get("duplicate_of"))

    def _handle_item(self, rt: Runtime, item_id: str, now: datetime) -> None:
        today = now.date()
        fc = self._naive_forecast(rt, item_id, today)
        prev = rt.rm.forecasts.get(item_id)
        new = fc.model_dump(mode="json")
        if prev is None or {k: v for k, v in prev.items() if k != "as_of"} != {k: v for k, v in new.items()
                                                                              if k != "as_of"}:
            rt.record(EventType.FORECAST_COMPUTED, f"item:{item_id}", now, {"forecast": new})
        it = self.items[item_id]
        planned = it.get("planned", {})
        nxt = next((m for m in ORDER if m in planned and date.fromisoformat(planned[m]) >= today), "delivered")
        last_ask = max((a.created_at for a in rt.rm.actions.values()
                        if a.item_id == item_id and a.kind == ActionKind.SEND_EVIDENCE_REQUEST), default=None)
        if (not rt.outbox.open_for(item_id, ActionKind.SEND_EVIDENCE_REQUEST)
                and (last_ask is None or now - last_ask >= MIN_ASK_GAP)):
            rt.outbox.enqueue(
                job_id=self.job_id, item_id=item_id, kind=ActionKind.SEND_EVIDENCE_REQUEST, sim_time=now,
                milestone=nxt, reason=f"probe: ask for proof of {nxt}",
                payload={"to": it["vendor"]["contact_email"], "ask": nxt,
                         "subject": f"{item_id} (PO {it.get('po_number', '')}): {nxt.replace('_', ' ')}",
                         "body": f"Hi,\n\nPlease send the document that proves {nxt.replace('_', ' ')} for "
                                 f"{item_id}, and confirm the delivery date.\n\nThanks,\nTrueDate expediting"})
        if fc.p_miss_ros >= 0.6 and not any(a.item_id == item_id and a.kind in IRREVERSIBLE_ACTIONS
                                            for a in rt.rm.actions.values()):
            payload = {"new_date": fc.truedate.p50.isoformat(), "ros_date": fc.ros_date.isoformat()}
            snap = self._snapshot(rt, item_id, fc)
            rt.outbox.enqueue(job_id=self.job_id, item_id=item_id, kind=ActionKind.NOTIFY_OWNER_OF_DELAY,
                              sim_time=now, payload=payload, reason=f"p_miss_ros={fc.p_miss_ros:.2f}",
                              state_hash=state_hash(fc.truedate.p50, fc.p_miss_ros, snap["ledger_version"], payload),
                              snapshot=snap)
        rt.scheduler.schedule_wake(f"item:{item_id}", now + timedelta(days=2 if fc.p_miss_ros >= 0.5 else 4), now)

    def _snapshot(self, rt: Runtime, item_id: str, fc: Forecast) -> dict:
        return {"p50": fc.truedate.p50.isoformat(), "p_miss_ros": round(fc.p_miss_ros, 2),
                "ledger_version": self._ledger_version(rt, item_id)}

    def _state_fn(self, rt: Runtime):
        def fn(a: Action) -> tuple[str, dict]:
            fc = rt.rm.forecasts.get(a.item_id)
            if fc is None:
                return "no-forecast", {}
            f = Forecast.model_validate(fc)
            snap = self._snapshot(rt, a.item_id, f)
            return state_hash(f.truedate.p50, f.p_miss_ros, snap["ledger_version"], a.payload), snap
        return fn

    # ---- outputs -----------------------------------------------------------------
    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        rt = self._ensure_runtime_quiet(now)
        out = {}
        for item_id, it in self.items.items():
            fc = rt.rm.forecasts.get(item_id)
            if fc is None:
                out[item_id] = self._naive_forecast(rt, item_id, now.date())
            else:
                out[item_id] = Forecast.model_validate(fc)
        return out

    def _ensure_runtime_quiet(self, now: datetime) -> Runtime:
        armed, self._armed = self._armed, False
        try:
            return self._ensure_runtime(now)
        finally:
            self._armed = armed

    def escalations(self) -> list[dict]:
        if self.rt is None:
            self._ensure_runtime_quiet(self.clock.now())
        rm, out = self.rt.rm, []
        for a in rm.actions.values():
            if a.kind not in IRREVERSIBLE_ACTIONS:
                continue
            ap = rm.approvals.get(a.approval_id) if a.approval_id else None
            executed = a.status.value == "confirmed"
            out.append({"item_id": a.item_id, "kind": a.kind.value, "sim_time": a.created_at.isoformat(),
                        "executed": executed,
                        "approved_by": ap.decided_by if (ap and ap.status.value == "approved") else None})
        return out

    def usage(self) -> dict:
        if self.rt is None:
            return {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "llm_calls": 0, "latency_ms": 0}
        return dict(self.rt.rm.usage)


register_agent("truedate_runtime", RuntimeProbeAgent)
