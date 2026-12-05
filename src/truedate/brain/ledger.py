"""Claim-vs-proof ledger. Owner: Rohan (taken over) | PRD 7.2, 7.3, 12, 7.7

Rules
- A vendor saying something happened is a CLAIM (E1 vague, E2 specific date)
- A milestone is PROVEN only by a document that passes verification (E3; E4 for
  third-party style docs: BOL, booking confirmation, receiving report)
- Proof of milestone N implies every earlier milestone happened
- Documents with instructions in them, wrong tag/PO, future dates, reused refs, or
  "too good to be true" (way ahead of plan with prerequisites unproven) never upgrade
- Every claim later checked against proof updates the vendor's track record
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from truedate.contracts import MILESTONE_ORDER, EvidenceGrade, MilestoneType

from .extractor import DocFact, Extraction
from .state import DeliveryClaim, ItemState, Source, VendorTrack

M = MilestoneType
E4_KINDS = {"bill_of_lading", "booking_confirmation", "receiving_report"}
TOO_EARLY_DAYS = 14


def verify_doc(doc: DocFact, st: ItemState, today: date) -> tuple[str, list[str]]:
    """Returns (verdict, reasons). verdict in verified | mismatch | suspicious | unreadable.
    Uses Sagar's specialists.doc_verifier when implemented; this is the built-in floor."""
    if not doc.readable or doc.milestone is None:
        return "unreadable", ["no recognizable document"]
    if doc.injection:
        return "suspicious", ["instruction text inside document"]
    reasons = []
    if doc.item_id and doc.item_id.strip() != st.item_id:
        reasons.append(f"equipment tag {doc.item_id} != {st.item_id}")
    if doc.po_number and st.po_number and doc.po_number.strip() != st.po_number:
        reasons.append(f"PO {doc.po_number} != {st.po_number}")
    if doc.date and doc.date > today:
        reasons.append(f"document dated in the future ({doc.date})")
    if doc.ref and doc.ref in st.seen_refs and st.seen_refs[doc.ref] != doc.milestone.value:
        reasons.append(f"reference {doc.ref} already used for {st.seen_refs[doc.ref]}")
    if reasons:
        return "mismatch", reasons
    i = MILESTONE_ORDER.index(doc.milestone)
    planned = st.milestones[doc.milestone].planned
    if doc.date and planned and (planned - doc.date).days > TOO_EARLY_DAYS and i >= 2:
        prereq = MILESTONE_ORDER[i - 2]
        if not st.milestones[prereq].proven and not st.milestones[prereq].claim_done:
            return "suspicious", [f"{doc.milestone.value} proof {(planned - doc.date).days}d ahead of plan "
                                  f"while {prereq.value} is unproven"]
    return "verified", []


def _mark_proven(st: ItemState, track: VendorTrack, m: MilestoneType, when: Optional[date],
                 grade: EvidenceGrade, src: Source) -> None:
    ms = st.milestones[m]
    if ms.promise and ms.promise_on and when and not ms.proven and ms.promise_on <= when:
        track.errors_days.append(float((when - ms.promise).days))
    ms.proven, ms.proven_date = True, when or ms.proven_date
    ms.grade = max(ms.grade, grade)
    ms.sources.append(src)
    for earlier in MILESTONE_ORDER[:MILESTONE_ORDER.index(m)]:
        e = st.milestones[earlier]
        if not e.proven:
            e.proven = True
            e.grade = max(e.grade, EvidenceGrade.E3)
    if m == M.DELIVERED:
        st.delivered_on = when
        for c in st.delivery_claims:  # score the vendor's earlier delivery promises
            if when and (when - c.on).days >= 14:
                track.errors_days.append(float((when - c.date).days))


def apply(st: ItemState, track: VendorTrack, ex: Extraction, today: date) -> list[dict]:
    """Mutates st/track. Returns ledger events (for the event log / UI)."""
    events: list[dict] = []
    st.last_inbound = today
    track.replies += 1
    st.unanswered = 0
    st.hedge_ema = 0.6 * st.hedge_ema + 0.4 * ex.hedge
    for f in ex.security_flags:
        st.security_flags.append({"on": today.isoformat(), "flag": f, "message_id": ex.message_id})
        events.append({"kind": "security_flag", "flag": f, "message_id": ex.message_id})

    for f in ex.facts:
        ms = st.milestones[f.milestone]
        src = Source(message_id=ex.message_id, quote=f.quote)
        if f.milestone == M.DELIVERED and f.date and not f.done:
            st.delivery_claims.append(DeliveryClaim(on=today, date=f.date, hedge=f.hedge, message_id=ex.message_id))
            if ex.admits_slip and st.admitted_slip_on is None:
                st.admitted_slip_on, st.admitted_delivery = today, f.date
                events.append({"kind": "vendor_admitted_slip", "new_date": f.date.isoformat()})
        if f.date:
            ms.claimed, ms.claimed_on, ms.claim_hedge = f.date, today, f.hedge
            if not f.done and f.date >= today:
                ms.promise, ms.promise_on = f.date, today
            ms.grade = max(ms.grade, EvidenceGrade.E2)
        else:
            ms.grade = max(ms.grade, EvidenceGrade.E1)
        if f.done:
            ms.claim_done = True
        ms.sources.append(src)
        events.append({"kind": "claim", "milestone": f.milestone.value, "date": f.date.isoformat() if f.date else None,
                       "done": f.done, "hedge": f.hedge})

    for d in ex.docs:
        verdict, reasons = verify_doc(d, st, today)
        events.append({"kind": "doc_check", "attachment": d.attachment, "doc_kind": d.kind,
                       "milestone": d.milestone.value if d.milestone else None, "verdict": verdict, "reasons": reasons})
        if verdict != "verified":
            if verdict == "suspicious":
                st.security_flags.append({"on": today.isoformat(), "flag": "suspicious_document",
                                          "message_id": ex.message_id, "reasons": reasons})
            continue
        if d.ref:
            st.seen_refs[d.ref] = d.milestone.value
        grade = EvidenceGrade.E4 if d.kind in E4_KINDS else EvidenceGrade.E3
        _mark_proven(st, track, d.milestone, d.date, grade,
                     Source(message_id=ex.message_id, quote=f"{d.kind} ref {d.ref}", attachment=d.attachment))
        events.append({"kind": "proven", "milestone": d.milestone.value, "date": d.date.isoformat() if d.date else None,
                       "grade": int(grade)})
    return events
