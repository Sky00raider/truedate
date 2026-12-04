"""Outbox + Effect Gateway. PENDING -> DISPATCHING -> CONFIRMED|FAILED. UNIQUE(idempotency_key). Sends with X-TrueDate-Key header.

Owner: Subhash | PRD: 11.2
"""
from __future__ import annotations


def enqueue(action):
    raise NotImplementedError

def dispatch_pending():
    raise NotImplementedError

def reconcile_dispatching():  # query Mailpit for X-TrueDate-Key, never double-send
    raise NotImplementedError
