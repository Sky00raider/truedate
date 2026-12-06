"""Document Verifier specialist: PDF forensics vs PO and claim. NOT IMPLEMENTED (planned).

Owner: Sagar | PRD: 7.7, 17 (Sagar A)

The agent does not use this module. Its built-in document checks live in
truedate.brain.ledger.verify_doc (equipment tag, PO number, future dates, reference reuse,
proof far ahead of plan, instruction text), fed by the PDF parsing in truedate.brain.extractor.parse_doc.

This module is the planned stand-alone specialist from PRD 7.7: deeper PDF forensics returning a
DocCheckResult with sources, logged as a SpecialistCalled event. Nothing imports or calls it yet.
Labelled test docs: truedate.sim.documents.make_document (ground-truth fields + truthful flag;
injector PDFs carry hidden text).
"""
from __future__ import annotations

from datetime import date

from truedate.contracts import DocCheckResult, Item, MilestoneType


def verify(*, message_id: str, filename: str, data: bytes, item: Item,
           claimed_milestone: MilestoneType | None, sim_today: date,
           seen_refs: dict[str, tuple[str, str]] | None = None) -> DocCheckResult:
    """seen_refs: ref -> (item_id, kind) from earlier documents, for the reuse check."""
    raise NotImplementedError
