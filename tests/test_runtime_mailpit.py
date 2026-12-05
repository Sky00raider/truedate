"""Live Mailpit: crash after a real SMTP send, recover, reconcile via the API. Skipped without Mailpit.

    docker compose up -d mailpit && uv run pytest tests/test_runtime_mailpit.py
"""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime

import httpx
import pytest

from truedate.contracts import ActionKind, ActionStatus
from truedate.eval.agent_protocol import AgentKilled
from truedate.runtime.recovery import recover
from truedate.sim.mailpit_client import MailpitMailbox

API = os.getenv("MAILPIT_API_TEST", "http://localhost:8025")
AGENT = "expediting@truedate.local"


def _up() -> bool:
    try:
        return httpx.get(f"{API}/api/v1/info", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not _up(), reason="Mailpit not running (docker compose up -d mailpit)")


class KillAfterSend:
    def __init__(self, inner):
        self.inner, self.armed = inner, False

    def send(self, **kw):
        m = self.inner.send(**kw)
        if self.armed:
            self.armed = False
            raise AgentKilled("killed after real SMTP send")
        return m

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_crash_after_real_send_reconciles_against_mailpit(tmp_path):
    now = datetime(2027, 2, 10, 9)
    vendor = f"vendor-{uuid.uuid4().hex[:8]}@northwind.example"
    mb = KillAfterSend(MailpitMailbox(api=API))
    rt = recover(str(tmp_path / "td.db"), mb, AGENT)
    action, _ = rt.outbox.enqueue(job_id="J1", item_id="SWGR-1A", kind=ActionKind.SEND_EVIDENCE_REQUEST,
                                  sim_time=now, milestone=f"fat_scheduled-{uuid.uuid4().hex[:6]}",
                                  payload={"to": vendor, "subject": "FAT slot ref?", "body": "Please send it."})
    mb.armed = True
    with pytest.raises(AgentKilled):
        rt.outbox.dispatch_pending(now)
    rt.close()
    time.sleep(0.5)  # let Mailpit index the message

    fresh = MailpitMailbox(api=API)  # new process, empty caches
    assert len(fresh.find_by_key(action.idempotency_key)) == 1
    rt2 = recover(str(tmp_path / "td.db"), fresh, AGENT, now=now)
    assert rt2.last_recovery["outbox"] == {"reconciled": 1, "resent": 0, "unknown": 0}
    assert rt2.rm.actions[action.id].status == ActionStatus.CONFIRMED
    time.sleep(0.3)
    assert len(fresh.find_by_key(action.idempotency_key)) == 1  # still exactly one email
