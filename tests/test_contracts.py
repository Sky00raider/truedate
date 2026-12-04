from datetime import date, datetime
from pathlib import Path

import pytest

from truedate.contracts import (
    Action, ActionKind, Forecast, Scenario, TrueDateBand,
    idempotency_key, state_hash, IRREVERSIBLE_ACTIONS, EvidenceGrade, PROOF_THRESHOLD,
)

ROOT = Path(__file__).resolve().parents[1]


def test_example_scenario_loads_and_hides_truth():
    sc = Scenario.load(ROOT / "scenarios/example_dh2_swgr_optimist.yaml")
    assert sc.items[0].vendor.name == "Northwind Switchgear Co."
    view = sc.agent_view()
    assert "truth" not in view["items"][0]
    assert "persona" not in view["items"][0]["vendor"]
    assert "faults" not in view


def test_idempotency_key_is_deterministic_per_sim_day():
    a = idempotency_key("J1", "SWGR-2A", "send_evidence_request", "fat_scheduled", datetime(2027, 2, 10, 9))
    b = idempotency_key("J1", "SWGR-2A", "send_evidence_request", "fat_scheduled", datetime(2027, 2, 10, 17))
    c = idempotency_key("J1", "SWGR-2A", "send_evidence_request", "fat_scheduled", datetime(2027, 2, 11, 9))
    assert a == b and a != c


def test_state_hash_changes_with_facts():
    h1 = state_hash(date(2027, 4, 24), 0.78, 5, {"amount": 25000})
    h2 = state_hash(date(2027, 5, 2), 0.78, 5, {"amount": 25000})
    assert h1 != h2


def test_band_must_be_ordered():
    with pytest.raises(ValueError):
        TrueDateBand(p10=date(2027, 5, 1), p50=date(2027, 4, 1), p90=date(2027, 6, 1))


def test_forecast_roundtrip():
    f = Forecast(
        item_id="SWGR-2A", as_of=date(2027, 2, 12), vendor_claimed_delivery=date(2027, 4, 1),
        truedate=TrueDateBand(p10=date(2027, 4, 10), p50=date(2027, 4, 24), p90=date(2027, 5, 12)),
        ros_date=date(2027, 4, 15), p_miss_ros=0.78, confidence="medium", needs_human=True,
    )
    assert Forecast.model_validate_json(f.model_dump_json()) == f


def test_irreversible_actions_need_approval():
    a = Action(id="a1", kind=ActionKind.AUTHORIZE_EXPEDITE_FEE, idempotency_key="k",
               created_at=datetime(2027, 2, 12))
    assert a.requires_approval
    assert ActionKind.SEND_FOLLOW_UP not in IRREVERSIBLE_ACTIONS
    assert PROOF_THRESHOLD == EvidenceGrade.E3
