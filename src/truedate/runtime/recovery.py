"""Boot: replay -> rebuild -> reconcile outbox -> re-arm scheduler. Reuse recorded LLM decisions.

Owner: Subhash | PRD: 11.3

`Runtime` is the one object the agent loop, the API and the MCP server hold:

    rt = recover(db_path, mailbox, agent_email, now)   # after any crash or on first boot
    rt.ingest_inbound(now)                              # vendor mail -> InboundReceived (deduped)
    rt.decide(key, now, fn)                             # recorded decision: replay never re-calls fn
    rt.outbox.enqueue(...); rt.outbox.dispatch_pending(now, state_fn)
    rt.scheduler.schedule_wake(...); rt.scheduler.due_wakes(now)

Re-arming the scheduler needs no extra work: wakes are rebuilt from the log, and every
WakeScheduled without a WokeUp is returned by `due_wakes` once due.
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from truedate.contracts import Event, EventType, LLMUsage

from .approvals import Approvals
from .event_store import EventStore
from .outbox import Outbox
from .projector import Projector, ReadModel
from .scheduler import Scheduler

ItemResolver = Callable[[Any], Optional[str]]


def mail_fingerprint(mail) -> str:
    """Same content delivered twice -> same fingerprint (duplicate inbound fault)."""
    h = hashlib.sha256()
    for part in (mail.from_addr, mail.to_addr, mail.subject, mail.body, mail.in_reply_to or ""):
        h.update(part.encode())
        h.update(b"\x00")
    for a in getattr(mail, "attachments", []) or []:
        h.update(a.filename.encode())
        h.update(hashlib.sha256(a.data).digest())
    return h.hexdigest()[:32]


class Runtime:
    def __init__(self, store: EventStore, mailbox, agent_email: str):
        self.store, self.mailbox, self.agent_email = store, mailbox, agent_email
        self.projector = Projector()
        self.projector.apply_all(store.read_all())          # replay
        self._unsub = store.subscribe(self.projector.apply)  # then stay live
        self.rm: ReadModel = self.projector.rm
        self.approvals = Approvals(store, self.rm)
        self.outbox = Outbox(store, self.rm, self.approvals, mailbox, agent_email)
        self.scheduler = Scheduler(store, self.rm)
        self.last_recovery: dict = {}

    # ---- recorded decisions -------------------------------------------------
    def decide(self, decision_key: str, now: datetime, fn: Callable[[], Any], stream: str = "job:decisions",
               causation_id: Optional[str] = None) -> dict:
        """Run `fn` once per decision_key and record its result. On replay/restart the recorded
        payload is returned and `fn` (an LLM call) is NOT called again.
        `fn` returns a dict, or (dict, LLMUsage) to account cost/latency."""
        if decision_key in self.rm.decisions:
            return self.rm.decisions[decision_key]
        out = fn()
        usage: Optional[LLMUsage] = None
        if isinstance(out, tuple):
            out, usage = out
        payload = {**dict(out), "decision_key": decision_key}
        self.store.append(Event(stream=stream, type=EventType.DECISION_MADE, sim_time=now, payload=payload,
                                llm=usage, causation_id=causation_id))
        return self.rm.decisions[decision_key]

    # ---- inbound --------------------------------------------------------------
    def ingest_inbound(self, now: datetime, resolve_item: Optional[ItemResolver] = None) -> list[dict]:
        """Pull new mail for the agent address. Raw text goes to blobs; events get a body_ref.
        Exact duplicates are recorded (cursor must advance) but flagged `duplicate_of`."""
        addr = self.agent_email
        new = []
        for mail in self.mailbox.inbox(addr, self.rm.inbound_cursor.get(addr, 0)):
            if mail.from_addr == addr:
                continue
            fp = mail_fingerprint(mail)
            dup_of = self.rm.fingerprints.get(fp)
            item_id = resolve_item(mail) if resolve_item else mail.headers.get("X-TrueDate-Item")
            with self.store.transaction() as tx:
                atts = [{"filename": a.filename, "content_type": a.content_type, "ref": tx.put_blob(a.data),
                         "size": len(a.data)} for a in mail.attachments]
                payload = {"message_id": mail.id, "address": addr, "mail_seq": mail.seq, "from": mail.from_addr,
                           "to": mail.to_addr, "subject": mail.subject, "body_ref": tx.put_blob(mail.body),
                           "attachments": atts, "item_id": item_id, "fingerprint": fp, "duplicate_of": dup_of,
                           "in_reply_to": mail.in_reply_to, "mail_sim_time": mail.sim_time.isoformat()}
                tx.append(Event(stream=f"item:{item_id}" if item_id else "inbox", type=EventType.INBOUND_RECEIVED,
                                sim_time=now, payload=payload))
            if not dup_of:
                new.append(self.rm.messages[mail.id])
        return new

    def body(self, ref: str) -> str:
        raw = self.store.get_blob(ref)
        return raw.decode(errors="replace") if raw is not None else ""

    # ---- generic event helper ---------------------------------------------------
    def record(self, type_: EventType, stream: str, now: datetime, payload: dict,
               llm: Optional[LLMUsage] = None, causation_id: Optional[str] = None) -> Event:
        return self.store.append(Event(stream=stream, type=type_, sim_time=now, payload=payload, llm=llm,
                                       causation_id=causation_id))

    def close(self) -> None:
        self._unsub()
        self.store.close()


def recover(db_path: str | Path, mailbox, agent_email: str, now: Optional[datetime] = None,
            kill_hook=None) -> Runtime:
    """Boot sequence. Safe to call any number of times (each call is a fresh process)."""
    rt = Runtime(EventStore(db_path, kill_hook=kill_hook), mailbox, agent_email)
    if now is not None:
        try:
            rt.last_recovery = {"outbox": rt.outbox.reconcile_dispatching(now),
                                "due_wakes": len(rt.scheduler.due_wakes(now)),
                                "events_replayed": rt.rm.last_seq}
        except BaseException:  # killed mid-recovery: release the file, the next boot starts over
            rt.close()
            raise
    return rt
