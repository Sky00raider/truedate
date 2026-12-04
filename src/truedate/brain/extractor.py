"""QUARANTINED extractor: no tools. Vendor email + attachments -> typed Evidence/Claims with citations + hedge score. Output validated against strict schema.

Owner: Rohan | PRD: 12
"""
from __future__ import annotations


def extract(message, body: str, attachments: list):  # -> (list[Evidence], list[Claim], security_flags)
    raise NotImplementedError
