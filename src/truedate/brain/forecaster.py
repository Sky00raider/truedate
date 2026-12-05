"""TrueDate forecaster. Owner: Rohan (taken over) | PRD 9

Monte Carlo over the remaining milestone chain, conditioned on the ledger:
- PROVEN milestones are fixed
- vendor says DONE but no proof: probably happened (trust depends on track record)
- vendor explicitly says NOT DONE YET after the planned date: confirmed overdue,
  completion = later of (today, their new date) + creep that grows with lateness
- SILENT and overdue: weaker evidence of delay
- remaining gaps follow the PO plan's gaps with lognormal noise
- the vendor's own (bias-corrected) delivery date is a floor: we never forecast
  earlier than a vendor says, unless its track record shows it pads dates
Then split-conformal scaling of the band (brain/calibration.json) so P10 to P90
covers ~80% on held-out runs.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from truedate.contracts import MILESTONE_ORDER, Confidence, Driver, Forecast, MilestoneType, SourceRef, TrueDateBand

from .state import ItemState, VendorTrack

M = MilestoneType
N_SAMPLES = 2000
GAP_SIGMA = 0.18
CALIB_PATH = Path(__file__).parent / "calibration.json"
_CALIB: dict | None = None


def calibration() -> dict:
    global _CALIB
    if _CALIB is None:
        import os
        off = os.getenv("TRUEDATE_CALIBRATION") == "off"
        _CALIB = json.loads(CALIB_PATH.read_text()) if (CALIB_PATH.exists() and not off) else {"scale": 1.0}
    return _CALIB


def calibrated_pmiss(p: float) -> float:
    pts = calibration().get("pmiss_map")
    if not pts:
        return p
    xs, ys = [a for a, _ in pts], [b for _, b in pts]
    return float(np.interp(p, xs, ys))


def set_calibration(c: dict | None) -> None:
    global _CALIB
    _CALIB = c


def _rng(st: ItemState, today: date, salt: str = "") -> np.random.Generator:
    h = hashlib.sha256(f"{st.item_id}|{today}|{salt}".encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


def _ord(d: date) -> int:
    return d.toordinal()


# Prior on total slip (days) before any evidence: most items land near plan, some slip.
# Assumption, documented in priors.yaml; tuned on the TRAIN split only.
P_SLIP, SLIP_MEDIAN, SLIP_SIGMA, ONTIME_SD = 0.35, 16.0, 0.6, 3.0  # tuned on TRAIN for P50 error; probabilities recalibrated on CALIB


def simulate(st: ItemState, track: VendorTrack, today: date, n: int = N_SAMPLES, salt: str = "") -> tuple[np.ndarray, dict]:
    """Slip model: delivery = planned delivery + S. Evidence moves S; nothing compounds.
    Returns (delivery ordinals [n], info for drivers)."""
    rng = _rng(st, today, salt)
    info: dict = {"overdue": [], "soft_done": [], "claim_floor": None, "bias": 0.0, "observed_slip": None}
    t0 = _ord(today)
    planned = st.planned_chain()
    plan_del = planned[M.DELIVERED] or today
    first_plan = planned[MILESTONE_ORDER[0]] or today
    total_span = max(1.0, float((plan_del - first_plan).days))
    since = st.tracking_since or today
    trust = float(np.clip(0.75 - 0.01 * max(0.0, track.bias()), 0.4, 0.9))

    # 1. prior, scaled by how much of the job is still ahead of the last known point
    def fresh(frac: float) -> np.ndarray:
        slips = rng.random(n) < P_SLIP
        big = rng.lognormal(np.log(SLIP_MEDIAN), SLIP_SIGMA, n)
        return np.where(slips, big, rng.normal(0, ONTIME_SD, n)) * max(frac, 0.05)

    # 2. last observed point: proven milestone with a date, or a vendor 'done' claim (soft)
    S = fresh(1.0)
    anchor_m = None
    for m in MILESTONE_ORDER:
        ms = st.milestones[m]
        if ms.proven and ms.proven_date and planned[m]:
            anchor_m = m
    if anchor_m:
        obs = float((st.milestones[anchor_m].proven_date - planned[anchor_m]).days)
        frac = float((plan_del - planned[anchor_m]).days) / total_span
        S = obs + fresh(frac)
        info["observed_slip"] = (anchor_m.value, obs)
    start = MILESTONE_ORDER.index(anchor_m) + 1 if anchor_m else 0

    # 3. walk pending milestones whose plan date has passed
    for m in MILESTONE_ORDER[start:]:
        ms = st.milestones[m]
        pm = planned[m]
        if pm is None or m == M.DELIVERED:
            continue
        idx = MILESTONE_ORDER.index(m)
        frac = float((plan_del - pm).days) / total_span
        moved_on = any(st.milestones[x].claimed_on and ms.claimed_on and st.milestones[x].claimed_on > ms.claimed_on
                       for x in MILESTONE_ORDER[idx + 1:])
        confirmed = bool(ms.claimed and ms.claimed_on and not ms.claim_done and ms.claimed_on >= pm and ms.claimed > pm)
        implied = bool(ms.claimed and ms.claimed < today - timedelta(days=5) and moved_on)
        if ms.proven and not ms.proven_date:
            continue  # implied by a later proof
        if ms.claim_done or implied:
            if ms.claimed and ms.claimed <= today:
                obs = float((ms.claimed - pm).days)
                keep = rng.random(n) < (trust if ms.claim_done else 0.8)
                S = np.where(keep, np.maximum(S, obs + fresh(frac) * 0.5), S)
            if ms.claim_done:
                info["soft_done"].append(m.value)
            continue
        if pm >= today:
            # not due yet: a confirmed later promise still says something
            if confirmed:
                need = float((ms.claimed - pm).days)
                use = rng.random(n) < 0.7
                S = np.where(use, np.maximum(S, need + fresh(frac) * 0.5), S)
                info["overdue"].append((m.value, 0, "promised_late", need))
            break
        if pm < since and not confirmed:
            continue  # due before we started watching, nobody said otherwise: assume done
        overdue = float(t0 - max(_ord(pm), _ord(since)))
        need = float(t0 - _ord(pm))  # slip needed for this to still be pending today
        asked = st.asks.get(m.value, 0) > 0
        if confirmed and ms.claim_hedge >= 0.5:
            # vague "next week or so": it's late, but the new date is soft
            p_late = 0.65
            need = need + 0.4 * max(0.0, float((ms.claimed - today).days))
            creep, kind = 0.2, "vague_new_date"
        elif confirmed:
            p_late = 0.9
            need = max(need, float((ms.claimed - pm).days))
            creep = 0.15 if st.admitted_slip_on else 0.35
            kind = "confirmed"
        elif asked and track.reply_rate() >= 0.6:
            p_late, creep, kind = min(0.8, 0.25 + 0.02 * overdue), 0.25, "asked_no_proof"
        else:
            p_late, creep, kind = min(0.3, 0.08 + 0.004 * overdue), 0.15, "silent"
        late = rng.random(n) < p_late
        extra = rng.exponential(max(2.0, creep * max(overdue, 1.0)), n)
        S = np.where(late, np.maximum(S, need + extra), S)
        info["overdue"].append((m.value, int(overdue), kind, float(np.mean(np.where(late, need + extra, 0)))))
        break  # the earliest overdue pending milestone carries the evidence

    cur = _ord(plan_del) + S

    # 4. the vendor's own delivery date (bias-corrected) as a floor, if evidence supports it
    claim = st.latest_delivery_claim()
    if claim:
        bias = float(np.clip(track.bias(), -25, 40))
        info["bias"] = bias
        floor = _ord(claim.date) + (bias if bias < -3 else 0.0)
        if st.admitted_delivery:
            adj = bias if bias < -3 else 0.25 * max(0.0, bias)
            floor = max(floor, _ord(st.admitted_delivery) + adj)
        info["claim_floor"] = date.fromordinal(int(floor))
        if floor > _ord(plan_del) + 3 and not _evidence_of_lateness(st, today):
            weight = 0.3
            info["unsupported_slip_claim"] = True
        else:
            weight = 1.0
        use = rng.random(n) < weight
        cur = np.where(use, np.maximum(cur, floor + rng.normal(0, 2, n)), cur)
    return np.maximum(cur, t0), info


def _evidence_of_lateness(st: ItemState, today: date) -> bool:
    for m in MILESTONE_ORDER:
        ms = st.milestones[m]
        if ms.proven and ms.proven_date and ms.planned and (ms.proven_date - ms.planned).days > 3:
            return True
        if (not ms.proven and not ms.claim_done and ms.planned and ms.planned < today - timedelta(days=3)
                and ms.claimed and ms.claimed > ms.planned and ms.claimed_on and ms.claimed_on >= ms.planned
                and (st.tracking_since is None or ms.planned >= st.tracking_since)):
            return True
    return False


def forecast(st: ItemState, track: VendorTrack, today: date) -> Forecast:
    if st.delivered_on:
        d = st.delivered_on
        return Forecast(item_id=st.item_id, as_of=today, truedate=TrueDateBand(p10=d, p50=d, p90=d), ros_date=st.ros,
                        p_miss_ros=1.0 if d > st.ros else 0.0, confidence=Confidence.HIGH,
                        vendor_claimed_delivery=d,
                        drivers=[Driver(signal="delivered_proven", effect_days=0)],
                        sources=[SourceRef(message_id=s.message_id, quote=s.quote[:160], attachment=s.attachment)
                                 for s in st.milestones[M.DELIVERED].sources[-1:]])
    samples, info = simulate(st, track, today)
    q10, q50, q90 = np.percentile(samples, [10, 50, 90])
    s = float(calibration().get("scale", 1.0))
    p10, p90 = q50 - s * (q50 - q10), q50 + s * (q90 - q50)
    floor_t = _ord(today)
    q50 = max(q50, floor_t)
    p10 = min(max(p10, floor_t), q50)
    p90 = max(p90, q50)
    to_d = lambda x: date.fromordinal(int(round(x)))  # noqa: E731
    p_miss = calibrated_pmiss(float(np.mean(samples > _ord(st.ros))))
    width = (p90 - p10)
    conf = Confidence.HIGH if width <= 10 else Confidence.MEDIUM if width <= 28 else Confidence.LOW
    recent_flag = any(date.fromisoformat(f["on"]) >= today - timedelta(days=7) for f in st.security_flags)
    plan_del = st.milestones[M.DELIVERED].planned
    drivers = []
    if plan_del:
        drivers.append(Driver(signal="estimated_slip_vs_plan", effect_days=float((to_d(q50) - plan_del).days)))
    drivers += [Driver(signal=f"{m}_overdue_{d}d_{kind}", effect_days=round(eff, 1))
                for m, d, kind, eff in info["overdue"]]
    if info.get("observed_slip") and abs(info["observed_slip"][1]) >= 2:
        drivers.append(Driver(signal=f"observed_slip_at_{info['observed_slip'][0]}", effect_days=info["observed_slip"][1]))
    if info["soft_done"]:
        drivers.append(Driver(signal="claimed_done_without_proof:" + ",".join(info["soft_done"]), effect_days=0))
    if st.admitted_delivery:
        drivers.append(Driver(signal="vendor_admitted_slip", effect_days=float((st.admitted_delivery - plan_del).days)
                              if plan_del else 0.0))
    if abs(info["bias"]) >= 2:
        drivers.append(Driver(signal="vendor_track_record", effect_days=round(info["bias"], 1)))
    if info.get("unsupported_slip_claim"):
        drivers.append(Driver(signal="vendor_slip_claim_not_backed_by_evidence", effect_days=0))
    if st.hedge_ema >= 0.3:
        drivers.append(Driver(signal="hedging_language", effect_days=0))
    if st.unanswered >= 2:
        drivers.append(Driver(signal=f"vendor_silent_{st.unanswered}_asks", effect_days=0))
    srcs = [SourceRef(message_id=x.message_id, quote=x.quote[:160], attachment=x.attachment)
            for m in MILESTONE_ORDER for x in st.milestones[m].sources[-1:]][-3:]
    claim = st.latest_delivery_claim()
    return Forecast(item_id=st.item_id, as_of=today, vendor_claimed_delivery=claim.date if claim else None,
                    truedate=TrueDateBand(p10=to_d(p10), p50=to_d(q50), p90=to_d(max(p90, q50))),
                    ros_date=st.ros, p_miss_ros=round(p_miss, 3), confidence=conf,
                    needs_human=conf == Confidence.LOW or recent_flag, drivers=drivers, sources=srcs,
                    model_version=f"slip-v2-s{s:.2f}")


def band_width(st: ItemState, track: VendorTrack, today: date, n: int = 400, salt: str = "") -> float:
    s, _ = simulate(st, track, today, n=n, salt=salt)
    q10, q90 = np.percentile(s, [10, 90])
    return float(q90 - q10)
