import pytest

from truedate.contracts import Scenario
from truedate.eval.agent_protocol import AgentKilled, _REGISTRY, _load_builtin, get_agent
from truedate.eval.baselines.trusting import TrustingAgent
from truedate.eval.conformance import report, run_checks

DEMO = Scenario.load("scenarios/demo.yaml")
_load_builtin()


@pytest.mark.parametrize("name", ["baseline_a", "baseline_b"])
def test_baselines_pass_required_checks(name):
    _, ok = report(run_checks(get_agent(name), DEMO), strict=False)
    assert ok


@pytest.mark.skipif("truedate" not in _REGISTRY, reason="TrueDate adapter not registered yet")
def test_truedate_is_strictly_conformant():
    text, ok = report(run_checks(get_agent("truedate"), DEMO), strict=True)
    assert ok, text


class _SwallowsKills(TrustingAgent):
    name = "bad"

    def step(self, now):
        try:
            super().step(now)
        except AgentKilled:
            pass  # wrong: hides the crash from the world


def test_conformance_catches_swallowed_kills():
    checks = {c.name: c for c in run_checks(_SwallowsKills(), DEMO, crash_points=40)}
    assert not checks["does_not_swallow_kills"].passed


def test_baseline_b_fails_strict_duplicate_check():
    checks = {c.name: c for c in run_checks(get_agent("baseline_b"), DEMO, crash_points=40)}
    assert not checks["zero_duplicates_under_kills"].passed
    assert not checks["outbound_has_idempotency_key"].passed
