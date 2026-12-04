"""Baseline B: checkpointed agent without an idempotent outbox. Owner: Niranjan | PRD 10.6

Smarter asks than A (asks for the NEXT planned milestone and requests the document),
but still trusts vendor dates, and only checkpoints at the END of each step,
like a graph-checkpoint framework. A kill mid-step replays the whole step on
restart and re-sends everything already sent that step. This isolates the value
of TrueDate's outbox + reconciliation.
"""
from __future__ import annotations

from datetime import date

from truedate.eval.agent_protocol import register_agent

from .trusting import TrustingAgent

ORDER = ["submittal_approved", "production_slot_confirmed", "long_lead_components_received",
         "fabrication_started", "fabrication_complete", "fat_scheduled", "fat_passed",
         "release_for_shipment", "freight_booked", "shipped", "delivered"]

ASK = {
    "fat_scheduled": "Please confirm the FAT witness date and send the invite with the slot reference.",
    "fat_passed": "Please send the signed FAT report.",
    "freight_booked": "Please send the freight booking confirmation with the carrier reference.",
    "shipped": "Please send the bill of lading.",
}


class CheckpointedAgent(TrustingAgent):
    name = "baseline_b"
    write_through = False
    ask_every_days = 5

    def _ask_text(self, item_id: str, st: dict, today: date) -> tuple[str, str]:
        nxt = next((m for m in ORDER if m in st["planned"] and date.fromisoformat(st["planned"][m]) >= today),
                   "delivered")
        ask = ASK.get(nxt, f"Please confirm the {nxt.replace('_', ' ')} date and send supporting documents.")
        return (f"{item_id} (PO {st['po']}): {nxt.replace('_', ' ')}",
                f"Hi,\n\n{ask}\nAlso confirm the delivery date for {item_id}.\n\nThanks,\nProcurement")


register_agent("baseline_b", CheckpointedAgent)
