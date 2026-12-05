"""Fit forecast calibration on the CALIB split only. Owner: Rohan (taken over) | PRD 9.1 step 5

    python -m truedate.brain.calibrate            # writes brain/calibration.json

1. Run TrueDate with calibration OFF on the calib split (40 scenarios, never used for tuning or test)
2. p_miss: isotonic regression (pool-adjacent-violators) of raw P(miss ROS) -> observed miss rate
3. band: split-conformal scale s so that [P50 - s(P50-P10), P50 + s(P90-P50)] covers 80%
   of true deliveries at T-60/45/30/14
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from truedate.contracts.scenario import Scenario
from truedate.sim.truth import TruthTimeline

TARGET = 0.80
OUT = Path(__file__).parent / "calibration.json"


def _one(path: str) -> tuple[list, list]:
    os.environ["TRUEDATE_CALIBRATION"] = "off"
    from truedate.eval.agent_protocol import get_agent
    from truedate.sim.world import World
    sc = Scenario.load(path)
    run = World(sc).run(get_agent("truedate")).to_dict()
    days = {d["date"]: d["forecasts"] for d in run["days"]}
    pm, scores = [], []
    for it in sc.items:
        tt = TruthTimeline(it)
        y = tt.true_delivery
        for k, fcs in days.items():
            f = fcs.get(it.id)
            d = date.fromisoformat(k)
            if f and d < y and (y - d).days % 3 == 0:
                pm.append((f["p_miss_ros"], int(tt.misses_ros)))
        for h in (60, 45, 30, 14):
            f = days.get((y - timedelta(days=h)).isoformat(), {}).get(it.id)
            if not f:
                continue
            p10, p50, p90 = (date.fromisoformat(f[x]).toordinal() for x in ("p10", "p50", "p90"))
            yo = y.toordinal()
            lo, hi = max(p50 - p10, 1), max(p90 - p50, 1)
            scores.append((p50 - yo) / lo if yo < p50 else (yo - p50) / hi)
    return pm, scores


def isotonic(x: np.ndarray, y: np.ndarray, n_bins: int = 20) -> list[list[float]]:
    order = np.argsort(x)
    x, y = x[order], y[order]
    edges = np.quantile(x, np.linspace(0, 1, n_bins + 1))
    blocks = []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (x >= a) & (x <= b)
        if m.sum():
            blocks.append([float(x[m].mean()), float(y[m].mean()), int(m.sum())])
    # pool adjacent violators
    i = 0
    while i < len(blocks) - 1:
        if blocks[i][1] > blocks[i + 1][1]:
            a, b = blocks[i], blocks[i + 1]
            w = a[2] + b[2]
            blocks[i] = [(a[0] * a[2] + b[0] * b[2]) / w, (a[1] * a[2] + b[1] * b[2]) / w, w]
            del blocks[i + 1]
            i = max(i - 1, 0)
        else:
            i += 1
    pts = [[0.0, blocks[0][1]]] + [[round(b[0], 4), round(b[1], 4)] for b in blocks] + [[1.0, blocks[-1][1]]]
    return pts


def fit(split: str = "calib", workers: int = 4) -> dict:
    paths = sorted(str(p) for p in Path(f"scenarios/generated/{split}").glob("*.yaml"))
    with ProcessPoolExecutor(workers) as ex:
        res = list(ex.map(_one, paths))
    pm = np.array([p for r in res for p in r[0]], dtype=float)
    scores = np.array([s for r in res for s in r[1]], dtype=float)
    n = len(scores)
    q = float(np.quantile(scores, min(1.0, np.ceil((n + 1) * TARGET) / n)))
    calib = {"scale": round(max(q, 0.5), 3), "pmiss_map": isotonic(pm[:, 0], pm[:, 1]),
             "fitted_on": split, "n_scenarios": len(paths), "n_band_points": n, "n_pmiss_points": int(len(pm))}
    OUT.write_text(json.dumps(calib, indent=1))
    return calib


if __name__ == "__main__":
    c = fit()
    print(json.dumps({k: v for k, v in c.items() if k != "pmiss_map"}, indent=1))
    print("pmiss_map", c["pmiss_map"])
