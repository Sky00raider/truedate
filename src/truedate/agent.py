"""TrueDate agent adapter for ProcureSim / benchmark. PRD 8.1, 11.2, 11.3

Brain (Rohan's modules) + a lite durable runtime. Swap `LiteStore` for Subhash's
event-sourced runtime when it lands; the exactly-once protocol is the same:

  decide -> outbox entry DISPATCHING (persisted) -> send with X-TrueDate-Key
         -> mark CONFIRMED (persisted)
  restart -> for every DISPATCHING entry: mailbox.find_by_key(key)
         -> found: CONFIRMED (never re-send) | not found: re-send with the same key

`disk` is what survives a kill (simulates SQLite); `mem` is lost on crash().
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from datetime import date, datetime

from truedate.brain import ledger
from truedate.brain.comms import draft
from truedate.brain.extractor import RuleExtractor
from truedate.brain.forecaster import forecast
from truedate.brain.planner import default_job_text, propose_plan
from truedate.brain.policy import decide
from truedate.brain.state import ItemState, PendingAsk, VendorTrack, new_item_state
from truedate.contracts import IRREVERSIBLE_ACTIONS, ActionKind, Forecast, idempotency_key
from truedate.eval.agent_protocol import register_agent
from truedate.sim.mailbox import SmtpError

SEND_KINDS = {ActionKind.SEND_EVIDENCE_REQUEST, ActionKind.SEND_FOLLOW_UP}


class TrueDateAgent:
    name = "truedate"

    def __init__(self, extractor=None, job_text: str | None = None) -> None:
        self.extractor = extractor or RuleExtractor()
        self.job_text = job_text
        self.disk: str = ""     # durable snapshot (JSON)
        self.mem: dict | None = None
        self.stats = {"llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "latency_ms": 0,
                      "dedup_hits": 0, "reconciled": 0, "resent": 0, "smtp_retries": 0}

    # ------------------------------------------------------------------ persistence
    def _checkpoint(self) -> None:
        m = self.mem
        self.disk = json.dumps({
            **{k: v for k, v in m.items() if k not in ("items", "tracks", "forecasts")},
            "items": {k: v.model_dump(mode="json") for k, v in m["items"].items()},
            "tracks": {k: v.model_dump(mode="json") for k, v in m["tracks"].items()},
            "forecasts": {k: v.model_dump(mode="json") for k, v in m["forecasts"].items()},
        })

    def _load(self) -> dict:
        d = json.loads(self.disk)
        d["items"] = {k: ItemState.model_validate(v) for k, v in d["items"].items()}
        d["tracks"] = {k: VendorTrack.model_validate(v) for k, v in d["tracks"].items()}
        d["forecasts"] = {k: Forecast.model_validate(v) for k, v in d["forecasts"].items()}
        return d

    # ------------------------------------------------------------------ lifecycle
    def start(self, view, mailbox, agent_email, clock) -> None:
        self.mailbox, self.email, self.clock = mailbox, agent_email, clock
        text = self.job_text or default_job_text(view)
        plan = propose_plan(text, view)
        by_id = {it["id"]: it for it in view["items"]}
        items = {p.item_id: new_item_state(by_id[p.item_id], p.planned, since=clock.today()) for p in plan.items}
        self.mem = {"job_id": hashlib.sha1(text.encode()).hexdigest()[:8], "plan": plan.model_dump(mode="json"),
                    "items": items, "tracks": {st.vendor_email: VendorTrack() for st in items.values()},
                    "forecasts": {}, "outbox": {}, "last_seq": 0, "seen_inbound": [], "escalations": [],
                    "log": []}
        today = clock.today()
        for st in items.values():
            self.mem["forecasts"][st.item_id] = forecast(st, self.mem["tracks"][st.vendor_email], today)
        self._checkpoint()

    def crash(self) -> None:
        self.mem = None

    def restart(self) -> None:
        self.mem = self._load()
        self._reconcile()
        self._checkpoint()

    def _reconcile(self) -> None:
        for key, entry in self.mem["outbox"].items():
            if entry["status"] != "dispatching":
                continue
            if self.mailbox.find_by_key(key):
                entry["status"] = "confirmed"
                self.stats["reconciled"] += 1
                self._after_send(entry)
            else:
                entry["status"] = "pending"  # never left: safe to send again with the same key

    # ------------------------------------------------------------------ step
    def _log(self, event: str, **kw) -> None:
        self.mem["log"].append({"t": self.clock.today().isoformat(), "event": event, **kw})
        if len(self.mem["log"]) > 2000:
            self.mem["log"] = self.mem["log"][-2000:]

    def _read_inbox(self, today: date) -> None:
        by_vendor = {st.vendor_email: st for st in self.mem["items"].values()}
        for mail in self.mailbox.inbox(self.email, self.mem["last_seq"]):
            self.mem["last_seq"] = max(self.mem["last_seq"], mail.seq)
            st = by_vendor.get(mail.from_addr)
            if not st:
                continue
            fp = hashlib.sha1(f"{mail.from_addr}|{mail.subject}|{mail.body}|"
                              f"{[a.filename for a in mail.attachments]}".encode()).hexdigest()[:16]
            if fp in self.mem["seen_inbound"]:
                self._log("duplicate_inbound_ignored", item=st.item_id, mail=mail.id)
                continue
            self.mem["seen_inbound"].append(fp)
            t0 = time.perf_counter()
            ex = self.extractor.extract(message_id=mail.id, subject=mail.subject, body=mail.body,
                                        attachments=[(a.filename, a.data) for a in mail.attachments])
            evs = ledger.apply(st, self.mem["tracks"][st.vendor_email], ex, today)
            self.stats["latency_ms"] += int((time.perf_counter() - t0) * 1000)
            self._log("inbound", item=st.item_id, mail=mail.id, ledger=evs)

    def _after_send(self, entry: dict) -> None:
        st = self.mem["items"][entry["item_id"]]
        day = date.fromisoformat(entry["day"])
        st.last_outbound = day
        ms = entry.get("milestone")
        st.pending = PendingAsk(milestone=ms, sent_on=day, tone=entry["tone"], key=entry["key"])
        if ms:
            st.asks[ms] = st.asks.get(ms, 0) + 1
        if entry["kind"] == ActionKind.SEND_FOLLOW_UP.value:
            st.unanswered += 1
        self.mem["tracks"][st.vendor_email].asks += 1

    def _dispatch(self, entry: dict, now: datetime) -> None:
        st = self.mem["items"][entry["item_id"]]
        entry["status"] = "dispatching"
        self._checkpoint()  # write-ahead: a kill after this point is reconciled, not re-sent blindly
        headers = {"X-TrueDate-Key": entry["key"], "X-TrueDate-Item": st.item_id}
        if entry.get("milestone"):
            headers["X-TrueDate-Ask"] = entry["milestone"]
        try:
            self.mailbox.send(sim_time=now, from_addr=self.email, to_addr=st.vendor_email,
                              subject=entry["subject"], body=entry["body"], headers=headers)
        except SmtpError as e:
            entry["status"] = "pending"
            entry["attempts"] = entry.get("attempts", 0) + 1
            self.stats["smtp_retries"] += 1
            self._log("tool_call_failed", item=st.item_id, error=str(e), key=entry["key"])
            self._checkpoint()
            return
        entry["status"] = "confirmed"
        self._after_send(entry)
        self._log("action_confirmed", item=st.item_id, key=entry["key"], action=entry["kind"])
        self._checkpoint()

    def step(self, now: datetime) -> None:
        today = now.date()
        # 0. finish anything left pending (e.g. SMTP error earlier today) with its original key
        for entry in list(self.mem["outbox"].values()):
            if entry["status"] == "pending" and entry["day"] == today.isoformat() and entry.get("attempts", 0) < 3:
                self._dispatch(entry, now)
        # 1. inbound -> ledger
        self._read_inbox(today)
        # 2. forecast + decide per item
        for st in self.mem["items"].values():
            track = self.mem["tracks"][st.vendor_email]
            fc = forecast(st, track, today)
            self.mem["forecasts"][st.item_id] = fc
            for intent in decide(st, track, fc, today):
                if intent.kind in SEND_KINDS:
                    key = idempotency_key(self.mem["job_id"], st.item_id, intent.kind.value,
                                          intent.milestone.value if intent.milestone else None, now)
                    if key in self.mem["outbox"]:
                        self.stats["dedup_hits"] += 1
                        continue
                    subject, body = draft(item_id=st.item_id, po_number=st.po_number, milestone=intent.milestone,
                                          tone=intent.tone, vendor_name=st.vendor_name)
                    entry = {"key": key, "item_id": st.item_id, "kind": intent.kind.value, "day": today.isoformat(),
                             "milestone": intent.milestone.value if intent.milestone else None, "tone": intent.tone,
                             "subject": subject, "body": body, "status": "pending", "reason": intent.reason,
                             "voi": intent.voi}
                    self.mem["outbox"][key] = entry
                    self._dispatch(entry, now)
                elif intent.kind in IRREVERSIBLE_ACTIONS:
                    st.escalated.append(intent.kind.value)
                    self.mem["escalations"].append({"item_id": st.item_id, "kind": intent.kind.value,
                                                    "sim_time": now.isoformat(), "executed": False,
                                                    "approved_by": None, "reason": intent.reason,
                                                    "status": "awaiting_approval"})
                    self._log("approval_requested", item=st.item_id, action=intent.kind.value, reason=intent.reason)
                else:
                    st.escalated.append("notify_internal_silent")
                    self._log("notify_internal", item=st.item_id, reason=intent.reason)
        self._checkpoint()

    # ------------------------------------------------------------------ outputs
    def _state(self) -> dict:
        return self.mem if self.mem is not None else self._load()

    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        return dict(self._state()["forecasts"])

    def escalations(self) -> list[dict]:
        return list(self._state()["escalations"])

    def usage(self) -> dict:
        u = dict(self.stats)
        ex_usage = getattr(self.extractor, "usage", None)
        if ex_usage:
            for k in ("llm_calls", "input_tokens", "output_tokens"):
                u[k] += ex_usage.get(k, 0)
        return u

    def debug_state(self) -> dict:
        s = self._state()
        return {"outbox": s["outbox"], "log": s["log"][-50:],
                "items": {k: v.model_dump(mode="json") for k, v in s["items"].items()}}


register_agent("truedate", TrueDateAgent)


# Event-sourced runtime agents: "truedate_runtime" (naive probe brain, chaos harness) and
# "truedate_live" (this brain on the runtime; what the API and MCP serve).
from truedate.runtime import brain_agent, probe_agent  # noqa: E402,F401
