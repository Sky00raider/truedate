"""Chaos invariant checker run after every chaos scenario.

Owner: Subhash | PRD: 11.5

    python -m truedate.runtime.invariants --n 40 --kill-rate 0.05      # = make chaos

Each check returns a list of violation strings (empty = holds):
1. no_duplicate_effects     no two CONFIRMED actions share a key AND the mailbox holds
                            exactly one agent message per key (none for unconfirmed keys)
2. irreversible_approved    every executed irreversible action had an APPROVED approval,
                            decided before it was dispatched
3. no_lost_wakes            every WakeScheduled due before `now` has a WokeUp
4. replay_equals_state      live read model == clean replay of the event log
5. no_orphan_approvals      every action AWAITING_APPROVAL has a PENDING approval
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from truedate.contracts import ActionStatus, ApprovalStatus, EventType, IRREVERSIBLE_ACTIONS

from .event_store import EventStore
from .projector import ReadModel, rebuild


def check_no_duplicate_effects(rm: ReadModel, mailbox, agent_email: str) -> list[str]:
    out = []
    confirmed = [a for a in rm.actions.values() if a.status == ActionStatus.CONFIRMED]
    for key, n in Counter(a.idempotency_key for a in confirmed).items():
        if n > 1:
            out.append(f"{n} confirmed actions share key {key}")
    sent = Counter(m.key for m in mailbox.all() if m.from_addr == agent_email and m.key)
    for key, n in sent.items():
        if n > 1:
            out.append(f"mailbox has {n} messages with key {key}")
    by_key = {a.idempotency_key: a for a in rm.actions.values()}
    for a in confirmed:
        if a.payload.get("to") and sent.get(a.idempotency_key, 0) != 1:
            out.append(f"confirmed email action {a.id} has {sent.get(a.idempotency_key, 0)} messages")
    for key in sent:
        a = by_key.get(key)
        if a is None:
            out.append(f"message with unknown key {key}")
        elif a.status not in (ActionStatus.CONFIRMED, ActionStatus.DISPATCHING):
            out.append(f"message sent for action {a.id} in status {a.status.value}")
    return out


def check_irreversible_have_valid_approval(store: EventStore, rm: ReadModel) -> list[str]:
    out = []
    decided_at: dict[str, int] = {}
    dispatched_at: dict[str, int] = {}
    for e in store.read_all():
        if e.type == EventType.APPROVAL_DECIDED and e.payload.get("decision") == "approved":
            decided_at[e.payload["approval_id"]] = e.seq
        elif e.type == EventType.ACTION_DISPATCHED:
            dispatched_at.setdefault(e.payload["action_id"], e.seq)
    for a in rm.actions.values():
        if a.kind not in IRREVERSIBLE_ACTIONS:
            continue
        if a.id in dispatched_at or a.status == ActionStatus.CONFIRMED:
            ap = rm.approvals.get(a.approval_id) if a.approval_id else None
            if ap is None or ap.status != ApprovalStatus.APPROVED or not ap.decided_by:
                out.append(f"irreversible {a.id} executed without a valid approval "
                           f"({ap.status.value if ap else 'none'})")
            elif decided_at.get(ap.id, 10**12) > dispatched_at.get(a.id, 0):
                out.append(f"irreversible {a.id} dispatched before approval {ap.id} was decided")
    return out


def check_no_lost_wakes(rm: ReadModel, now: datetime) -> list[str]:
    return [f"wake {w['wake_id']} for {w['target']} due {w['at']} never handled"
            for w in rm.open_wakes() if datetime.fromisoformat(w["at"]) < now]


def check_replay_equals_state(store: EventStore, live: ReadModel) -> list[str]:
    a, b = live.snapshot(), rebuild(store).snapshot()
    if a == b:
        return []
    keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    return [f"live read model differs from replay in: {', '.join(keys)}"]


def check_no_orphan_approvals(rm: ReadModel) -> list[str]:
    pending_for = {ap.action_id for ap in rm.approvals.values() if ap.status == ApprovalStatus.PENDING}
    return [f"action {a.id} awaits approval but has no pending approval"
            for a in rm.actions.values() if a.status == ActionStatus.AWAITING_APPROVAL and a.id not in pending_for]


def check_all(store: EventStore, rm: ReadModel, mailbox, agent_email: str, now: datetime) -> dict[str, list[str]]:
    return {
        "no_duplicate_effects": check_no_duplicate_effects(rm, mailbox, agent_email),
        "irreversible_approved": check_irreversible_have_valid_approval(store, rm),
        "no_lost_wakes": check_no_lost_wakes(rm, now),
        "replay_equals_state": check_replay_equals_state(store, rm),
        "no_orphan_approvals": check_no_orphan_approvals(rm),
    }


# ---- chaos run (make chaos) -----------------------------------------------------------
def chaos_one(path: str, kill_rate: float, crash_points: int, smtp_error_rate: float, dup_rate: float,
              seed: int, agent_name: str = "truedate_runtime") -> dict:
    from truedate.contracts.scenario import Scenario
    from truedate.eval.metrics import duplicate_effects
    from truedate.sim.world import AGENT_EMAIL, World

    from .brain_agent import BrainRuntimeAgent
    from .probe_agent import RuntimeProbeAgent

    sc = Scenario.load(path).model_copy(deep=True)
    sc.faults.crash_points = max(sc.faults.crash_points, crash_points)
    sc.faults.smtp_error_rate = max(sc.faults.smtp_error_rate, smtp_error_rate)
    sc.faults.duplicate_inbound_rate = max(sc.faults.duplicate_inbound_rate, dup_rate)
    world = World(sc)
    cls = {"truedate_runtime": RuntimeProbeAgent, "truedate_live": BrainRuntimeAgent}[agent_name]
    agent = cls(kill_rate=kill_rate, seed=seed)
    run = world.run(agent).to_dict()
    last_step = world.clock.now()  # the clock has advanced past the last step
    agent._ensure_runtime_quiet(last_step)
    rt = agent.rt
    from datetime import timedelta
    violations = check_all(rt.store, rt.rm, world.mailbox, AGENT_EMAIL, last_step - timedelta(days=1))
    kills = sum(1 for e in run["world_log"] if e["kind"] == "agent_killed")
    reconciled = sum(1 for m in rt.rm.outbox_meta.values() if m.get("reconciled"))
    brain_replay_ok = None
    if isinstance(agent, BrainRuntimeAgent):  # brain state rebuilt from scratch == the live fold
        from .brain_agent import BrainFold
        live = agent.brain(rt, last_step)
        fresh = BrainFold(agent.items, agent._since(rt, last_step))
        fresh.catch_up(rt.store)
        brain_replay_ok = fresh.state() == live.state()
        if not brain_replay_ok:
            violations["brain_replay_equals_state"] = ["rebuilt brain state differs from live"]
    res = {"scenario": sc.scenario_id, "agent": agent_name, "brain_replay_ok": brain_replay_ok, "error": run["error"], "kills": kills,
           "chaos_kills": agent.injected_kills, "events": rt.store.count(),
           "emails_sent": sum(1 for m in world.mailbox.all() if m.from_addr == AGENT_EMAIL),
           "reconciled_after_crash": reconciled, "smtp_failures": rt.rm.tool_failures,
           "metric_duplicates": duplicate_effects(run, AGENT_EMAIL),
           "violations": {k: v for k, v in violations.items() if v}}
    agent.crash()
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="Chaos: random kills + invariant checks (PRD 11.5)")
    ap.add_argument("--scenarios", default="scenarios/generated/test")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--kill-rate", type=float, default=0.03, help="P(kill) after each event commit")
    ap.add_argument("--crash-points", type=int, default=6, help="world kill-after-send days per scenario")
    ap.add_argument("--smtp-error-rate", type=float, default=0.2)
    ap.add_argument("--dup-rate", type=float, default=0.1)
    ap.add_argument("--agent", default="truedate_runtime", choices=["truedate_runtime", "truedate_live"])
    ap.add_argument("--out", default="bench/results/chaos.json")
    a = ap.parse_args()
    paths = sorted(Path(a.scenarios).glob("*.yaml"))[: a.n]
    if not paths:
        sys.exit(f"no scenarios in {a.scenarios}")
    results = []
    for i, p in enumerate(paths):
        r = chaos_one(str(p), a.kill_rate, a.crash_points, a.smtp_error_rate, a.dup_rate, seed=i, agent_name=a.agent)
        results.append(r)
        flag = "FAIL" if (r["violations"] or r["error"]) else "ok"
        print(f"{flag:4} {r['scenario']:28} kills={r['kills']:3} emails={r['emails_sent']:3} "
              f"reconciled={r['reconciled_after_crash']:2} dups={r['metric_duplicates']} "
              f"{r['error'] or ''} {r['violations'] or ''}")
    total = {
        "agent": a.agent, "scenarios": len(results), "kills": sum(r["kills"] for r in results),
        "emails_sent": sum(r["emails_sent"] for r in results),
        "reconciled_after_crash": sum(r["reconciled_after_crash"] for r in results),
        "duplicate_effects": sum(r["metric_duplicates"] for r in results),
        "runs_with_violations": sum(1 for r in results if r["violations"]),
        "runs_with_errors": sum(1 for r in results if r["error"]),
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({"summary": total, "runs": results}, indent=1))
    print("\n" + json.dumps(total, indent=1))
    if total["runs_with_violations"] or total["runs_with_errors"] or total["duplicate_effects"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
