"""Baseline B: our policy + checkpoint resume, no outbox/idempotency.

Owner: Niranjan | PRD: 10.6
"""
from __future__ import annotations


def step(state):
    raise NotImplementedError
