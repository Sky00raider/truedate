"""Mailbox abstraction: the only channel between agent and vendors.

Owner: Niranjan | PRD: 10, 11.2

Two implementations with the same interface:
- InMemoryMailbox: deterministic, used by tests and the benchmark (fast, no Docker)
- MailpitMailbox (sim/mailpit_client.py): real SMTP + REST, used in the demo

Headers the agent SHOULD set on outbound mail:
- X-TrueDate-Key:    idempotency key (PRD 11.2). Used for dedup + reconciliation
- X-TrueDate-Item:   item id, e.g. SWGR-2A
- X-TrueDate-Ask:    milestone type being asked about, e.g. fat_scheduled (optional)
Vendor bots fall back to keyword parsing if X-TrueDate-Ask is missing.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Protocol


class SmtpError(Exception):
    """Raised when the (simulated) SMTP server rejects a send. Agent must retry."""


@dataclass
class Attachment:
    filename: str
    content_type: str
    data: bytes


@dataclass
class Mail:
    id: str
    sim_time: datetime
    from_addr: str
    to_addr: str
    subject: str
    body: str
    headers: dict[str, str] = field(default_factory=dict)
    attachments: list[Attachment] = field(default_factory=list)
    in_reply_to: Optional[str] = None
    seq: int = 0  # monotonically increasing arrival order; use this (not id) for "since" cursors

    @property
    def key(self) -> Optional[str]:
        return self.headers.get("X-TrueDate-Key")

    @property
    def item(self) -> Optional[str]:
        return self.headers.get("X-TrueDate-Item")


class Mailbox(Protocol):
    def send(self, *, sim_time: datetime, from_addr: str, to_addr: str, subject: str,
             body: str, headers: dict[str, str] | None = None,
             attachments: list[Attachment] | None = None,
             in_reply_to: str | None = None) -> Mail: ...

    def inbox(self, address: str, since_seq: int = 0) -> list[Mail]: ...

    def find_by_key(self, key: str) -> list[Mail]: ...

    def all(self) -> list[Mail]: ...


class InMemoryMailbox:
    """Deterministic mailbox. `fail_next_sends` lets the fault injector simulate SMTP errors."""

    def __init__(self) -> None:
        self._mails: list[Mail] = []
        self._ids = itertools.count(1)
        self.fail_next_sends = 0
        self.send_attempts = 0
        self.failed_sends = 0

    def send(self, *, sim_time, from_addr, to_addr, subject, body, headers=None,
             attachments=None, in_reply_to=None) -> Mail:
        self.send_attempts += 1
        if self.fail_next_sends > 0:
            self.fail_next_sends -= 1
            self.failed_sends += 1
            raise SmtpError("451 4.3.0 simulated temporary failure")
        n = next(self._ids)
        mail = Mail(
            id=f"m{n}", sim_time=sim_time, from_addr=from_addr, to_addr=to_addr,
            subject=subject, body=body, headers=dict(headers or {}),
            attachments=list(attachments or []), in_reply_to=in_reply_to, seq=n,
        )
        self._mails.append(mail)
        return mail

    def deliver_duplicate(self, mail: Mail) -> Mail:
        """Fault: the same inbound message is delivered twice (new id, same content)."""
        n = next(self._ids)
        dup = Mail(
            id=f"m{n}", seq=n, sim_time=mail.sim_time, from_addr=mail.from_addr,
            to_addr=mail.to_addr, subject=mail.subject, body=mail.body,
            headers={**mail.headers, "X-Sim-Duplicate-Of": mail.id},
            attachments=list(mail.attachments), in_reply_to=mail.in_reply_to,
        )
        self._mails.append(dup)
        return dup

    def inbox(self, address: str, since_seq: int = 0) -> list[Mail]:
        return [m for m in self._mails if m.to_addr == address and m.seq > since_seq]

    def find_by_key(self, key: str) -> list[Mail]:
        return [m for m in self._mails if m.key == key]

    def all(self) -> list[Mail]:
        return list(self._mails)
