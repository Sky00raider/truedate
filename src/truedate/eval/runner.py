"""Benchmark runner. Owner: Niranjan | PRD 16.2

    python -m truedate.eval.runner --agents baseline_a baseline_b --split test
    python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --limit 20

Writes:
  bench/runs/<agent>/<scenario_id>.json   full run log (mails, forecasts, world events)
  bench/results/<split>.json              aggregated metrics per agent
  bench/results/<split>.md                markdown table (paste into README / deck)
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from truedate.contracts.scenario import Scenario
from truedate.eval.agent_protocol import get_agent
from truedate.eval.metrics import aggregate, markdown_table, run_metrics
from truedate.sim.world import AGENT_EMAIL, World


def scenario_paths(scenarios_dir: str, split: str, limit: int | None = None) -> list[Path]:
    root = Path(scenarios_dir)
    paths = sorted((root / split).glob("*.yaml")) if (root / split).exists() else sorted(
        p for p in root.glob("*.yaml") if Scenario.load(p).split.value == split)
    return paths[:limit] if limit else paths


def run_one(agent_name: str, path: str, runs_dir: str) -> dict:
    sc = Scenario.load(path)
    res = World(sc).run(get_agent(agent_name)).to_dict()
    out = Path(runs_dir) / agent_name / f"{sc.scenario_id}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, default=str))
    return run_metrics(res, sc, AGENT_EMAIL)


def run(agent: str, split: str = "test", scenarios_dir: str = "scenarios/generated",
        runs_dir: str = "bench/runs", limit: int | None = None, workers: int = 1) -> dict:
    paths = [str(p) for p in scenario_paths(scenarios_dir, split, limit)]
    if workers > 1:
        with ProcessPoolExecutor(workers) as ex:
            per_run = list(ex.map(run_one, [agent] * len(paths), paths, [runs_dir] * len(paths)))
    else:
        per_run = [run_one(agent, p, runs_dir) for p in paths]
    return {"agent": agent, "split": split, "aggregate": aggregate(per_run), "runs": per_run}


def compare(agents: list[str], split: str = "test", scenarios_dir: str = "scenarios/generated",
            out_dir: str = "bench", limit: int | None = None, workers: int = 1) -> str:
    results = {a: run(a, split, scenarios_dir, f"{out_dir}/runs", limit, workers) for a in agents}
    res_dir = Path(out_dir) / "results"
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / f"{split}.json").write_text(json.dumps(results, indent=1, default=str))
    table = markdown_table({a: r["aggregate"] for a, r in results.items()})
    note = ("\n\n_Simulated vendors (ProcureSim). Truth timelines are synthetic; results show behaviour on these "
            "patterns, not field accuracy. Scenario files are open._\n")
    (res_dir / f"{split}.md").write_text(table + note)
    return table


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agents", nargs="+", default=["baseline_a", "baseline_b"])
    ap.add_argument("--split", default="test")
    ap.add_argument("--scenarios", default="scenarios/generated")
    ap.add_argument("--out", default="bench")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args()
    print(compare(a.agents, a.split, a.scenarios, a.out, a.limit, a.workers))


if __name__ == "__main__":
    main()
