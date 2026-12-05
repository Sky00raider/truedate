"""truedate_live: the TrueDate brain on the event-sourced runtime (runtime/brain_agent.py)."""
from __future__ import annotations

from pathlib import Path

from truedate.brain.extractor import RuleExtractor
from truedate.contracts import EventType
from truedate.contracts.scenario import Scenario
from truedate.runtime.brain_agent import BrainFold, BrainRuntimeAgent
from truedate.runtime.invariants import chaos_one
from truedate.sim.world import World

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = min((ROOT / "scenarios/generated/test").glob("*.yaml"))


class CountingExtractor(RuleExtractor):
    def __init__(self):
        super().__init__()
        self.calls: list[str] = []

    def extract(self, *, message_id, **kw):
        self.calls.append(message_id)
        return super().extract(message_id=message_id, **kw)


def _run(kill_rate: float, seed: int = 1):
    ex = CountingExtractor()
    agent = BrainRuntimeAgent(extractor=ex, kill_rate=kill_rate, seed=seed)
    world = World(Scenario.load(SCENARIO))
    run = world.run(agent).to_dict()
    now = world.clock.now()
    rt = agent._ensure_runtime_quiet(now)
    return agent, rt, ex, run, now


def test_extraction_is_recorded_once_and_never_rerun_after_crashes():
    agent, rt, ex, run, _ = _run(kill_rate=0.05)
    assert run["error"] is None and agent.injected_kills > 0
    recorded = [e.payload for e in rt.store.read_all() if e.type == EventType.EVIDENCE_EXTRACTED]
    extracted = [p["message_id"] for p in recorded if not p.get("repeat_of")]
    assert len(ex.calls) == len(set(ex.calls)) == len(extracted)  # an LLM extraction would be paid for once
    agent.crash()


def test_brain_state_rebuilt_from_log_equals_live_state():
    agent, rt, _, _, now = _run(kill_rate=0.05, seed=3)
    live = agent.brain(rt, now)
    fresh = BrainFold(agent.items, agent._since(rt, now))
    fresh.catch_up(rt.store)
    assert fresh.state() == live.state()
    assert any(v > 0 for v in fresh.versions.values())  # the ledger actually moved
    agent.crash()


def test_forecasts_come_from_the_brain_and_match_what_was_decided():
    agent, rt, _, _, now = _run(kill_rate=0.0)
    fcs = agent.forecasts(now)
    assert set(fcs) == set(agent.items)
    assert all(f.model_version.startswith(("slip-", "delivered-proven")) and f.truedate.p10 <= f.truedate.p50 <= f.truedate.p90
               for f in fcs.values())
    assert all(rt.rm.ledger[i]["source"] == "brain" for i in agent.items)
    agent.crash()


def test_chaos_real_brain_no_duplicates_no_violations():
    r = chaos_one(str(SCENARIO), kill_rate=0.03, crash_points=6, smtp_error_rate=0.2, dup_rate=0.1, seed=7,
                  agent_name="truedate_live")
    assert r["error"] is None and r["kills"] > 0
    assert r["metric_duplicates"] == 0 and not r["violations"] and r["brain_replay_ok"]
