"""Chaos invariant checker run after every chaos scenario.

Owner: Subhash | PRD: 11.5
"""
from __future__ import annotations


def check_no_duplicate_effects():
    raise NotImplementedError

def check_irreversible_have_valid_approval():
    raise NotImplementedError

def check_no_lost_wakes():
    raise NotImplementedError

def check_replay_equals_state():
    raise NotImplementedError
