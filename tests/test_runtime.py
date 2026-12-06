"""Runtime tests (PRD 11): event store, outbox exactly-once, approvals, scheduler, recovery, invariants."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from truedate.contracts import ActionKind, ActionStatus, ApprovalStatus, Event, EventType
from truedate.eval.agent_protocol import AgentKilled
from truedate.runtime.event_store import EventStore
from truedate.runtime.invariants import check_all, check_no_duplicate_effects
from truedate.runtime.recovery import recover
from truedate.sim.mailbox import InMemoryMailbox

AGENT = "expediting@truedate.local"
VENDOR = "orders@northwind.example"
T0 = datetime(2027, 2, 10, 9)


class KillAfterSend:
    """Mailbox wrapper: the send succeeds, then the process dies before recording it."""

    def __init__(self, inner):
        self.inner, self.armed = inner, False

    def send(self, **kw):
        m = self.inner.send(**kw)
        if self.armed:
            self.armed = False
            raise AgentKilled("killed after send")
        return m

    def __getattr__(self, name):
        return getattr(self.inner, name)


def ask(rt, now=T0, milestone="fat_scheduled", item="SWGR-1A"):
    return rt.outbox.enqueue(job_id="J1", item_id=item, kind=ActionKind.SEND_EVIDENCE_REQUEST, sim_time=now,
                             milestone=milestone, payload={"to": VENDOR, "subject": "FAT slot?", "body": "Send ref"})


def escalate(rt, p50="2027-04-24", now=T0):
    snap = {"p50": p50, "p_miss_ros": 0.78, "ledger_version": 3}
    return rt.outbox.enqueue(job_id="J1", item_id="SWGR-1A", kind=ActionKind.AUTHORIZE_EXPEDITE_FEE, sim_time=now,
                             payload={"amount": 25000}, state_hash=f"h-{p50}", snapshot=snap, reason="risk")


def state(p50):
    return lambda a: (f"h-{p50}", {"p50": p50, "p_miss_ros": 0.78, "ledger_version": 3})


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "td.db")


# ---- event store ------------------------------------------------------------------
def test_event_store_append_only_and_ordered(db):
    s = EventStore(db)
    a = s.append(Event(stream="item:A", type=EventType.WOKE_UP, sim_time=T0, payload={"wake_id": "w"}))
    b = s.append(Event(stream="item:B", type=EventType.WOKE_UP, sim_time=T0, payload={"wake_id": "x"}))
    assert b.seq > a.seq
    assert [e.event_id for e in s.read_stream("item:A")] == [a.event_id]
    assert s.append(a).seq == a.seq and s.count() == 2  # same event_id: idempotent
    with pytest.raises(sqlite3.DatabaseError):
        s._conn.execute("UPDATE events SET type='x'")
    with pytest.raises(sqlite3.DatabaseError):
        s._conn.execute("DELETE FROM events")


def test_transaction_rolls_back_on_kill(db):
    s = EventStore(db)
    with pytest.raises(AgentKilled):
        with s.transaction() as tx:
            tx.append(Event(stream="x", type=EventType.WOKE_UP, sim_time=T0))
            raise AgentKilled("mid-transaction")
    assert s.count() == 0
    s.close()
    assert EventStore(db).count() == 0


def test_blobs_are_content_addressed(db):
    s = EventStore(db)
    r1, r2 = s.put_blob("hello"), s.put_blob(b"hello")
    assert r1 == r2 and s.get_blob(r1) == b"hello"


# ---- outbox: exactly-once -----------------------------------------------------------
def test_same_intent_is_recorded_once(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    a1, created1 = ask(rt, T0)
    a2, created2 = ask(rt, T0 + timedelta(hours=6))  # same sim-day -> same key
    a3, created3 = ask(rt, T0 + timedelta(days=1))   # next day -> new intent
    assert created1 and not created2 and created3
    assert a1.id == a2.id != a3.id
    assert len(rt.rm.actions) == 2


def test_crash_after_send_is_reconciled_not_resent(db):
    inner = InMemoryMailbox()
    mb = KillAfterSend(inner)
    rt = recover(db, mb, AGENT)
    action, _ = ask(rt)
    mb.armed = True
    with pytest.raises(AgentKilled):
        rt.outbox.dispatch_pending(T0)
    assert rt.rm.actions[action.id].status == ActionStatus.DISPATCHING  # sent, not recorded
    rt.close()
    rt2 = recover(db, mb, AGENT, now=T0)  # fresh process
    assert rt2.last_recovery["outbox"] == {"reconciled": 1, "resent": 0, "unknown": 0}
    a = rt2.rm.actions[action.id]
    assert a.status == ActionStatus.CONFIRMED and rt2.rm.outbox_meta[a.id]["reconciled"]
    rt2.outbox.dispatch_pending(T0)
    assert len(inner.find_by_key(a.idempotency_key)) == 1


def test_crash_before_send_is_resent_once(db):
    mb = InMemoryMailbox()
    rt = recover(db, mb, AGENT)
    action, _ = ask(rt)

    def die(events):
        if any(e.type == EventType.ACTION_DISPATCHED for e in events):
            raise AgentKilled("killed after ActionDispatched commit, before send")
    rt.store.kill_hook = die
    with pytest.raises(AgentKilled):
        rt.outbox.dispatch_pending(T0)
    assert mb.all() == []
    rt.close()
    rt2 = recover(db, mb, AGENT, now=T0)
    assert rt2.last_recovery["outbox"]["resent"] == 1
    assert len(mb.find_by_key(action.idempotency_key)) == 1
    assert rt2.rm.actions[action.id].status == ActionStatus.CONFIRMED


def test_mail_headers_for_reconciliation_and_vendor_bots(db):
    mb = InMemoryMailbox()
    rt = recover(db, mb, AGENT)
    action, _ = ask(rt)
    rt.outbox.dispatch_pending(T0)
    m = mb.all()[0]
    assert m.headers == {"X-TrueDate-Key": action.idempotency_key, "X-TrueDate-Item": "SWGR-1A",
                         "X-TrueDate-Ask": "fat_scheduled"}


def test_smtp_errors_retry_with_backoff_then_fail_final(db):
    mb = InMemoryMailbox()
    rt = recover(db, mb, AGENT)
    rt.outbox.max_attempts = 3
    action, _ = ask(rt)
    mb.fail_next_sends = 2
    rt.outbox.dispatch_pending(T0)
    assert rt.rm.actions[action.id].status == ActionStatus.FAILED_RETRYABLE
    assert rt.outbox.dispatch_pending(T0) == []  # backoff not elapsed
    rt.outbox.dispatch_pending(T0 + timedelta(hours=3))
    rt.outbox.dispatch_pending(T0 + timedelta(hours=6))
    assert rt.rm.actions[action.id].status == ActionStatus.CONFIRMED
    assert len(mb.all()) == 1 and rt.rm.tool_failures == 2
    b, _ = ask(rt, T0 + timedelta(days=1))
    mb.fail_next_sends = 10
    for h in range(0, 48, 4):
        rt.outbox.dispatch_pending(T0 + timedelta(days=1, hours=h))
    assert rt.rm.actions[b.id].status == ActionStatus.FAILED_FINAL


def test_internal_effects_need_no_mailbox(db):
    mb = InMemoryMailbox()
    rt = recover(db, mb, AGENT)
    a, _ = rt.outbox.enqueue(job_id="J1", item_id="SWGR-1A", kind=ActionKind.REQUEST_CALL, sim_time=T0)
    rt.outbox.dispatch_pending(T0)
    assert rt.rm.actions[a.id].status == ActionStatus.CONFIRMED and mb.all() == []


# ---- approvals ----------------------------------------------------------------------
def test_irreversible_waits_for_approval(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    with pytest.raises(ValueError):
        rt.outbox.enqueue(job_id="J1", item_id="SWGR-1A", kind=ActionKind.AUTHORIZE_EXPEDITE_FEE, sim_time=T0)
    a, _ = escalate(rt)
    assert a.status == ActionStatus.AWAITING_APPROVAL and len(rt.approvals.pending()) == 1
    assert rt.outbox.dispatch_pending(T0, state("2027-04-24")) == []
    rt.approvals.decide(a.approval_id, "approved", T0, decided_by="priya")
    done = rt.outbox.dispatch_pending(T0, state("2027-04-24"))
    assert [x.status for x in done] == [ActionStatus.CONFIRMED]


def test_approval_invalidated_when_facts_change(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    a, _ = escalate(rt, p50="2027-04-24")
    first = a.approval_id
    rt.approvals.decide(first, "approved", T0, decided_by="priya")
    assert rt.outbox.dispatch_pending(T0, state("2027-05-02")) == []  # P50 moved after approval
    assert rt.rm.approvals[first].status == ApprovalStatus.INVALIDATED
    fresh = rt.approvals.pending()
    assert len(fresh) == 1 and fresh[0].id != first
    meta = rt.rm.approval_meta[fresh[0].id]
    assert meta["diff"] == {"p50": ["2027-04-24", "2027-05-02"]} and meta["replaces"] == first
    assert rt.rm.actions[a.id].status == ActionStatus.AWAITING_APPROVAL
    rt.approvals.decide(fresh[0].id, "approved", T0, decided_by="priya")
    assert len(rt.outbox.dispatch_pending(T0, state("2027-05-02"))) == 1


def test_rejected_and_expired_approvals(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    a, _ = escalate(rt)
    rt.approvals.decide(a.approval_id, "rejected", T0, decided_by="priya", note="too expensive")
    assert rt.rm.actions[a.id].status == ActionStatus.CANCELLED
    b, _ = escalate(rt, now=T0 + timedelta(days=1))
    rt.approvals.expire_stale(T0 + timedelta(days=10))
    assert rt.rm.approvals[b.approval_id].status == ApprovalStatus.EXPIRED
    assert len(rt.approvals.pending()) == 1  # re-requested, never auto-approved
    assert rt.outbox.dispatch_pending(T0 + timedelta(days=10), state("2027-04-24")) == []



def test_expired_approval_rerequested_with_current_facts(db):
    """An approval that expires after the facts moved is re-requested bound to the NEW facts, so
    approving the fresh request executes instead of being invalidated again."""
    rt = recover(db, InMemoryMailbox(), AGENT)
    a, _ = escalate(rt)  # requested at P50 Apr 24
    later = T0 + timedelta(days=10)
    rt.approvals.expire_stale(later, state_fn=state("2027-05-02"))  # P50 slipped meanwhile
    fresh = rt.approvals.pending()
    assert len(fresh) == 1 and fresh[0].state_hash == "h-2027-05-02"
    meta = rt.rm.approval_meta[fresh[0].id]
    assert meta["snapshot"]["p50"] == "2027-05-02"
    assert meta["diff"] == {"p50": ["2027-04-24", "2027-05-02"]}
    rt.approvals.decide(fresh[0].id, "approved", later, decided_by="priya")
    assert len(rt.outbox.dispatch_pending(later, state("2027-05-02"))) == 1
    assert rt.rm.actions[a.id].status != ActionStatus.AWAITING_APPROVAL

# ---- scheduler, decisions, inbound ------------------------------------------------------
def test_wakes_survive_restart(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    w = rt.scheduler.schedule_wake("item:SWGR-1A", T0 + timedelta(days=2), T0)
    assert rt.scheduler.schedule_wake("item:SWGR-1A", T0 + timedelta(days=2), T0) == w
    assert rt.scheduler.due_wakes(T0) == []
    rt.close()
    rt2 = recover(db, InMemoryMailbox(), AGENT)
    assert [x["wake_id"] for x in rt2.scheduler.due_wakes(T0 + timedelta(days=7))] == [w]  # clock jump
    rt2.scheduler.mark_woke(w, T0 + timedelta(days=7))
    assert rt2.scheduler.due_wakes(T0 + timedelta(days=7)) == []


def test_recorded_decision_is_not_recomputed_after_restart(db):
    calls = []

    def llm():
        calls.append(1)
        return {"action": "send_evidence_request"}
    rt = recover(db, InMemoryMailbox(), AGENT)
    assert rt.decide("policy:SWGR-1A:2027-02-10", T0, llm)["action"] == "send_evidence_request"
    rt.close()
    rt2 = recover(db, InMemoryMailbox(), AGENT)
    assert rt2.decide("policy:SWGR-1A:2027-02-10", T0, llm)["action"] == "send_evidence_request"
    assert len(calls) == 1


def test_inbound_duplicates_flagged_and_raw_text_kept_out_of_events(db):
    mb = InMemoryMailbox()
    m = mb.send(sim_time=T0, from_addr=VENDOR, to_addr=AGENT, subject="Re: FAT", body="FAT is Mar 3, 2027")
    mb.deliver_duplicate(m)
    rt = recover(db, mb, AGENT)
    new = rt.ingest_inbound(T0, lambda mail: "SWGR-1A")
    assert len(new) == 1 and len(rt.rm.messages) == 2
    ev = [e for e in rt.store.read_all() if e.type == EventType.INBOUND_RECEIVED]
    assert all("FAT is Mar 3" not in str(e.payload) for e in ev)
    assert rt.body(new[0]["body_ref"]) == "FAT is Mar 3, 2027"
    assert rt.ingest_inbound(T0, lambda mail: "SWGR-1A") == []  # cursor persisted


# ---- invariants: the checker must catch real violations ----------------------------------
def test_invariant_checker_catches_a_double_send(db):
    mb = InMemoryMailbox()
    rt = recover(db, mb, AGENT)
    a, _ = ask(rt)
    rt.outbox.dispatch_pending(T0)
    assert check_no_duplicate_effects(rt.rm, mb, AGENT) == []
    mb.send(sim_time=T0, from_addr=AGENT, to_addr=VENDOR, subject="dup", body="dup",
            headers={"X-TrueDate-Key": a.idempotency_key})  # what a naive resend would do
    assert check_no_duplicate_effects(rt.rm, mb, AGENT)


def test_invariant_checker_catches_replay_drift(db):
    rt = recover(db, InMemoryMailbox(), AGENT)
    ask(rt)
    assert check_all(rt.store, rt.rm, rt.mailbox, AGENT, T0)["replay_equals_state"] == []
    rt.rm.jobs["ghost"] = {"job_id": "ghost"}  # state that no event explains
    assert check_all(rt.store, rt.rm, rt.mailbox, AGENT, T0)["replay_equals_state"]


# ---- property test: random operations, random kills, invariants always hold -------------
OPS = st.lists(st.tuples(st.sampled_from(["ask", "escalate", "dispatch", "approve", "move_p50", "smtp_fail",
                                          "next_day"]),
                         st.booleans()), min_size=5, max_size=40)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=OPS, kill_every=st.integers(min_value=2, max_value=9))
def test_property_invariants_hold_under_random_kills(tmp_path_factory, ops, kill_every):
    db = str(tmp_path_factory.mktemp("prop") / "td.db")
    inner = InMemoryMailbox()
    mb = KillAfterSend(inner)
    commits = {"n": 0}

    def hook(events):
        commits["n"] += 1
        if commits["n"] % kill_every == 0:
            raise AgentKilled("random commit kill")

    now, p50 = T0, "2027-04-24"
    rt = recover(db, mb, AGENT, now=now, kill_hook=hook)
    for op, kill_after_send in ops:
        try:
            if rt is None:
                rt = recover(db, mb, AGENT, now=now, kill_hook=hook)
            if op == "ask":
                ask(rt, now, milestone="fat_scheduled")
            elif op == "escalate" and not any(a.kind == ActionKind.AUTHORIZE_EXPEDITE_FEE
                                              for a in rt.rm.actions.values()):
                escalate(rt, p50, now)
            elif op == "dispatch":
                mb.armed = kill_after_send
                rt.outbox.dispatch_pending(now, state(p50))
            elif op == "approve":
                rt.approvals.expire_stale(now)
                for ap in rt.approvals.pending():
                    rt.approvals.decide(ap.id, "approved", now, decided_by="priya")
            elif op == "move_p50":
                p50 = "2027-05-02" if p50 == "2027-04-24" else "2027-04-24"
            elif op == "smtp_fail":
                inner.fail_next_sends = 1
            elif op == "next_day":
                now += timedelta(days=1)
        except AgentKilled:  # may hit mid-op or mid-recovery
            mb.armed = False
            if rt is not None:
                rt.close()
            rt = None
    if rt is None:
        rt = recover(db, mb, AGENT, now=now)
    rt.store.kill_hook = None
    mb.armed = False
    inner.fail_next_sends = 0
    for _ in range(6):  # let everything drain
        now += timedelta(days=1)
        rt.approvals.expire_stale(now)
        for ap in rt.approvals.pending():
            rt.approvals.decide(ap.id, "approved", now, decided_by="priya")
        rt.outbox.dispatch_pending(now, state(p50))
    violations = {k: v for k, v in check_all(rt.store, rt.rm, inner, AGENT, now).items() if v}
    assert violations == {}
    for a in rt.rm.actions.values():  # nothing stuck mid-flight after draining
        assert a.status not in (ActionStatus.DISPATCHING, ActionStatus.PENDING), a


# ---- end to end in ProcureSim --------------------------------------------------------------
def test_chaos_in_procuresim_has_no_violations():
    from pathlib import Path

    from truedate.runtime.invariants import chaos_one
    root = Path(__file__).resolve().parents[1]
    for i, p in enumerate(sorted((root / "scenarios/generated/test").glob("*.yaml"))[:2]):
        r = chaos_one(str(p), kill_rate=0.05, crash_points=8, smtp_error_rate=0.2, dup_rate=0.1, seed=i)
        assert r["error"] is None and r["violations"] == {} and r["metric_duplicates"] == 0
        assert r["kills"] > 10
