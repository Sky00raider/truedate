"""Sim clock with time-warp and clock jumps.

Owner: Niranjan | PRD: 10
"""
from __future__ import annotations


def now():
    raise NotImplementedError

def advance(days: float):
    raise NotImplementedError
