"""Vendor emails that ask for specific proof. Owner: Rohan (taken over) | PRD 8.4

Deterministic templates (benchmark). The live demo can swap in an LLM drafter, but
the ask (which document, which milestone) is always decided by code.
"""
from __future__ import annotations

from typing import Optional

from truedate.contracts import MilestoneType

M = MilestoneType
PROOF_ASK = {
    M.SUBMITTAL_APPROVED: ("submittal approval", "the stamped submittal or approval letter"),
    M.PRODUCTION_SLOT_CONFIRMED: ("production slot", "the production slot confirmation with the week number"),
    M.LONG_LEAD_COMPONENTS_RECEIVED: ("long-lead components (breakers, copper, relays)",
                                      "the sub-supplier order acknowledgement or receiving note"),
    M.FABRICATION_STARTED: ("fabrication start", "the shop traveler showing fabrication start"),
    M.FABRICATION_COMPLETE: ("fabrication completion", "the QC sign-off"),
    M.FAT_SCHEDULED: ("FAT witness date", "the FAT witness invitation with the date and slot reference"),
    M.FAT_PASSED: ("factory acceptance test result", "the signed FAT report"),
    M.RELEASE_FOR_SHIPMENT: ("release for shipment", "the release for shipment note"),
    M.FREIGHT_BOOKED: ("freight booking", "the freight booking confirmation with the carrier reference"),
    M.SHIPPED: ("shipment", "the bill of lading"),
    M.DELIVERED: ("delivery date", "your current delivery date to site"),
}
TONE_OPENERS = {
    1: "Hi,",
    2: "Hi, following up on my earlier note.",
    3: "Hi, this is now urgent: {item} is on the critical path for energization and we haven't been able to confirm it.",
}


def draft(*, item_id: str, po_number: str, milestone: Optional[MilestoneType], tone: int = 1,
          vendor_name: str = "") -> tuple[str, str]:
    m = milestone or M.DELIVERED
    label, proof = PROOF_ASK[m]
    opener = TONE_OPENERS[min(max(tone, 1), 3)].format(item=item_id)
    subject = f"{item_id} (PO {po_number}): {label}" + (" - follow-up" if tone > 1 else "")
    body = (f"{opener}\n\nFor {item_id} (PO {po_number}), could you please confirm the {label} date "
            f"and send {proof}?\n")
    if m != M.DELIVERED:
        body += "Please also confirm the current delivery date to site.\n"
    body += "\nThanks,\nProcurement / Expediting"
    return subject, body
