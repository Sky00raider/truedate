"""Approval lifecycle: forecast noise doesn't void a human's decision, material change does,
and approvals stop once they're no longer needed (delivered / risk gone)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from truedate.api.app import create_app
from truedate.api.service import LiveService
from truedate.runtime.approvals import material_change
from truedate.sim.mailbox import InMemoryMailbox

from test_api import JOB_TEXT, LATE, vendor_says

ROOT = Path(__file__).resolve().parents[1]
BASE = {"p50": "2027-05-10", "p_miss_ros": 0.85, "ledger_version": 3, "evidence_version": 1,
        "vendor_claim": "2027-05-20"}


def test_material_change_rules():
    assert material_change(BASE, {**BASE, "p50": "2027-05-14", "p_miss_ros": 0.88, "ledger_version": 7}) == []
    assert any("P50 moved 8" in w for w in material_change(BASE, {**BASE, "p50": "2027-05-18"}))
    assert any("risk changed" in w for w in material_change(BASE, {**BASE, "p_miss_ros": 0.65}))
    assert material_change(BASE, {**BASE, "p_miss_ros": 0.79}) == []  # edge wiggle is not material
    assert any("new evidence" in w for w in material_change(BASE, {**BASE, "evidence_version": 2}))
    assert any("vendor's date" in w for w in material_change(BASE, {**BASE, "vendor_claim": "2027-06-12"}))
    assert material_change({}, BASE)  # no snapshot: treat as changed


@pytest.fixture
def svc(tmp_path):
    return LiveService(db_path=str(tmp_path / "a.db"), mailbox=InMemoryMailbox(),
                       scenario_path=str(ROOT / "scenarios/demo.yaml"), clock_file=str(tmp_path / "c.json"),
                       auto_approve=False)


@pytest.fixture
def client(svc):
    with TestClient(create_app(svc, autostep=False)) as c:
        yield c


def _pending(client, item):
    return [a for a in client.get("/approvals", params={"status": "pending"}).json() if a["item_id"] == item]


def test_late_approval_still_executes_when_nothing_material_changed(client, svc):
    plan = client.post("/jobs", json={"text": JOB_TEXT}).json()
    client.post(f"/jobs/{plan['job_id']}/confirm")
    vendor_says(svc, "SWGR-1A", LATE)
    client.post("/sim/advance", json={"days": 2})
    ap = _pending(client, "SWGR-1A")[0]
    client.post("/sim/advance", json={"days": 1})  # a day of forecast noise, no new evidence
    out = client.post(f"/approvals/{ap['id']}", json={"decision": "approved", "decided_by": "priya"}).json()
    assert out["status"] == "approved" and out["action"]["status"] == "confirmed"
    assert client.get("/invariants").json()["ok"]


def test_approvals_stop_after_delivery_and_dont_pile_up(client, svc):
    plan = client.post("/jobs", json={"text": JOB_TEXT}).json()
    client.post(f"/jobs/{plan['job_id']}/confirm")
    vendor_says(svc, "SWGR-1A", LATE)
    client.post("/sim/advance", json={"days": 2})
    assert _pending(client, "SWGR-1A")
    for _ in range(10):  # nobody answers for 20 days: expiries must not spawn endless requests
        client.post("/sim/advance", json={"days": 2})
    alls = [a for a in client.get("/approvals").json() if a["item_id"] == "SWGR-1A"]
    assert len(alls) <= 2 * 8 and len(_pending(client, "SWGR-1A")) <= 2
    it = next(i for i in svc.view["items"] if i["id"] == "SWGR-1A")
    from truedate.sim.documents import make_document
    from truedate.sim.mailbox import Attachment
    from datetime import date
    while svc.clock.today() < date(2027, 5, 15):  # real delivery date in the demo scenario
        client.post("/sim/advance", json={"days": 5})
    alls = [a for a in client.get("/approvals").json() if a["item_id"] == "SWGR-1A"]
    # ~110 sim days of nobody answering: at most one live request per action, re-issued weekly
    assert len(alls) <= 2 * (110 // 7 + 2), len(alls)
    assert len(_pending(client, "SWGR-1A")) <= 2
    fn, data, _ = make_document("receiving_report", vendor_name=it["vendor"]["name"], item_id="SWGR-1A",
                                po_number=it["po_number"], event_date=svc.clock.today())
    svc.mailbox.inner.send(sim_time=svc.clock.now(), from_addr=it["vendor"]["contact_email"], to_addr=svc.agent_email,
                           subject="Re: SWGR-1A delivered", body="SWGR-1A was delivered to site today.",
                           attachments=[Attachment(fn, "application/pdf", data)])
    client.post("/sim/advance", json={"days": 2})
    fc = client.get("/items/SWGR-1A/forecast").json()
    assert fc["model_version"] == "delivered-proven"
    assert _pending(client, "SWGR-1A") == []  # withdrawn, not re-requested
    n_before = len([a for a in client.get("/approvals").json() if a["item_id"] == "SWGR-1A"])
    client.post("/sim/advance", json={"days": 10})
    assert len([a for a in client.get("/approvals").json() if a["item_id"] == "SWGR-1A"]) == n_before
    acts = [a for a in client.get("/actions", params={"item_id": "SWGR-1A"}).json() if a.get("irreversible")]
    assert acts and all(a["status"] in ("cancelled", "confirmed") for a in acts)
    assert client.get("/invariants").json()["ok"]
