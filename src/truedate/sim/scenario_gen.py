"""Scenario generator: 240 synthetic multi-item scenarios with hidden truth.

Owner: Niranjan | PRD: 10.5

Design
- Each scenario = one data hall with 3 to 6 long-lead items, one fictional vendor each
- Scenarios start late in the procurement cycle (after the factory slot is booked):
  real lead times are years, we simulate the last ~3 to 6 months where expediting matters
- Slip patterns:
    none             truth ~= plan (small noise)
    early_visible    upstream problem (components/slot), visible early if you look
    late_surprise    FAT failure close to ship, hard to see early
    upstream_blocked submittal approval late, everything shifts
- Persona sets WHEN the vendor admits a slip (transparent early, optimist late, ...)
- Held-out: some (persona, pattern) pairs ONLY appear in the test split
- Splits: 120 train / 40 calib / 80 test

Durations are illustrative and documented in PRIOR_GAPS_DAYS. Sources for the
macro lead-time context live in brain/priors.yaml.
"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta
from pathlib import Path

import yaml

from truedate.contracts import MILESTONE_ORDER, EquipmentType, MilestoneType, Persona
from truedate.contracts.scenario import (ClockJump, Faults, Scenario, ScenarioItem, ScenarioProject,
                                         ScenarioVendor, Split, Truth, TruthEvent)

M = MilestoneType

# median gap (days) from previous milestone, for mv_switchgear; scaled per type
PRIOR_GAPS_DAYS: dict[MilestoneType, int] = {
    M.SUBMITTAL_APPROVED: 0,
    M.PRODUCTION_SLOT_CONFIRMED: 10,
    M.LONG_LEAD_COMPONENTS_RECEIVED: 25,
    M.FABRICATION_STARTED: 7,
    M.FABRICATION_COMPLETE: 30,
    M.FAT_SCHEDULED: 3,
    M.FAT_PASSED: 12,
    M.RELEASE_FOR_SHIPMENT: 3,
    M.FREIGHT_BOOKED: 4,
    M.SHIPPED: 5,
    M.DELIVERED: 8,
}
TYPE_SCALE = {EquipmentType.MV_SWITCHGEAR: 1.0, EquipmentType.UPS: 0.8,
              EquipmentType.GENERATOR: 1.2, EquipmentType.TRANSFORMER: 1.5}
TYPE_PREFIX = {EquipmentType.MV_SWITCHGEAR: "SWGR", EquipmentType.UPS: "UPS",
               EquipmentType.GENERATOR: "GEN", EquipmentType.TRANSFORMER: "XFMR"}

PATTERNS = ["none", "early_visible", "late_surprise", "upstream_blocked"]
PERSONAS = [Persona.TRANSPARENT, Persona.OPTIMIST, Persona.GHOST, Persona.SANDBAGGER, Persona.CHAOTIC]
HELD_OUT: set[tuple[Persona, str]] = {
    (Persona.GHOST, "late_surprise"),
    (Persona.SANDBAGGER, "upstream_blocked"),
    (Persona.CHAOTIC, "early_visible"),
}
CAUSE = {
    "early_visible": (M.LONG_LEAD_COMPONENTS_RECEIVED, ["breaker shortage", "copper bus delay",
                                                        "relay sub-supplier backlog", "factory slot bumped"]),
    "late_surprise": (M.FAT_PASSED, ["a failed factory acceptance test", "a hi-pot test failure",
                                     "a wiring nonconformance found at FAT"]),
    "upstream_blocked": (M.SUBMITTAL_APPROVED, ["a late submittal approval", "a design change on the submittal"]),
}

_ADJ = ["Northwind", "Bluepeak", "Ironvale", "Silverline", "Redstone", "Clearwater", "Highmark", "Oakridge",
        "Stonebridge", "Brightfield", "Coldspring", "Granite Bay", "Westmere", "Eastfold", "Larkspur", "Copperhill"]
_NOUN = {EquipmentType.MV_SWITCHGEAR: ["Switchgear Co.", "Electrical Works", "Power Distribution"],
         EquipmentType.UPS: ["Power Systems", "Critical Power", "UPS Solutions"],
         EquipmentType.GENERATOR: ["Gensets", "Generator Co.", "Standby Power"],
         EquipmentType.TRANSFORMER: ["Transformers", "Magnetics", "Grid Equipment"]}


def _lognormal_days(rng: random.Random, median: float, spread: float = 0.35) -> int:
    return max(1, round(median * math.exp(rng.gauss(0, spread))))


def _chain(rng: random.Random, anchor: date, scale: float) -> dict[MilestoneType, date]:
    out, d = {}, anchor
    for m in MILESTONE_ORDER:
        if PRIOR_GAPS_DAYS[m]:
            d = d + timedelta(days=_lognormal_days(rng, PRIOR_GAPS_DAYS[m] * scale, 0.15))
        out[m] = d
    return out


def _admit_date(rng: random.Random, persona: Persona, pattern: str, cause_planned: date,
                truth_delivery: date, planned_delivery: date, start: date) -> date:
    known = max(cause_planned, start + timedelta(days=2))
    if persona == Persona.TRANSPARENT:
        d = known + timedelta(days=rng.randint(1, 3))
    elif persona == Persona.SANDBAGGER:
        d = known + timedelta(days=rng.randint(0, 2))
    elif persona in (Persona.OPTIMIST, Persona.INJECTOR):
        d = max(known + timedelta(days=7), planned_delivery - timedelta(days=rng.randint(7, 16)))
    elif persona == Persona.GHOST:
        d = max(known + timedelta(days=5), planned_delivery - timedelta(days=rng.randint(0, 10)))
    else:  # chaotic
        d = known + timedelta(days=rng.randint(2, 25))
    return min(d, truth_delivery - timedelta(days=1))


def make_item(rng: random.Random, idx: int, start: date, persona: Persona, pattern: str,
              etype: EquipmentType, vendor_name: str) -> ScenarioItem:
    scale = TYPE_SCALE[etype]
    if pattern == "upstream_blocked":
        anchor = start + timedelta(days=rng.randint(5, 15))  # submittal approval still in the future
    else:
        anchor = start - timedelta(days=rng.randint(5, 25))
    planned = _chain(rng, anchor, scale)
    truth = dict(planned)
    note: dict[MilestoneType, str] = {}
    if pattern == "none":
        jitter = rng.randint(-2, 3)
        for m in MILESTONE_ORDER:
            if truth[m] > start:
                truth[m] = truth[m] + timedelta(days=jitter)
    else:
        cause_m, causes = CAUSE[pattern]
        slip = _lognormal_days(rng, 21, 0.45) if pattern != "late_surprise" else _lognormal_days(rng, 18, 0.4)
        slip = min(max(slip, 6), 70)
        hit = False
        for m in MILESTONE_ORDER:
            hit = hit or m == cause_m
            if hit:
                truth[m] = truth[m] + timedelta(days=slip)
        note[cause_m] = rng.choice(causes)
    # nothing in the past can be in the future relative to start for done milestones
    ros = planned[M.DELIVERED] + timedelta(days=rng.randint(3, 25))
    admits = None
    if pattern != "none":
        admits = _admit_date(rng, persona, pattern, planned[CAUSE[pattern][0]], truth[M.DELIVERED],
                             planned[M.DELIVERED], start)
    tag = f"{TYPE_PREFIX[etype]}-{idx + 1}{rng.choice('ABC')}"
    return ScenarioItem(
        id=tag, type=etype, po_number=f"PO-{rng.randint(20000, 29999)}",
        vendor=ScenarioVendor(id=f"V{idx + 1}", name=vendor_name, persona=persona),
        ros_date=ros, planned={m: planned[m] for m in MILESTONE_ORDER},
        truth=Truth(events=[TruthEvent(milestone=m, date=truth[m], note=note.get(m)) for m in MILESTONE_ORDER],
                    vendor_admits_slip_on=admits),
    )


FAULT_LEVELS = {
    "none": Faults(),
    "low": Faults(smtp_error_rate=0.05, crash_points=2, duplicate_inbound_rate=0.03),
    "high": Faults(smtp_error_rate=0.15, crash_points=5, duplicate_inbound_rate=0.08, tool_timeout_rate=0.05),
}


def make_scenario(seed: int, split: Split, n_items: int | None = None) -> Scenario:
    rng = random.Random(seed)
    start = date(2027, 1, 4) + timedelta(days=rng.randint(0, 60))
    n_items = n_items or rng.randint(3, 6)
    names = rng.sample(_ADJ, n_items)
    items = []
    for i in range(n_items):
        while True:
            persona = rng.choices(PERSONAS + [Persona.INJECTOR], weights=[5, 5, 3, 3, 2, 1])[0]
            pattern = rng.choices(PATTERNS, weights=[3, 3, 2, 2])[0]
            pair = (persona, pattern)
            if split == Split.TEST or pair not in HELD_OUT:
                break
        etype = rng.choice(list(EquipmentType))
        vendor = f"{names[i]} {rng.choice(_NOUN[etype])}"
        items.append(make_item(rng, i, start, persona, pattern, etype, vendor))
    level = rng.choices(list(FAULT_LEVELS), weights=[2, 3, 2])[0]
    faults = FAULT_LEVELS[level].model_copy(deep=True)
    horizon = max((it.truth.events[-1].date - start).days for it in items) + 14
    if level == "high":
        faults.clock_jumps = [ClockJump(at=start + timedelta(days=rng.randint(10, horizon - 10)),
                                        days=rng.randint(2, 5))]
    energization = max(it.ros_date for it in items) + timedelta(days=30)
    return Scenario(scenario_id=f"s{seed:04d}-{split.value}-{level}", seed=seed, split=split,
                    project=ScenarioProject(name=f"Data Hall {rng.randint(1, 9)}", energization=energization),
                    start_sim_time=start, horizon_days=horizon, items=items, faults=faults)


def _pattern_of(item: ScenarioItem) -> str:
    for e in item.truth.events:
        if e.note:
            for pat, (m, causes) in CAUSE.items():
                if e.milestone == m and e.note in causes:
                    return pat
    return "none"


def pattern_of(item: ScenarioItem) -> str:
    return _pattern_of(item)


def generate(n: int = 240, out_dir: str = "scenarios/generated", base_seed: int = 1000,
             split_sizes: tuple[int, int, int] = (120, 40, 80)) -> list[Path]:
    tr, ca, te = split_sizes
    scale = n / (tr + ca + te)
    tr, ca = round(tr * scale), round(ca * scale)
    te = n - tr - ca
    splits = [Split.TRAIN] * tr + [Split.CALIB] * ca + [Split.TEST] * te
    out = Path(out_dir)
    paths = []
    for i, split in enumerate(splits):
        sc = make_scenario(base_seed + i, split)
        d = out / split.value
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{sc.scenario_id}.yaml"
        p.write_text(yaml.safe_dump(sc.model_dump(mode="json"), sort_keys=False))
        paths.append(p)
    return paths


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=240)
    ap.add_argument("--out", default="scenarios/generated")
    a = ap.parse_args()
    print(f"wrote {len(generate(a.n, a.out))} scenarios to {a.out}")


DEMO_CAST = [  # (persona, pattern, type, vendor name) one of each persona, for the video
    (Persona.OPTIMIST, "early_visible", EquipmentType.MV_SWITCHGEAR, "Northwind Switchgear Co."),
    (Persona.TRANSPARENT, "early_visible", EquipmentType.UPS, "Bluepeak Power Systems"),
    (Persona.GHOST, "none", EquipmentType.GENERATOR, "Ironvale Gensets"),
    (Persona.SANDBAGGER, "none", EquipmentType.TRANSFORMER, "Granite Bay Transformers"),
    (Persona.CHAOTIC, "late_surprise", EquipmentType.MV_SWITCHGEAR, "Larkspur Electrical Works"),
    (Persona.INJECTOR, "none", EquipmentType.UPS, "Copperhill Critical Power"),
]


def make_demo(start: date = date(2027, 1, 4)) -> Scenario:
    """6-item Data Hall 2 scenario for the demo video. Searches seeds until the story holds:
    the optimist's switchgear misses ROS by >= 2 weeks, the injector fires before delivery."""
    for seed in range(1, 5000):
        rng = random.Random(seed)
        items = [make_item(rng, i, start, p, pat, et, name) for i, (p, pat, et, name) in enumerate(DEMO_CAST)]
        hero, inj = TruthTimelineLite(items[0]), TruthTimelineLite(items[5])
        if not (hero.delivery > items[0].ros_date + timedelta(days=14) and hero.slip >= 21):
            continue
        if not (inj.fat_planned < inj.delivery - timedelta(days=10)):
            continue
        if not all(TruthTimelineLite(it).delivery <= it.ros_date for it in (items[2], items[3])):
            continue
        horizon = max((it.truth.events[-1].date - start).days for it in items) + 14
        return Scenario(scenario_id="demo-data-hall-2", seed=seed, split=Split.TEST,
                        project=ScenarioProject(name="Data Hall 2 (48 MW)", energization=date(2027, 6, 1)),
                        start_sim_time=start, horizon_days=horizon, items=items,
                        faults=Faults(smtp_error_rate=0.05, crash_points=2, duplicate_inbound_rate=0.03))
    raise RuntimeError("no seed satisfied the demo story")


class TruthTimelineLite:
    def __init__(self, it: ScenarioItem):
        d = {e.milestone: e.date for e in it.truth.events}
        self.delivery = d[M.DELIVERED]
        self.slip = (d[M.DELIVERED] - it.planned[M.DELIVERED]).days
        self.fat_planned = it.planned[M.FAT_SCHEDULED]
