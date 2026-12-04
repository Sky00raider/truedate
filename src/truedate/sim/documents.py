"""reportlab PDFs: FAT invite, FAT report, booking confirmation, BOL, packing list.

Owner: Niranjan | PRD: 10.3
"""
from __future__ import annotations


def make_document(kind: str, fields: dict, truthful: bool = True) -> bytes:
    raise NotImplementedError
