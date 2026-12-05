"""API + MCP tests on the demo scenario with an in-memory mailbox (no Docker, no LLM)."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from truedate.api.app import create_app
from truedate.api.mcp_server import build_mcp
from truedate.api.service import LiveService
from truedate.sim.mailbox import InMemoryMailbox

ROOT = Path(__file__).resolve().parents[1]
# A vendor reply that admits late milestones (production slot + fabrication) and a delivery after ROS (Apr 6):
# enough evidence for the brain to cross P(miss ROS) >= 0.6 and propose an escalation.
LATE = ("Production slot confirmed for week of Mar 1, 2027. Fabrication complete now Apr 25, 2027. "
        "Delivery May 20, 2027.")
JOB_TEXT = ("Keep the switchgear, UPS, generators and transformer for Data Hall 2 on track for "
            "energization on Jun 1. Chase vendors and flag risks.")


@pytest.fixture
def svc(tmp_path):
    return LiveService(db_path=str(tmp_path / "api.db"), mailbox=InMemoryMailbox(),
                       scenario_path=str(ROOT / "scenarios/demo.yaml"), clock_file=str(tmp_path / "no_clock.json"),
                       auto_approve=False)


@pytest.fixture
def client(svc):
    with TestClient(create_app(svc, autostep=False)) as c:
        yield c


def vendor_says(svc, item_id: str, text: str):
    it = next(i for i in svc.view["items"] if i["id"] == item_id)
    svc.mailbox.inner.send(sim_time=svc.clock.now(), from_addr=it["vendor"]["contact_email"],
                           to_addr=svc.agent_email, subject=f"Re: {item_id}", body=text)


def start_job(client) -> str:
    plan = client.post("/jobs", json={"text": JOB_TEXT}).json()
    assert plan["status"] == "plan_proposed" and len(plan["plan"]["items"]) == 6
    job = client.post(f"/jobs/{plan['job_id']}/confirm").json()
    assert job["status"] == "running"
    return plan["job_id"]


def test_job_intake_filters_by_equipment_words(client):
    r = client.post("/jobs", json={"text": "Chase the UPS vendors, urgent"}).json()
    assert {i["type"] for i in r["plan"]["items"]} == {"ups"}
    assert client.post("/jobs", json={"text": "  "}).status_code == 400


def test_full_flow_items_forecast_actions(client, svc):
    job_id = start_job(client)
    items = client.get("/items").json()
    assert len(items) == 6 and all({"truedate", "p_miss_ros", "ros_date"} <= set(i) for i in items)
    sent = [a for a in client.get("/actions").json() if a["status"] == "confirmed"]
    assert len(sent) == 6 and all(a["idempotency_key"] for a in sent)  # one evidence request per item
    fc = client.get("/items/SWGR-1A/forecast").json()
    assert fc["item_id"] == "SWGR-1A" and fc["truedate"]["p10"] <= fc["truedate"]["p50"] <= fc["truedate"]["p90"]
    detail = client.get("/items/SWGR-1A").json()
    assert detail["ledger"]["milestones"][0]["type"] == "submittal_approved"
    assert detail["thread"][0]["direction"] == "out"
    assert client.get(f"/jobs/{job_id}").json()["n_items"] == 6
    assert client.get("/items/NOPE").status_code == 404
    assert client.get("/invariants").json()["ok"]


def test_vendor_mail_shows_untrusted_and_dedupes(client, svc):
    start_job(client)
    vendor_says(svc, "SWGR-1A", "We are tracking to delivery on Apr 2, 2027.")
    client.post("/sim/tick")
    assert client.post("/sim/chaos", json={"kind": "dup_inbound"}).json()["duplicated"]
    client.post("/sim/tick")
    thread = client.get("/items/SWGR-1A").json()["thread"]
    ins = [m for m in thread if m["direction"] == "in"]
    assert len(ins) == 2 and all(m["untrusted"] for m in ins) and ins[1]["duplicate_of"] == ins[0]["id"]


def test_approval_flow_with_invalidation(client, svc):
    start_job(client)
    vendor_says(svc, "SWGR-1A", LATE)
    client.post("/sim/advance", json={"days": 2})
    fc = client.get("/items/SWGR-1A/forecast").json()
    assert fc["p_miss_ros"] >= 0.6 and fc["model_version"].startswith("slip-")  # the real brain, not the probe
    pending = client.get("/approvals", params={"status": "pending"}).json()
    ap = next(a for a in pending if a["item_id"] == "SWGR-1A")
    assert ap["action"]["irreversible"] and ap["snapshot"]["p50"] == fc["truedate"]["p50"]
    assert ap["snapshot"]["ledger_version"] == 1
    vendor_says(svc, "SWGR-1A", "Sorry, delivery is now Jun 12, 2027.")  # facts change before approval
    client.post("/sim/tick")
    after = client.post(f"/approvals/{ap['id']}", json={"decision": "approved", "decided_by": "priya"}).json()
    assert after["status"] == "invalidated"
    fresh = next(a for a in client.get("/approvals", params={"status": "pending"}).json()
                 if a["item_id"] == "SWGR-1A")
    assert fresh["replaces"] == ap["id"] and fresh["diff"]["ledger_version"] == [1, 2]
    done = client.post(f"/approvals/{fresh['id']}", json={"decision": "approved", "decided_by": "priya"}).json()
    assert done["status"] == "approved" and done["action"]["status"] == "confirmed"
    assert client.post(f"/approvals/{fresh['id']}", json={"decision": "approved"}).status_code == 409
    assert client.get("/invariants").json()["ok"]


def test_kill_mid_send_reconciles_without_resending(client, svc):
    start_job(client)
    client.post("/sim/advance", json={"days": 4})
    before = len(svc.mailbox.inner.all())
    assert client.post("/sim/chaos", json={"kind": "kill_mid_send"}).json()["armed"]
    client.post("/sim/advance", json={"days": 4})
    st = client.get("/status").json()
    assert st["kills"] == 1 and st["chaos_log"][0]["recovery"]["outbox"]["reconciled"] == 1
    keys = [m.key for m in svc.mailbox.inner.all() if m.from_addr == svc.agent_email]
    assert len(keys) == len(set(keys)) and len(svc.mailbox.inner.all()) > before
    client.post("/sim/chaos", json={"kind": "kill"})
    assert client.get("/status").json()["kills"] == 2
    assert client.get("/invariants").json()["ok"]


def test_restart_resumes_running_job(tmp_path):
    kw = dict(db_path=str(tmp_path / "r.db"), scenario_path=str(ROOT / "scenarios/demo.yaml"),
              clock_file=str(tmp_path / "c.json"), auto_approve=False)
    mb = InMemoryMailbox()
    s1 = LiveService(mailbox=mb, **kw)
    job = s1.create_job(JOB_TEXT)
    s1.confirm_job(job["job_id"])
    n = len(s1.actions())
    s1.advance(9)
    n = len(s1.actions())
    s2 = LiveService(mailbox=mb, **kw)  # new process on the same DB
    assert s2.job_id == job["job_id"] and len(s2.actions()) == n
    assert s2.clock.now() == s1.clock.now()  # clock resumes from the log, not the scenario start
    s2.tick()
    assert len(s2.actions()) == n  # same sim-day: nothing re-sent


def test_sse_and_bench_endpoints(client):
    start_job(client)
    assert client.get("/events", params={"limit": 5}).json()[0]["type"] == "JobCreated"
    assert "test" in client.get("/bench/latest").json()
    assert client.post("/sim/chaos", json={"kind": "nope"}).status_code == 400


def test_mcp_tools_end_to_end(svc):
    from fastmcp import Client

    async def go():
        async with Client(build_mcp(svc)) as c:
            names = {t.name for t in await c.list_tools()}
            assert {"start_expediting_job", "confirm_plan", "get_item_forecast", "explain_forecast",
                    "list_at_risk_items", "list_pending_approvals", "decide_approval", "run_scenario"} <= names
            plan = (await c.call_tool("start_expediting_job", {"text": JOB_TEXT})).data
            await c.call_tool("confirm_plan", {"job_id": plan["job_id"]})
            vendor_says(svc, "SWGR-1A", LATE)
            svc.clock.advance(1)
            svc.tick()
            risky = (await c.call_tool("list_at_risk_items", {"threshold": 0.6})).data
            assert risky[0]["id"] == "SWGR-1A"
            why = (await c.call_tool("explain_forecast", {"item_id": "SWGR-1A"})).data
            assert why["agent_asks"]
            pend = (await c.call_tool("list_pending_approvals", {})).data
            assert pend and pend[0]["item_id"] == "SWGR-1A"
            sc = (ROOT / "scenarios/templates/minimal.yaml").read_text()
            res = (await c.call_tool("run_scenario", {"scenario_yaml": sc})).data
            assert res["completed"] and res["duplicates"] == 0
    asyncio.run(go())
