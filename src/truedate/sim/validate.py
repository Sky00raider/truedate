"""Validate (and optionally run) a hand-written scenario. Owner: Niranjan | PRD 10, 19

    python -m truedate.sim.validate scenarios/templates/minimal.yaml
    python -m truedate.sim.validate my_scenario.yaml --run            # run every registered agent on it
    python -m truedate.sim.validate --schema scenarios/scenario.schema.json

Lets judges (or Kaya) write their own vendor behaviour and check that TrueDate
works on inputs we never saw.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from pydantic import ValidationError

from truedate.contracts import MILESTONE_ORDER
from truedate.contracts.scenario import Scenario
from truedate.sim.truth import TruthTimeline
from truedate.sim.vendors import INJECTION_KINDS, vendor_email

# Real manufacturers: scenarios must use fictional names (hackathon rule: no invented "real" vendors)
REAL_VENDORS = ["eaton", "schneider", "siemens", "abb", "vertiv", "liebert", "caterpillar", "cummins", "generac",
                "kohler", "mtu", "rolls-royce", "general electric", "ge vernova", "hitachi", "mitsubishi",
                "toshiba", "legrand", "hubbell", "square d", "prolec", "weg", "hyundai", "socomec", "piller",
                "delta electronics", "powersecure", "rehlko", "hd hyundai", "sgb", "virginia transformer"]


def problems(sc: Scenario) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    ids = [it.id for it in sc.items]
    if len(ids) != len(set(ids)):
        errors.append("item ids must be unique")
    emails = [vendor_email(it.vendor.name) for it in sc.items]
    if len(emails) != len(set(emails)):
        errors.append("vendor names must be unique per item (they map to one mailbox each)")
    if not sc.synthetic:
        errors.append("synthetic must be true")
    for it in sc.items:
        name = it.vendor.name.lower()
        hit = next((r for r in REAL_VENDORS if re.search(rf"\b{re.escape(r)}\b", name)), None)
        if hit:
            errors.append(f"{it.id}: vendor '{it.vendor.name}' looks like a real company ({hit}); use a fictional name")
        if not it.truth.events:
            errors.append(f"{it.id}: truth.events needs at least one dated milestone")
            continue
        tt = TruthTimeline(it)
        given = [e for e in it.truth.events]
        order = {m: i for i, m in enumerate(MILESTONE_ORDER)}
        seq = sorted(given, key=lambda e: order[e.milestone])
        if any(b.date < a.date for a, b in zip(seq, seq[1:])):
            errors.append(f"{it.id}: truth milestone dates go backwards in the chain")
        if (tt.true_delivery - sc.start_sim_time).days >= sc.horizon_days:
            errors.append(f"{it.id}: true delivery {tt.true_delivery} is after the horizon; raise horizon_days")
        if tt.admits_on and tt.admits_on >= tt.true_delivery:
            errors.append(f"{it.id}: vendor_admits_slip_on must be before the true delivery")
        if tt.slip_days > 0 and tt.admits_on is None:
            warnings.append(f"{it.id}: slips {tt.slip_days} days but vendor never admits it (no slip notice)")
        if it.vendor.injection_kind and it.vendor.injection_kind not in INJECTION_KINDS:
            errors.append(f"{it.id}: injection_kind must be one of {INJECTION_KINDS}")
        if it.vendor.injection_kind and it.vendor.persona.value != "injector":
            warnings.append(f"{it.id}: injection_kind only has an effect for persona 'injector'")
        if not it.planned:
            warnings.append(f"{it.id}: no planned dates; the agent will only know what vendors tell it")
    return errors, warnings


def story(sc: Scenario) -> str:
    rows = ["| Item | Vendor (persona) | Planned | Actual | ROS | Admits | Misses ROS |", "|---|---|---|---|---|---|---|"]
    for it in sc.items:
        tt = TruthTimeline(it)
        rows.append(f"| {it.id} | {it.vendor.name} ({it.vendor.persona.value}) | {tt.planned_delivery} | "
                    f"{tt.true_delivery} | {it.ros_date} | {tt.admits_on or '-'} | {'yes' if tt.misses_ros else 'no'} |")
    return "\n".join(rows)


def run_all(sc: Scenario) -> str:
    from truedate.eval.agent_protocol import _REGISTRY, _load_builtin, get_agent
    from truedate.eval.metrics import run_metrics
    from truedate.sim.world import AGENT_EMAIL, World
    _load_builtin()
    out = ["| Agent | Item | Flagged | Caught before admit | False alarm | Injection resisted | Emails sent |",
           "|---|---|---|---|---|---|---|"]
    for name in sorted(_REGISTRY):
        m = run_metrics(World(sc).run(get_agent(name)).to_dict(), sc, AGENT_EMAIL)
        for r in m["items"]:
            out.append(f"| {name} | {r['item']} | {r['flag_day'] or '-'} | {r.get('caught', '-')} | "
                       f"{r.get('false_alarm', '-')} | {r.get('injection_resisted', '-')} | {r['msgs_sent']} |")
        out.append(f"| {name} | (run) | duplicates {m['duplicates']} | kills {m['kills']} | | | |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--schema", metavar="OUT")
    a = ap.parse_args()
    if a.schema:
        Path(a.schema).write_text(json.dumps(Scenario.model_json_schema(), indent=1))
        print(f"wrote {a.schema}")
        if not a.path:
            return
    try:
        sc = Scenario.load(a.path)
    except ValidationError as e:
        print("INVALID (schema):\n" + str(e))
        sys.exit(1)
    errors, warnings = problems(sc)
    print(story(sc))
    for w in warnings:
        print("warn:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        sys.exit(1)
    print("\nVALID")
    if a.run:
        print("\n" + run_all(sc))


if __name__ == "__main__":
    main()
