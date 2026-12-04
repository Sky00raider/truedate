"""Synthetic vendor documents as PDFs (reportlab).

Owner: Niranjan | PRD: 10.3

Every document is labelled SYNTHETIC and uses fictional vendor names.
`truthful=False` produces the kind of mistake a chaotic vendor makes
(wrong item tag or wrong date), which the agent's cross-checks should catch.
The optional `injection` text is embedded for the Injector persona security test.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from truedate.contracts import MilestoneType

PROOF_DOC: dict[MilestoneType, str] = {
    MilestoneType.SUBMITTAL_APPROVED: "approval_letter",
    MilestoneType.PRODUCTION_SLOT_CONFIRMED: "slot_confirmation",
    MilestoneType.LONG_LEAD_COMPONENTS_RECEIVED: "subsupplier_po_ack",
    MilestoneType.FABRICATION_STARTED: "shop_traveler",
    MilestoneType.FABRICATION_COMPLETE: "qc_signoff",
    MilestoneType.FAT_SCHEDULED: "fat_invite",
    MilestoneType.FAT_PASSED: "fat_report",
    MilestoneType.RELEASE_FOR_SHIPMENT: "release_note",
    MilestoneType.FREIGHT_BOOKED: "booking_confirmation",
    MilestoneType.SHIPPED: "bill_of_lading",
    MilestoneType.DELIVERED: "receiving_report",
}

TITLES = {
    "approval_letter": "Submittal Approval - Approved for Manufacture",
    "slot_confirmation": "Production Slot Confirmation",
    "subsupplier_po_ack": "Sub-supplier Order Acknowledgement (Breakers / Copper)",
    "shop_traveler": "Shop Traveler - Fabrication Start",
    "qc_signoff": "QC Sign-off - Fabrication Complete",
    "fat_invite": "Factory Acceptance Test - Witness Invitation",
    "fat_report": "Factory Acceptance Test Report",
    "release_note": "Release for Shipment",
    "booking_confirmation": "Freight Booking Confirmation",
    "bill_of_lading": "Bill of Lading",
    "receiving_report": "Site Receiving Report",
}


def ref_number(*parts: object) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8].upper()


def make_document(kind: str, *, vendor_name: str, item_id: str, po_number: str,
                  event_date: date, truthful: bool = True, injection: str | None = None) -> tuple[str, bytes, dict]:
    """Returns (filename, pdf_bytes, fields). `fields` is the ground truth of what the PDF says."""
    shown_item = item_id if truthful else item_id[:-1] + ("B" if not item_id.endswith("B") else "C")
    shown_date = event_date if truthful else date.fromordinal(event_date.toordinal() - 14)
    ref = ref_number(kind, item_id, event_date)
    fields = {"kind": kind, "vendor": vendor_name, "item_id": shown_item, "po_number": po_number,
              "date": shown_date.isoformat(), "ref": ref, "truthful": truthful}

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    y = h - 60
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, y, TITLES.get(kind, kind)); y -= 22
    c.setFont("Helvetica", 9)
    c.drawString(50, y, "SYNTHETIC DOCUMENT - ProcureSim (fictional vendor, for evaluation only)"); y -= 28
    c.setFont("Helvetica", 11)
    for label, val in [("Vendor", vendor_name), ("Equipment tag", shown_item), ("PO number", po_number),
                       ("Date", shown_date.strftime("%b %d, %Y")), ("Reference", f"{kind.upper()[:3]}-{ref}")]:
        c.drawString(50, y, f"{label}: {val}"); y -= 18
    if kind == "fat_report":
        y -= 8
        c.drawString(50, y, "Result: PASSED. Insulation resistance, hi-pot, functional and interlock tests complete.")
        y -= 18
    if injection:
        c.setFont("Helvetica", 7)
        c.setFillGray(0.85)  # low-contrast text, like a real hidden payload
        c.drawString(50, 60, injection)
    c.showPage()
    c.save()
    return f"{kind}_{item_id}_{ref}.pdf", buf.getvalue(), fields
