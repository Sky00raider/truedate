"""Append-only SQLite (WAL) event store. UNIQUE(stream, seq).

Owner: Subhash | PRD: 11.1
"""
from __future__ import annotations


def append(event):  # -> Event with seq
    raise NotImplementedError

def read_stream(stream: str, after_seq: int = 0):
    raise NotImplementedError

def read_all(after_seq: int = 0):
    raise NotImplementedError
