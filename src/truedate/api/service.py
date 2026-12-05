"""LiveService: the one object behind REST (app.py) and MCP (mcp_server.py).

Owner: Subhash | PRD: 13, 14

- Owns the live agent (runtime + brain) on DB_PATH, ticking on the sim clock.
- Sim clock: follows ProcureSim's `data/sim_clock.json` while `python -m truedate.sim.run`
  is writing it (external mode); otherwise an internal clock advanced by POST /sim/advance.
- Chaos controls for the demo: kill, kill mid-send, SMTP errors, duplicate inbound, clock jump.
  A "kill" drops every in-memory structure and recovers from SQLite, exactly like a restart
  (`docker compose kill api && docker compose up api` does the same for real).

Brain: until Rohan's brain lands, the engine is the runtime probe agent (naive forecasts,
labelled `model_version=naive-probe`). Swap `_make_engine` when `truedate` is registered.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from truedate.contracts import (
    ActionStatus, ApprovalStatus, EventType, Forecast, IRREVERSIBLE_ACTIONS, MILESTONE_ORDER,
)
from truedate.contracts.scenario import Scenario
from truedate.eval.agent_protocol import AgentKilled
from truedate.runtime.invariants import check_all
from truedate.runtime.probe_agent import RuntimeProbeAgent
from truedate.runtime.recovery import Runtime
from truedate.sim.mailbox import Attachment, InMemoryMailbox
from truedate.sim.vendors import vendor_email

EXTERNAL_CLOCK_FRESH_S = 15.0
TYPE_WORDS = {"mv_switchgear": ("switchgear", "swgr"), "ups": ("ups",), "generator": ("generator", "genset", "gen"),
              "transformer": ("transformer", "xfmr")}


class ServiceError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# ---- clock ---------------------------------------------------------------------------
class LiveClock:
    def __init__(self, start: datetime, clock_file: str | Path):
        self.clock_file = Path(clock_file)
        self._internal = start

    def _external(self) -> Optional[datetime]:
        try:
            if time.time() - self.clock_file.stat().st_mtime > EXTERNAL_CLOCK_FRESH_S:
                return None
            return datetime.fromisoformat(json.loads(self.clock_file.read_text())["sim_time"])
        except (OSError, ValueError, KeyError):
            return None

    @property
    def mode(self) -> str:
        return "external" if self._external() else "internal"

    def now(self) -> datetime:
        ext = self._external()
        if ext is not None:
            self._internal = max(self._internal, ext)  # if the sim stops, keep going from its last time
            return ext
        return self._internal

    def today(self) -> date:
        return self.now().date()

    def advance(self, days: float) -> datetime:
        if self.mode == "external":
            raise ServiceError("the sim clock is driven by ProcureSim (sim.run); stop it to time-warp here", 409)
        if days <= 0:
            raise ServiceError("days must be > 0")
        self._internal += timedelta(days=days)
        return self._internal


# ---- mailbox wrapper for "kill mid-send" ------------------------------------------------
class KillSwitchMailbox:
    def __init__(self, inner):
        self.inner, self.armed = inner, False

    def send(self, **kw):
        mail = self.inner.send(**kw)
        if self.armed:
            self.armed = False
            raise AgentKilled(f"chaos: killed right after sending {mail.id}, before recording it")
        return mail

    def __getattr__(self, name):
        return getattr(self.inner, name)


def default_mailbox():
    if os.getenv("MAILBOX", "mailpit") == "memory":
        return InMemoryMailbox()
    from truedate.sim.mailpit_client import MailpitMailbox
    return MailpitMailbox(smtp_host=os.getenv("MAILPIT_SMTP_HOST", "localhost"),
                          smtp_port=int(os.getenv("MAILPIT_SMTP_PORT", "1025")),
                          api=os.getenv("MAILPIT_API", "http://localhost:8025"))


def _jsonable(x: Any) -> Any:
    return json.loads(json.dumps(x, default=str))


# ---- service --------------------------------------------------------------------------
class LiveService:
    def __init__(self, db_path: Optional[str] = None, mailbox=None, agent_email: Optional[str] = None,
                 scenario_path: Optional[str] = None, clock_file: Optional[str] = None,
                 auto_approve: Optional[bool] = None):
        self.lock = threading.RLock()
        self.db_path = db_path or os.getenv("DB_PATH", "./data/truedate.db")
        self.agent_email = agent_email or os.getenv("AGENT_EMAIL", "expediting@truedate.local")
        self.scenario_path = scenario_path or os.getenv("SCENARIO", "scenarios/demo.yaml")
        self.scenario = Scenario.load(self.scenario_path)
        self.mailbox = KillSwitchMailbox(mailbox if mailbox is not None else default_mailbox())
        self.clock = LiveClock(datetime.combine(self.scenario.start_sim_time, datetime.min.time()).replace(hour=9),
                               clock_file or os.getenv("SIM_CLOCK_FILE", "data/sim_clock.json"))
        if auto_approve is None:
            auto_approve = os.getenv("AUTO_APPROVE", "0") == "1"
        self.view = self._register_view()
        self.engine = RuntimeProbeAgent(db_path=self.db_path, auto_approve=auto_approve)
        self.engine.start(dict(self.view), self.mailbox, self.agent_email, self.clock)
        self.engine.job_id = None
        self.chaos_log: list[dict] = []
        self.last_step: Optional[datetime] = None
        self.last_error: Optional[str] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        with self.lock:
            last = self.rt.store.read_all(after_seq=max(0, self.rt.store.last_seq() - 1))
            if last:  # never restart the clock behind the log
                self.clock._internal = max(self.clock._internal, last[-1].sim_time)
            self._resume_running_job()

    # ---- setup ------------------------------------------------------------------
    def _register_view(self) -> dict:
        """The procurement register the planner works from: POs, vendors, ROS, planned milestones.
        No truth and no persona (agent_view strips them)."""
        view = self.scenario.agent_view()
        for it in view["items"]:
            it["vendor"]["contact_email"] = vendor_email(it["vendor"]["name"])
        view["agent_email"] = self.agent_email
        return view

    @property
    def rt(self) -> Runtime:
        return self.engine._ensure_runtime_quiet(self.clock.now())

    def _resume_running_job(self) -> None:
        running = [j for j in self.rt.rm.jobs.values() if j.get("status") == "running"]
        if running:
            job = sorted(running, key=lambda j: j.get("confirmed_at") or "")[-1]
            self._activate(job)

    def _activate(self, job: dict) -> None:
        self.engine.job_id = job["job_id"]
        ids = [i["id"] for i in (job.get("plan") or {}).get("items", [])] or list(self.engine.items)
        all_items = {it["id"]: it for it in self.view["items"]}
        self.engine.items = {i: all_items[i] for i in ids if i in all_items}

    @property
    def job_id(self) -> Optional[str]:
        return self.engine.job_id

    # ---- ticking ------------------------------------------------------------------
    def start_background(self, interval: float = 0.5) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, args=(interval,), daemon=True, name="truedate-agent")
            self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self, interval: float) -> None:
        last_forced = 0.0
        while not self._stop.is_set():
            now = self.clock.now()
            due = self.last_step is None or now > self.last_step or time.time() - last_forced > 10
            if due and self.job_id:
                self.tick()
                last_forced = time.time()
            self._stop.wait(interval)

    def tick(self) -> dict:
        """One agent wake-up at the current sim time. Safe to repeat: same-day intents dedupe."""
        with self.lock:
            if not self.job_id:
                return {"stepped": False, "reason": "no running job"}
            now = self.clock.now()
            try:
                self.engine.step(now)
                self.last_error = None
            except AgentKilled as k:
                self._crash_and_recover(str(k))
            except Exception as e:  # a tool outage must not kill the loop; it is retried next tick
                self.last_error = f"{type(e).__name__}: {e}"
            self.last_step = now
            return {"stepped": True, "sim_time": now.isoformat(), "error": self.last_error}

    def _crash_and_recover(self, reason: str) -> dict:
        t0 = time.perf_counter()
        self.engine.crash()  # every in-memory structure is gone
        rt = self.rt         # boot: replay -> rebuild -> reconcile outbox -> wakes re-armed
        entry = {"wall_time": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"), "sim_time": self.clock.now().isoformat(),
                 "reason": reason, "recovery": rt.last_recovery,
                 "recovery_ms": round((time.perf_counter() - t0) * 1000, 1)}
        self.chaos_log.append(entry)
        return entry

    # ---- jobs ---------------------------------------------------------------------
    def plan_from_text(self, text: str) -> dict:
        """Plan = register items the request mentions (all if none named) + milestone ladder + cadence.
        Uses Rohan's planner when it exists; otherwise this deterministic register lookup."""
        try:
            from truedate.brain import planner
            plan = planner.plan(text, self.view)  # type: ignore[attr-defined]
            if plan:
                return {**plan, "planner": "brain"}
        except (NotImplementedError, AttributeError, TypeError):
            pass
        words_in = set(re.findall(r"[a-z0-9]+", text.lower()))
        words_in |= {w[:-1] for w in words_in if w.endswith("s")}  # transformers -> transformer
        wanted = {t for t, words in TYPE_WORDS.items() if words_in & set(words)}
        items = [it for it in self.view["items"] if not wanted or it["type"] in wanted]
        return {
            "planner": "register-lookup",
            "project": self.view["project"],
            "items": [{"id": it["id"], "type": it["type"], "vendor": it["vendor"]["name"],
                       "vendor_email": it["vendor"]["contact_email"], "po_number": it.get("po_number"),
                       "ros_date": it["ros_date"],
                       "milestones": [{"type": m.value, "planned_date": it.get("planned", {}).get(m.value)}
                                      for m in MILESTONE_ORDER]} for it in items],
            "cadence": {"high_risk_days": 2, "low_risk_days": 4},
        }

    def create_job(self, text: str) -> dict:
        if not text or not text.strip():
            raise ServiceError("text is required")
        with self.lock:
            now = self.clock.now()
            job_id = "J-" + hashlib.sha256(f"{text}|{now.isoformat()}".encode()).hexdigest()[:8]
            plan = self.plan_from_text(text)
            if not plan["items"]:
                raise ServiceError("no register items match this request", 422)
            from truedate.contracts import Event
            with self.rt.store.transaction() as tx:
                tx.append(Event(stream=f"job:{job_id}", type=EventType.JOB_CREATED, sim_time=now,
                                payload={"job_id": job_id, "text": text}))
                tx.append(Event(stream=f"job:{job_id}", type=EventType.PLAN_PROPOSED, sim_time=now,
                                payload={"job_id": job_id, "plan": plan}))
            return {"job_id": job_id, "status": "plan_proposed", "plan": plan}

    def confirm_job(self, job_id: str) -> dict:
        with self.lock:
            job = self.rt.rm.jobs.get(job_id)
            if job is None:
                raise ServiceError(f"unknown job {job_id}", 404)
            if self.job_id and self.job_id != job_id:
                raise ServiceError(f"job {self.job_id} is already running (one live job in the demo)", 409)
            if job.get("status") != "running":
                self.rt.record(EventType.PLAN_CONFIRMED, f"job:{job_id}", self.clock.now(),
                               {"job_id": job_id, "plan": job.get("plan")})
            self._activate(self.rt.rm.jobs[job_id])
        self.tick()
        return self.job(job_id)

    def job(self, job_id: Optional[str] = None) -> dict:
        with self.lock:
            job_id = job_id or self.job_id
            job = self.rt.rm.jobs.get(job_id) if job_id else None
            if job is None:
                raise ServiceError(f"unknown job {job_id}", 404)
            items = self.items() if job_id == self.job_id else []
            return _jsonable({**job, "items_at_risk": sum(1 for i in items if i["p_miss_ros"] >= 0.6),
                              "n_items": len(items), "pending_approvals": len(self.rt.rm.pending_approvals())})

    def jobs(self) -> list[dict]:
        with self.lock:
            return _jsonable(list(self.rt.rm.jobs.values()))

    # ---- items + forecasts --------------------------------------------------------------
    def _forecast(self, item_id: str) -> Forecast:
        rm = self.rt.rm
        fc = rm.forecasts.get(item_id)
        if fc is not None:
            return Forecast.model_validate(fc)
        return self.engine._naive_forecast(self.rt, item_id, self.clock.today())

    def _item_or_404(self, item_id: str) -> dict:
        it = self.engine.items.get(item_id) or next((i for i in self.view["items"] if i["id"] == item_id), None)
        if it is None:
            raise ServiceError(f"unknown item {item_id}", 404)
        return it

    def items(self, threshold: float = 0.0) -> list[dict]:
        with self.lock:
            rm, out = self.rt.rm, []
            for item_id, it in self.engine.items.items():
                fc = self._forecast(item_id)
                planned = it.get("planned", {})
                out.append({
                    "id": item_id, "type": it["type"], "vendor": it["vendor"]["name"],
                    "po_number": it.get("po_number"), "ros_date": it["ros_date"],
                    "planned_delivery": planned.get("delivered"),
                    "vendor_claimed_delivery": (fc.vendor_claimed_delivery.isoformat()
                                                if fc.vendor_claimed_delivery else planned.get("delivered")),
                    "truedate": fc.truedate.model_dump(mode="json"), "p_miss_ros": fc.p_miss_ros,
                    "confidence": fc.confidence.value, "needs_human": fc.needs_human,
                    "model_version": fc.model_version,
                    "open_actions": sum(1 for a in rm.actions.values() if a.item_id == item_id
                                        and a.status not in (ActionStatus.CONFIRMED, ActionStatus.CANCELLED,
                                                             ActionStatus.FAILED_FINAL)),
                    "pending_approvals": sum(1 for ap in rm.pending_approvals()
                                             if rm.actions[ap.action_id].item_id == item_id),
                    "messages_in": sum(1 for m in rm.messages.values() if m.get("direction") == "in"
                                       and m.get("item_id") == item_id),
                    "security_flags": sum(1 for f in rm.security_flags if f.get("item_id") == item_id),
                })
            out = [i for i in out if i["p_miss_ros"] >= threshold]
            return sorted(out, key=lambda i: (-i["p_miss_ros"], i["id"]))

    def forecast(self, item_id: str) -> dict:
        with self.lock:
            self._item_or_404(item_id)
            return self._forecast(item_id).model_dump(mode="json")

    def explain(self, item_id: str) -> dict:
        with self.lock:
            fc = self.forecast(item_id)
            rm = self.rt.rm
            asks = [{"action_id": a.id, "kind": a.kind.value, "ask": a.payload.get("ask"), "reason": a.reason,
                     "status": a.status.value, "created_at": a.created_at.isoformat()}
                    for a in sorted(rm.actions.values(), key=lambda a: a.created_at) if a.item_id == item_id]
            return {"item_id": item_id, "truedate": fc["truedate"], "p_miss_ros": fc["p_miss_ros"],
                    "confidence": fc["confidence"], "drivers": fc["drivers"], "sources": fc["sources"],
                    "model_version": fc["model_version"], "agent_asks": asks[-10:],
                    "note": None if not fc["model_version"].startswith("naive") else
                    "naive placeholder forecast (vendor's latest date +/- a week) until the brain is wired in"}

    def item(self, item_id: str) -> dict:
        with self.lock:
            it = self._item_or_404(item_id)
            rm = self.rt.rm
            summary = next((i for i in self.items() if i["id"] == item_id), None)
            ledger = rm.ledger.get(item_id) or {"item_id": item_id, "version": 0, "source": "plan-only",
                                                "milestones": [{"type": m.value,
                                                                "planned_date": it.get("planned", {}).get(m.value),
                                                                "claimed_date": None, "proven": False,
                                                                "evidence_grade": 0} for m in MILESTONE_ORDER]}
            thread = []
            for m in rm.messages.values():
                if m.get("item_id") != item_id:
                    continue
                if m["direction"] == "in":
                    thread.append({"id": m["message_id"], "direction": "in", "from": m["from"], "subject": m["subject"],
                                   "sim_time": m.get("mail_sim_time") or m["sim_time"],
                                   "body": self.rt.body(m["body_ref"]), "untrusted": True,
                                   "duplicate_of": m.get("duplicate_of"),
                                   "attachments": [a["filename"] for a in m.get("attachments", [])]})
                else:
                    a = rm.actions.get(m.get("action_id"))
                    thread.append({"id": m["message_id"], "direction": "out", "to": m.get("to"),
                                   "subject": m.get("subject"), "sim_time": m["sim_time"],
                                   "body": a.payload.get("body") if a else None,
                                   "idempotency_key": m.get("idempotency_key")})
            thread.sort(key=lambda x: x["sim_time"])
            return _jsonable({
                "item": it, "summary": summary, "forecast": self._forecast(item_id).model_dump(mode="json"),
                "forecast_history": [{"as_of": f["as_of"], **f["truedate"], "p_miss_ros": f["p_miss_ros"]}
                                     for f in rm.forecast_history.get(item_id, [])],
                "ledger": ledger, "thread": thread,
                "actions": [self._action_view(a) for a in sorted(rm.actions.values(), key=lambda a: a.created_at)
                            if a.item_id == item_id],
                "approvals": [self._approval_view(ap) for ap in rm.approvals.values()
                              if rm.actions[ap.action_id].item_id == item_id],
                "security_flags": [f for f in rm.security_flags if f.get("item_id") == item_id],
            })

    # ---- actions + approvals ----------------------------------------------------------
    def _action_view(self, a) -> dict:
        meta = self.rt.rm.outbox_meta.get(a.id, {})
        return _jsonable({**a.model_dump(mode="json"), "irreversible": a.kind in IRREVERSIBLE_ACTIONS,
                          "attempts": meta.get("attempts", 0), "reconciled": meta.get("reconciled", False),
                          "last_error": meta.get("last_error"), "milestone": meta.get("milestone"),
                          "effect": meta.get("effect"), "provider_msg_id": meta.get("provider_msg_id")})

    def actions(self, status: Optional[str] = None, item_id: Optional[str] = None) -> list[dict]:
        with self.lock:
            acts = sorted(self.rt.rm.actions.values(), key=lambda a: a.created_at, reverse=True)
            return [self._action_view(a) for a in acts
                    if (status is None or a.status.value == status) and (item_id is None or a.item_id == item_id)]

    def _approval_view(self, ap) -> dict:
        rm = self.rt.rm
        a = rm.actions[ap.action_id]
        meta = rm.approval_meta.get(ap.id, {})
        fc = rm.forecasts.get(a.item_id) if a.item_id else None
        return _jsonable({**ap.model_dump(mode="json"), "action": self._action_view(a), "item_id": a.item_id,
                          "reason": meta.get("reason") or a.reason, "snapshot": meta.get("snapshot"),
                          "diff": meta.get("diff"), "replaces": meta.get("replaces"),
                          "invalidated_at": meta.get("invalidated_at"), "decided_at": meta.get("decided_at"),
                          "current_forecast": fc["truedate"] if fc else None,
                          "energization": self.view["project"]["energization"]})

    def approvals(self, status: Optional[str] = None) -> list[dict]:
        with self.lock:
            aps = sorted(self.rt.rm.approvals.values(), key=lambda a: a.requested_at, reverse=True)
            return [self._approval_view(ap) for ap in aps if status is None or ap.status.value == status]

    def decide(self, approval_id: str, decision: str, note: Optional[str] = None, decided_by: str = "human") -> dict:
        from truedate.runtime.approvals import ApprovalError
        with self.lock:
            try:
                self.rt.approvals.decide(approval_id, decision, self.clock.now(), decided_by=decided_by, note=note)
            except ApprovalError as e:
                raise ServiceError(str(e), 409)
        self.tick()  # an approved action executes now (re-validated against current facts)
        with self.lock:
            ap = self.rt.rm.approvals[approval_id]
            return self._approval_view(ap)

    # ---- events -----------------------------------------------------------------------
    def events(self, after: int = 0, limit: int = 200, type_: Optional[str] = None,
               stream: Optional[str] = None) -> list[dict]:
        with self.lock:
            evs = self.rt.store.read_all(after_seq=after, limit=None if (type_ or stream) else limit)
        out = []
        for e in evs:
            if type_ and e.type.value != type_:
                continue
            if stream and e.stream != stream:
                continue
            out.append(e.model_dump(mode="json"))
            if len(out) >= limit:
                break
        return out

    # ---- sim + chaos ------------------------------------------------------------------
    def advance(self, days: float) -> dict:
        with self.lock:
            self.clock.advance(days)
        return self.tick()

    def chaos(self, kind: str, **kw) -> dict:
        with self.lock:
            if kind == "kill":
                return self._crash_and_recover("chaos: kill -9 (in-process)")
            if kind == "kill_mid_send":
                self.mailbox.armed = True
                return {"armed": True, "detail": "the next successful email send will kill the agent before it "
                                                 "records the send; recovery must reconcile, not resend"}
            if kind == "smtp_errors":
                on = bool(kw.get("on", True))
                inner = self.mailbox.inner
                if hasattr(inner, "set_chaos"):
                    inner.set_chaos(int(kw.get("probability", 50)) if on else 0)
                elif isinstance(inner, InMemoryMailbox):
                    inner.fail_next_sends = int(kw.get("count", 3)) if on else 0
                return {"smtp_errors": on}
            if kind == "dup_inbound":
                return self._duplicate_last_inbound()
            if kind == "clock_jump":
                self.clock.advance(float(kw.get("days", 5)))
                return {"clock_jump_days": kw.get("days", 5), "sim_time": self.clock.now().isoformat()}
        raise ServiceError(f"unknown chaos kind {kind!r}; use kill | kill_mid_send | smtp_errors | dup_inbound | "
                           "clock_jump")

    def _duplicate_last_inbound(self) -> dict:
        rm = self.rt.rm
        ins = [m for m in rm.messages.values() if m.get("direction") == "in" and not m.get("duplicate_of")]
        if not ins:
            raise ServiceError("no inbound vendor mail to duplicate yet", 409)
        m = max(ins, key=lambda x: x["mail_seq"])
        atts = [Attachment(a["filename"], a["content_type"], self.rt.store.get_blob(a["ref"]) or b"")
                for a in m.get("attachments", [])]
        self.mailbox.inner.send(sim_time=datetime.fromisoformat(m["mail_sim_time"]), from_addr=m["from"],
                                to_addr=m["to"], subject=m["subject"], body=self.rt.body(m["body_ref"]),
                                attachments=atts, in_reply_to=m.get("in_reply_to"))
        return {"duplicated": m["message_id"], "detail": "same vendor mail delivered again; the agent must "
                                                         "record it as a duplicate and not act twice"}

    def invariants(self) -> dict:
        with self.lock:
            rt = self.rt
            v = check_all(rt.store, rt.rm, self.mailbox.inner, self.agent_email,
                          self.last_step or self.clock.now())
        return {"ok": not any(v.values()), "violations": v}

    def status(self) -> dict:
        with self.lock:
            rt = self.rt
            rm = rt.rm
            st = {s.value: 0 for s in ActionStatus}
            for a in rm.actions.values():
                st[a.status.value] += 1
            sent = [m for m in rm.messages.values() if m.get("direction") == "out"]
            return _jsonable({
                "sim_time": self.clock.now().isoformat(), "clock_mode": self.clock.mode,
                "scenario": self.scenario.scenario_id, "project": self.view["project"], "job_id": self.job_id,
                "events": rm.last_seq, "actions_by_status": st, "emails_sent": len(sent),
                "reconciled_after_crash": sum(1 for m in rm.outbox_meta.values() if m.get("reconciled")),
                "dedup_hits": rt.outbox.dedup_hits,
                "pending_approvals": len(rm.pending_approvals()),
                "usage": rm.usage, "kills": len(self.chaos_log), "chaos_log": self.chaos_log[-10:],
                "last_recovery": rt.last_recovery, "last_step": self.last_step, "last_error": self.last_error,
                "kill_mid_send_armed": self.mailbox.armed,
                "approvals_approved": sum(1 for a in rm.approvals.values() if a.status == ApprovalStatus.APPROVED),
            })

    def bench(self) -> dict:
        root = Path(os.getenv("BENCH_DIR", "bench/results"))
        out: dict[str, Any] = {}
        for name in ("test", "chaos"):
            p = root / f"{name}.json"
            if p.exists():
                data = json.loads(p.read_text())
                out[name] = ({a: r["aggregate"] for a, r in data.items()} if name == "test" else data.get("summary"))
        md = root / "test.md"
        out["table_md"] = md.read_text() if md.exists() else None
        return out

    def run_scenario(self, scenario_yaml: str, agent: str = "truedate_runtime") -> dict:
        """Run a ProcureSim scenario (YAML text) offline and return its metrics. For Kaya to test agents."""
        import yaml

        from truedate.eval.agent_protocol import get_agent
        from truedate.eval.metrics import run_metrics
        from truedate.sim.world import AGENT_EMAIL, World
        try:
            sc = Scenario.model_validate(yaml.safe_load(scenario_yaml))
        except Exception as e:
            raise ServiceError(f"invalid scenario: {e}", 422)
        run = World(sc).run(get_agent(agent)).to_dict()
        m = run_metrics(run, sc, AGENT_EMAIL)
        return _jsonable({k: v for k, v in m.items()})
