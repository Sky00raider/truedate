"""Closed action set + hard rules + escalation ladder. Policy LLM sees typed state only, never raw vendor text.

Owner: Rohan | PRD: 8.2, 8.3
"""
from __future__ import annotations


def decide(state):  # -> list[Action]
    raise NotImplementedError
