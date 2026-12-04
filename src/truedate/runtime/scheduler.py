"""Durable wake-ups on the sim clock. WakeScheduled without WokeUp = re-arm on boot.

Owner: Subhash | PRD: 8.1, 11.3
"""
from __future__ import annotations


def schedule_wake(stream: str, at_sim_time):
    raise NotImplementedError

def due_wakes(now_sim_time):
    raise NotImplementedError
