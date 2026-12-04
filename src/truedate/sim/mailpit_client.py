"""Mailpit-backed mailbox for the live demo. Same interface as InMemoryMailbox.

Owner: Niranjan | PRD: 10

Mailpit: SMTP on 1025, web UI + REST API on 8025.
- Send: SMTP (keeps real headers like X-TrueDate-Key)
- Read: GET /api/v1/messages, GET /api/v1/message/{ID}, GET /api/v1/message/{ID}/headers
- Search: GET /api/v1/search?query=...

NOTE (verify on laptop): we look up messages by X-TrueDate-Key by setting
Message-ID = <key@truedate.local> and searching `message-id:`. If that search
filter doesn't behave, fall back to scanning recent messages' headers.
"""
from __future__ import annotations

import smtplib
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid

import httpx

from .mailbox import Attachment, Mail, SmtpError

# Mailpit (Go) canonicalizes header names: X-TrueDate-Key -> X-Truedate-Key
_CANON = {h.lower(): h for h in ["X-TrueDate-Key", "X-TrueDate-Item", "X-TrueDate-Ask", "X-Sim-Time",
                                  "X-Sim-Vendor", "X-Sim-Reason", "X-Sim-Duplicate-Of", "X-Sim-Injection-Kind"]}


class MailpitMailbox:
    def __init__(self, smtp_host: str = "localhost", smtp_port: int = 1025,
                 api: str = "http://localhost:8025") -> None:
        self.smtp_host, self.smtp_port, self.api = smtp_host, smtp_port, api.rstrip("/")
        self._http = httpx.Client(timeout=10)
        self._seen: dict[str, Mail] = {}
        self._seq: dict[str, int] = {}

    # ---- send -------------------------------------------------------------
    def send(self, *, sim_time: datetime, from_addr, to_addr, subject, body, headers=None,
             attachments=None, in_reply_to=None) -> Mail:
        headers = dict(headers or {})
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = from_addr, to_addr, subject
        key = headers.get("X-TrueDate-Key")
        msg["Message-ID"] = f"<{key}@truedate.local>" if key else make_msgid(domain="truedate.local")
        msg["X-Sim-Time"] = sim_time.isoformat()
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        for k, v in headers.items():
            msg[k] = v
        msg.set_content(body)
        for a in attachments or []:
            maintype, _, subtype = a.content_type.partition("/")
            msg.add_attachment(a.data, maintype=maintype, subtype=subtype, filename=a.filename)
        try:
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as s:
                s.send_message(msg)
        except (smtplib.SMTPException, OSError) as e:  # Mailpit chaos mode lands here
            raise SmtpError(str(e)) from e
        return Mail(id=msg["Message-ID"], sim_time=sim_time, from_addr=from_addr, to_addr=to_addr,
                    subject=subject, body=body, headers=headers,
                    attachments=list(attachments or []), in_reply_to=in_reply_to)

    # ---- read -------------------------------------------------------------
    def _summaries(self, query: str | None = None, limit: int = 500) -> list[dict]:
        if query:
            r = self._http.get(f"{self.api}/api/v1/search", params={"query": query, "limit": limit})
        else:
            r = self._http.get(f"{self.api}/api/v1/messages", params={"limit": limit})
        r.raise_for_status()
        return r.json().get("messages", [])

    def _full(self, mid: str) -> Mail:
        if mid in self._seen:
            return self._seen[mid]
        m = self._http.get(f"{self.api}/api/v1/message/{mid}").json()
        h = self._http.get(f"{self.api}/api/v1/message/{mid}/headers").json()
        hdrs = {_CANON[k.lower()]: v[0] for k, v in h.items() if k.lower() in _CANON}
        atts = []
        for a in m.get("Attachments", []):
            data = self._http.get(f"{self.api}/api/v1/message/{mid}/part/{a['PartID']}").content
            atts.append(Attachment(a["FileName"], a.get("ContentType", "application/octet-stream"), data))
        sim_time = datetime.fromisoformat(hdrs.get("X-Sim-Time", m["Date"]).replace("Z", "+00:00"))
        mail = Mail(id=mid, sim_time=sim_time.replace(tzinfo=None),
                    from_addr=m["From"]["Address"], to_addr=m["To"][0]["Address"],
                    subject=m["Subject"], body=m.get("Text", ""), headers=hdrs, attachments=atts,
                    in_reply_to=(h.get("In-Reply-To") or [None])[0], seq=self._seq.get(mid, 0))
        self._seen[mid] = mail
        return mail

    def _sync_seq(self) -> list[str]:
        """Assign increasing seq numbers in arrival order. Returns ids oldest first."""
        ids = [s["ID"] for s in reversed(self._summaries())]
        for mid in ids:
            if mid not in self._seq:
                self._seq[mid] = len(self._seq) + 1
        return ids

    def inbox(self, address: str, since_seq: int = 0) -> list[Mail]:
        out = []
        for mid in self._sync_seq():
            if self._seq[mid] <= since_seq:
                continue
            mail = self._full(mid)
            if mail.to_addr == address:
                out.append(mail)
        return out

    def find_by_key(self, key: str) -> list[Mail]:
        hits = self._summaries(f'message-id:"{key}@truedate.local"')
        return [self._full(s["ID"]) for s in hits]

    def all(self) -> list[Mail]:
        return [self._full(mid) for mid in self._sync_seq()]

    def clear(self) -> None:
        self._http.delete(f"{self.api}/api/v1/messages").raise_for_status()
        self._seen.clear()
        self._seq.clear()

    # ---- chaos ------------------------------------------------------------
    def set_chaos(self, error_probability: int) -> None:
        """Mailpit chaos (needs MP_ENABLE_CHAOS=true). Probability 0-100 of SMTP errors on accept."""
        body = {"Recipient": {"ErrorCode": 451, "Probability": error_probability}}
        self._http.put(f"{self.api}/api/v1/chaos", json=body).raise_for_status()
