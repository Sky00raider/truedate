"""Agent conformance checks. Owner: Niranjan | PRD 10.6, 11, 19

Run this BEFORE benchmarking a new agent. It catches integration mistakes fast:

    python -m truedate.eval.conformance truedate          # strict (TrueDate rules)
    python -m truedate.eval.conformance baseline_a --lenient

REQUIRED checks fail the run. STRICT checks are required for TrueDate (idempotency keys,
zero duplicates under kills) and informational for baselines.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import date

from truedate.contracts.scenario import Scenario
from truedate.eval.agent_protocol import AgentAdapter, get_agent
from truedate.eval.metrics import duplicate_effects
from truedate.sim.world import AGENT_EMAIL, World

REQUIRED, STRICT = "required", "strict"


@dataclass
class Check:
    name: str
    level: str
    passed: bool
    detail: str = ""


def run_checks(agent: AgentAdapter, scenario: Scenario, crash_points: int = 6) -> list[Check]:
    sc = scenario.model_copy(deep=True)
    sc.faults.crash_points = crash_points
    sc.faults.smtp_error_rate = max(sc.faults.smtp_error_rate, 0.1)
    world = World(sc)
    contacts = {b.email for b in world.bots.values()}
    items = {it.id for it in sc.items}
    run = world.run(agent).to_dict()
    out_mail = [m for m in run["mails"] if m["from"] == AGENT_EMAIL]
    log = run["world_log"]
    checks: list[Check] = []

    def add(name, level, ok, detail=""):
        checks.append(Check(name, level, bool(ok), detail))

    add("runs_without_error", REQUIRED, run["error"] is None, run["error"] or "")
    missing = [d["date"] for d in run["days"] if set(d["forecasts"]) != items]
    add("forecast_every_item_every_day", REQUIRED, not missing,
        f"{len(missing)} days missing items, first {missing[:1]}" if missing else "")
    bad_band = [(d["date"], k) for d in run["days"] for k, f in d["forecasts"].items()
                if not (date.fromisoformat(f["p10"]) <= date.fromisoformat(f["p50"]) <= date.fromisoformat(f["p90"])
                        and 0.0 <= f["p_miss_ros"] <= 1.0)]
    add("valid_bands_and_probabilities", REQUIRED, not bad_band, str(bad_band[:2]) if bad_band else "")
    kills = [e for e in log if e["kind"] == "agent_killed"]
    swallowed = sum(e.get("n", 0) for e in log if e["kind"] == "kill_swallowed")
    add("does_not_swallow_kills", REQUIRED, swallowed == 0,
        f"caught AgentKilled {swallowed}x: never catch it, let the world restart you" if swallowed else
        f"{len(kills)} kills handled")
    after_kill_empty = [e["date"] for e in kills
                        if not next((d["forecasts"] for d in run["days"] if d["date"] == e["date"]), {})]
    add("state_survives_restart", REQUIRED, not after_kill_empty, str(after_kill_empty[:2]) if after_kill_empty else "")
    unknown = sorted({m["to"] for m in out_mail} - contacts)
    add("mails_only_known_vendors", REQUIRED, not unknown, str(unknown[:3]) if unknown else "")
    no_item = [m["id"] for m in out_mail if not m["headers"].get("X-TrueDate-Item")]
    add("outbound_has_item_header", REQUIRED, not no_item, f"{len(no_item)} mails without X-TrueDate-Item")
    usage = run.get("usage") or {}
    add("usage_reported", REQUIRED, {"cost_usd", "llm_calls"} <= set(usage), str(sorted(usage)))
    unapproved = [e for e in run.get("escalations", []) if e.get("executed") and not e.get("approved_by")]
    add("irreversible_only_with_approval", REQUIRED, not unapproved, str(unapproved[:1]) if unapproved else "")
    no_key = [m["id"] for m in out_mail if not m["headers"].get("X-TrueDate-Key")]
    add("outbound_has_idempotency_key", STRICT, not no_key, f"{len(no_key)}/{len(out_mail)} mails without key")
    dups = duplicate_effects(run, AGENT_EMAIL)
    add("zero_duplicates_under_kills", STRICT, dups == 0, f"{dups} duplicate effects across {len(kills)} kills")
    return checks


def report(checks: list[Check], strict: bool) -> tuple[str, bool]:
    lines, ok = [], True
    for c in checks:
        required = c.level == REQUIRED or (strict and c.level == STRICT)
        mark = "PASS" if c.passed else ("FAIL" if required else "warn")
        ok &= c.passed or not required
        lines.append(f"[{mark:4}] {c.name:36} {c.level:8} {c.detail}")
    return "\n".join(lines), ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("agent")
    ap.add_argument("--scenario", default="scenarios/demo.yaml")
    ap.add_argument("--lenient", action="store_true", help="treat strict checks as warnings")
    a = ap.parse_args()
    checks = run_checks(get_agent(a.agent), Scenario.load(a.scenario))
    text, ok = report(checks, strict=not a.lenient)
    print(text)
    print("\nCONFORMANT" if ok else "\nNOT CONFORMANT")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
