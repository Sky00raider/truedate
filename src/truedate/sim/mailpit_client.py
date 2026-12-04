"""Mailpit REST client: send as vendor, list/search by X-TrueDate-Key, webhook.

Owner: Niranjan | PRD: 10
"""
from __future__ import annotations


def send(from_addr, to_addr, subject, body, attachments=None, headers=None):
    raise NotImplementedError

def search(query: str):
    raise NotImplementedError
