"""State-bound approvals. Recompute state_hash at execution; mismatch -> ApprovalInvalidated.

Owner: Subhash | PRD: 11.4
"""
from __future__ import annotations


def request(action, state_hash, expires_at):
    raise NotImplementedError

def decide(approval_id, decision, note=None):
    raise NotImplementedError

def validate_before_execute(approval_id, current_state_hash) -> bool:
    raise NotImplementedError
