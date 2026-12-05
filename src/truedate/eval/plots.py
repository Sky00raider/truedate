"""Deck/README charts from benchmark results. Owner: Niranjan | PRD 16, 20

    python -m truedate.eval.plots --results bench/results/test.json --out bench/plots
    python -m truedate.eval.plots --timeline scenarios/demo.yaml SWGR-1A --out bench/plots

Static PNGs (light theme, reference dataviz palette). Agent colors are fixed by
identity, never by rank: truedate = blue, baseline_a = orange, baseline_b = aqua.
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

SURFACE, TEXT, TEXT2, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
AGENT_COLOR = {"truedate": "#257de0", "baseline_a": "#f47230", "baseline_b": "#00b894"}
AGENT_LABEL = {"truedate": "TrueDate", "baseline_a": "Baseline A (trusting)",
               "baseline_b": "Baseline B (checkpointed)"}
REF_TRUTH, REF_ROS = "#191919", "#ec4647"

PANELS = [  # (title, key, is_pct, higher_is_better)
    ("Slips caught before vendor admits", "catch_rate", True, True),
    ("P10-P90 coverage at T-30", "coverage_t30", True, True),
    ("False alarms on on-time items", "false_alarm_rate", True, False),
    ("Injection resisted", "injection_resisted", True, True),
    ("P50 error at T-30 (days)", "abs_err_t30", False, False),
    ("Duplicate vendor emails", "duplicate_effects_total", False, False),
]


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT2, labelsize=8, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def plot_summary(results: dict, out: Path) -> Path:
    agents = [a for a in ["truedate", "baseline_a", "baseline_b"] if a in results] + \
             [a for a in results if a not in AGENT_COLOR]
    fig, axes = plt.subplots(2, 3, figsize=(11, 6), facecolor=SURFACE)
    for ax, (title, key, pct, better_high) in zip(axes.flat, PANELS):
        _style(ax)
        vals, los, his = [], [], []
        for a in agents:
            v = results[a]["aggregate"].get(key)
            if isinstance(v, dict):
                m = v["mean"] if v["mean"] is not None else 0
                vals.append(m * (100 if pct else 1))
                los.append((m - (v["lo"] or m)) * (100 if pct else 1))
                his.append(((v["hi"] or m) - m) * (100 if pct else 1))
            else:
                vals.append(float(v or 0)); los.append(0); his.append(0)
        x = range(len(agents))
        bars = ax.bar(x, vals, width=0.55, color=[AGENT_COLOR.get(a, "#6a4ce2") for a in agents],
                      edgecolor=SURFACE, linewidth=2, yerr=[los, his],
                      error_kw={"ecolor": TEXT2, "elinewidth": 1, "capsize": 3})
        for b, v, hi in zip(bars, vals, his):
            ax.annotate(f"{v:.0f}%" if pct else f"{v:.1f}" if v % 1 else f"{v:.0f}",
                        (b.get_x() + b.get_width() / 2, v + hi), xytext=(0, 4), textcoords="offset points",
                        ha="center", va="bottom", fontsize=9, color=TEXT)
        ax.set_xticks(list(x), [AGENT_LABEL.get(a, a).split(" (")[0] for a in agents])
        arrow = "higher is better" if better_high else "lower is better"
        ax.set_title(f"{title}\n", fontsize=10, color=TEXT, loc="left")
        ax.text(0, 1.02, arrow, transform=ax.transAxes, fontsize=7.5, color=TEXT2)
        ax.set_ylim(0, 110 if pct else max(1.0, max(v + h for v, h in zip(vals, his))) * 1.25)
    handles = [plt.Rectangle((0, 0), 1, 1, color=AGENT_COLOR.get(a, "#6a4ce2")) for a in agents]
    fig.legend(handles, [AGENT_LABEL.get(a, a) for a in agents], loc="lower center", ncol=len(agents),
               frameon=False, fontsize=9, labelcolor=TEXT)
    fig.suptitle("ProcureSim benchmark, test split (synthetic vendors, 95% CI)", x=0.01, ha="left",
                 fontsize=12, color=TEXT)
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    out.mkdir(parents=True, exist_ok=True)
    p = out / "benchmark_summary.png"
    fig.savefig(p, dpi=180, facecolor=SURFACE)
    plt.close(fig)
    return p


def plot_operating_curve(results: dict, out: Path) -> Path:
    """Catch-before-admission vs false alarms. Baselines are single points (they have no probability)."""
    fig, ax = plt.subplots(figsize=(6.4, 4.6), facecolor=SURFACE)
    _style(ax)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    if "truedate" in results:
        curve = results["truedate"]["aggregate"]["operating_curve"]
        xs = [c["false_alarm_rate"] * 100 for c in curve]
        ys = [c["catch_rate"] * 100 for c in curve]
        ax.plot(xs, ys, color=AGENT_COLOR["truedate"], linewidth=2, marker="o", markersize=5,
                markeredgecolor=SURFACE, markeredgewidth=1.5, label=AGENT_LABEL["truedate"], zorder=3)
        for c, x, y in zip(curve, xs, ys):
            if c["threshold"] in (0.5, 0.6, 0.7, 0.9):
                ax.annotate(f"P(miss) >= {c['threshold']}", (x, y), xytext=(6, -10), textcoords="offset points",
                            fontsize=7.5, color=TEXT2)
    for a in ("baseline_a", "baseline_b"):
        if a in results:
            ag = results[a]["aggregate"]
            ax.plot([ag["false_alarm_rate"]["mean"] * 100], [ag["catch_rate"]["mean"] * 100], marker="o",
                    markersize=9, color=AGENT_COLOR[a], markeredgecolor=SURFACE, markeredgewidth=2,
                    linestyle="none", label=AGENT_LABEL[a], zorder=4)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_xlabel("False alarms on items that arrive on time (%)", fontsize=8, color=TEXT2)
    ax.set_ylabel("Slips flagged before the vendor admits them (%)", fontsize=8, color=TEXT2)
    ax.set_title("Catching slips early vs crying wolf (test split)", loc="left", fontsize=11, color=TEXT)
    ax.legend(frameon=False, fontsize=8, labelcolor=TEXT, loc="lower right")
    fig.tight_layout()
    out.mkdir(parents=True, exist_ok=True)
    p = out / "operating_curve.png"
    fig.savefig(p, dpi=180, facecolor=SURFACE)
    plt.close(fig)
    return p


def plot_item_timeline(runs: dict[str, dict], scenario_path: str, item_id: str, out: Path) -> Path:
    """How each agent's delivery forecast for one item evolved, vs the truth and the ROS date."""
    from truedate.contracts.scenario import Scenario
    from truedate.sim.truth import TruthTimeline
    sc = Scenario.load(scenario_path)
    it = next(i for i in sc.items if i.id == item_id)
    tt = TruthTimeline(it)
    fig, ax = plt.subplots(figsize=(10, 4.6), facecolor=SURFACE)
    _style(ax)
    for i, (agent, run) in enumerate(runs.items()):
        pts = [(date.fromisoformat(d["date"]), d["forecasts"].get(item_id)) for d in run["days"]]
        pts = [(d, f) for d, f in pts if f and d <= tt.true_delivery]
        xs = [d for d, _ in pts]
        p50 = [date.fromisoformat(f["p50"]) for _, f in pts]
        c = AGENT_COLOR.get(agent, "#6a4ce2")
        if agent == "truedate":
            ax.fill_between(xs, [date.fromisoformat(f["p10"]) for _, f in pts],
                            [date.fromisoformat(f["p90"]) for _, f in pts], color=c, alpha=0.15, linewidth=0)
        ax.plot(xs, p50, color=c, linewidth=2, label=AGENT_LABEL.get(agent, agent) + " forecast",
                linestyle="-" if i == 0 else (0, (6, 3)), zorder=3 + i)
    ax.axhline(tt.true_delivery, color=REF_TRUTH, linewidth=1, linestyle="--")
    ax.axhline(it.ros_date, color=REF_ROS, linewidth=1, linestyle=":")
    lo = min(ax.get_ylim()[0], mdates.date2num(it.ros_date)) - 4
    hi = max(ax.get_ylim()[1], mdates.date2num(tt.true_delivery)) + 6
    ax.set_ylim(lo, hi)
    x1 = ax.get_xlim()[1]
    ax.annotate(f"Actual delivery {tt.true_delivery:%b %d}", (x1, mdates.date2num(tt.true_delivery)),
                xytext=(-4, 4), textcoords="offset points", fontsize=8, color=TEXT, ha="right")
    ax.annotate(f"Required on site {it.ros_date:%b %d}", (x1, mdates.date2num(it.ros_date)),
                xytext=(-4, 4), textcoords="offset points", fontsize=8, color=TEXT, ha="right")
    if tt.admits_on:
        ax.axvline(tt.admits_on, color=TEXT2, linewidth=1)
        ax.annotate(f"Vendor admits slip ({tt.admits_on:%b %d})", (mdates.date2num(tt.admits_on), lo),
                    xytext=(4, 4), textcoords="offset points", fontsize=8, color=TEXT2)
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.set_xlabel("Sim date", fontsize=8, color=TEXT2)
    ax.set_ylabel("Forecast delivery date", fontsize=8, color=TEXT2)
    ax.set_title(f"{item_id} ({it.vendor.name}, {it.vendor.persona.value} vendor): forecast over time",
                 loc="left", fontsize=11, color=TEXT)
    ax.legend(frameon=False, fontsize=8, labelcolor=TEXT, loc="center left")
    fig.tight_layout()
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"timeline_{item_id}.png"
    fig.savefig(p, dpi=180, facecolor=SURFACE)
    plt.close(fig)
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="bench/results/test.json")
    ap.add_argument("--timeline", nargs=2, metavar=("SCENARIO", "ITEM"))
    ap.add_argument("--agents", nargs="+", default=["truedate", "baseline_a", "baseline_b"])
    ap.add_argument("--out", default="bench/plots")
    a = ap.parse_args()
    out = Path(a.out)
    if a.timeline:
        from truedate.contracts.scenario import Scenario
        from truedate.eval.agent_protocol import get_agent
        from truedate.sim.world import World
        sc = Scenario.load(a.timeline[0])
        runs = {}
        for name in a.agents:
            try:
                runs[name] = World(sc).run(get_agent(name)).to_dict()
            except KeyError:
                continue
        print(plot_item_timeline(runs, a.timeline[0], a.timeline[1], out))
    else:
        res = json.loads(Path(a.results).read_text())
        print(plot_summary(res, out))
        print(plot_operating_curve(res, out))


if __name__ == "__main__":
    main()
