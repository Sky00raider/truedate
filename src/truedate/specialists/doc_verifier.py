"""Document Verifier specialist: PDF forensics vs PO and claim.

Owner: Sagar | PRD: 7.7, 17 (Sagar A)

Called by the ledger (Rohan) for every vendor attachment. Log each call as a
SpecialistCalled event. Labelled test docs: truedate.sim.documents.make_document
(returns ground-truth fields + truthful flag; injector PDFs carry hidden text).
"""
from __future__ import annotations

from datetime import date

from truedate.contracts import DocCheckResult, Item, MilestoneType


def verify(*, message_id: str, filename: str, data: bytes, item: Item,
           claimed_milestone: MilestoneType | None, sim_today: date,
           seen_refs: dict[str, tuple[str, str]] | None = None) -> DocCheckResult:
    """seen_refs: ref -> (item_id, kind) from earlier documents, for the reuse check."""
    raise NotImplementedError
