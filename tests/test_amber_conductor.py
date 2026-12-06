"""Mini-Amber (examples/amber_conductor.py) against the real MCP server, in-process: no API server, no
Docker, no network. The --llm path runs with a fake Anthropic client."""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastmcp import Client

from truedate.api.mcp_server import build_mcp
from truedate.api.service import LiveService
from truedate.sim.mailbox import InMemoryMailbox

ROOT = Path(__file__).resolve().parents[1]
LATE = ("Production slot confirmed for week of Mar 1, 2027. Fabrication complete now Apr 25, 2027. "
        "Delivery May 20, 2027.")

_spec = importlib.util.spec_from_file_location("amber_conductor", ROOT / "examples/amber_conductor.py")
amber = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(amber)


@pytest.fixture
def svc(tmp_path):
    return LiveService(db_path=str(tmp_path / "api.db"), mailbox=InMemoryMailbox(),
                       scenario_path=str(ROOT / "scenarios/demo.yaml"), clock_file=str(tmp_path / "no_clock.json"),
                       auto_approve=False)


def vendor_says(svc, item_id: str, text: str):
    it = next(i for i in svc.view["items"] if i["id"] == item_id)
    svc.mailbox.inner.send(sim_time=svc.clock.now(), from_addr=it["vendor"]["contact_email"],
                           to_addr=svc.agent_email, subject=f"Re: {item_id}", body=text)


def late_switchgear(svc):
    """Stands in for POST /sim/advance: the optimist vendor admits late milestones, then 2 days pass."""
    def advance(days: int):
        vendor_says(svc, "SWGR-1A", LATE)
        svc.advance(days)
        return None
    return advance


def test_scripted_flow_delegates_and_never_approves(svc, capsys):
    async def go():
        async with Client(build_mcp(svc)) as c:
            return await amber.run_scripted(c, advance_days=2, advance=late_switchgear(svc), poll_interval=0)
    out = asyncio.run(go())
    assert svc.job_id == out["job_id"]
    assert out["at_risk"][0]["id"] == "SWGR-1A" and len(out["items"]) == 6
    assert out["explained"]["item_id"] == "SWGR-1A" and out["explained"]["drivers"]
    assert any(ap["item_id"] == "SWGR-1A" for ap in out["pending"])
    assert svc.approvals("approved") == []  # surfaced to the human, never decided by Mini-Amber
    text = capsys.readouterr().out
    for s in ("start_expediting_job", "confirm_plan", "explain_forecast", "list_pending_approvals",
              "Top drivers", "P(miss ROS)", "I have not approved anything"):
        assert s in text


def test_scripted_flow_attaches_to_running_job(svc, capsys):
    job = svc.create_job(amber.JOB_TEXT)
    svc.confirm_job(job["job_id"])

    async def go():
        async with Client(build_mcp(svc)) as c:
            return await amber.run_scripted(c)
    out = asyncio.run(go())
    assert out["job_id"] == job["job_id"] and len(svc.jobs()) == 1
    assert "attaching" in capsys.readouterr().out


class _FakeLLM:
    """Scripted Claude: start + confirm the job, try to approve (must be refused), read risks, answer."""

    def __init__(self):
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    @staticmethod
    def _tool(i, name, args):
        return SimpleNamespace(type="tool_use", id=f"tu_{i}", name=name, input=args)

    @staticmethod
    def _results(kw):
        return {r["tool_use_id"]: r for r in kw["messages"][-1]["content"]}

    def _create(self, **kw):
        self.requests.append(kw)
        n = len(self.requests)
        if n == 1:
            blocks = [SimpleNamespace(type="text", text="I'll hand this to TrueDate."),
                      self._tool(1, "start_expediting_job", {"text": amber.JOB_TEXT})]
        elif n == 2:
            job_id = json.loads(self._results(kw)["tu_1"]["content"])["job_id"]
            blocks = [self._tool(2, "confirm_plan", {"job_id": job_id})]
        elif n == 3:
            blocks = [self._tool(3, "decide_approval", {"approval_id": "AP-x", "decision": "approved"}),
                      self._tool(4, "list_at_risk_items", {"threshold": 0.0})]
        else:
            res = self._results(kw)
            assert res["tu_3"]["is_error"]
            items = json.loads(res["tu_4"]["content"])
            return SimpleNamespace(stop_reason="end_turn", content=[
                SimpleNamespace(type="text", text=f"Tracking {len(items)} items. Nothing approved.")])
        return SimpleNamespace(stop_reason="tool_use", content=blocks)


def test_llm_mode_uses_mcp_tools_without_decide_approval(svc, capsys):
    llm = _FakeLLM()

    async def go():
        async with Client(build_mcp(svc)) as c:
            return await amber.run_llm(c, llm, model="fake-model")
    out = asyncio.run(go())
    tool_names = {t["name"] for t in llm.requests[0]["tools"]}
    assert "decide_approval" not in tool_names
    assert {"start_expediting_job", "confirm_plan", "explain_forecast", "list_pending_approvals"} <= tool_names
    assert all(t["input_schema"]["type"] == "object" for t in llm.requests[0]["tools"])
    assert llm.requests[0]["model"] == "fake-model"
    assert out["tool_calls"] == ["start_expediting_job", "confirm_plan", "decide_approval", "list_at_risk_items"]
    assert out["final"] == "Tracking 6 items. Nothing approved." and svc.job_id
    text = capsys.readouterr().out
    assert "REFUSED" in text and "Mini-Amber's brief" in text


def test_llm_mode_stops_at_max_turns(svc):
    class Loop:
        messages = SimpleNamespace(create=lambda **kw: SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t", name="get_status", input={})]))

    async def go():
        async with Client(build_mcp(svc)) as c:
            return await amber.run_llm(c, Loop(), model="fake", max_turns=3)
    out = asyncio.run(go())
    assert out["tool_calls"] == ["get_status"] * 3 and "stopped after 3 turns" in out["final"]
