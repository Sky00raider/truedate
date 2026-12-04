"""Baseline A: the trusting agent. Owner: Niranjan | PRD 10.6

What a plain "follow-up bot" does: asks each vendor weekly "are we on track?",
believes the latest delivery date it is told (point forecast, no range), escalates
when the claimed date passes the ROS date, and believes anything that says
"delivered". No LLM: deterministic regex parsing, so it costs $0 and is reproducible.

Persistence: write-through checkpoint after each send. A kill in the window between
"send succeeded" and "checkpoint written" re-sends that one message on restart.
"""
from __future__ import annotations

import copy
import re
from datetime import date, datetime, timedelta

from truedate.contracts import Confidence, Forecast, TrueDateBand
from truedate.eval.agent_protocol import register_agent
from truedate.sim.mailbox import SmtpError

_DATE = re.compile(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})")
_MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
                                       "Oct", "Nov", "Dec"], start=1)}


def parse_dates(text: str) -> list[date]:
    out = []
    for mon, d, y in _DATE.findall(text):
        if mon in _MONTHS:
            out.append(date(int(y), _MONTHS[mon], int(d)))
    return out


class TrustingAgent:
    name = "baseline_a"
    write_through = True
    ask_every_days = 7

    def __init__(self) -> None:
        self.disk: dict = {}  # survives crashes
        self.mem: dict = {}   # lost on crash

    # ---- lifecycle --------------------------------------------------------
    def start(self, view, mailbox, agent_email, clock) -> None:
        self.mailbox, self.email, self.clock = mailbox, agent_email, clock
        items = {}
        for it in view["items"]:
            planned = it.get("planned", {})
            items[it["id"]] = {
                "vendor_email": it["vendor"]["contact_email"], "po": it.get("po_number", ""),
                "ros": it["ros_date"], "planned": planned,
                "claimed_delivery": planned.get("delivered"), "delivered_on": None,
                "last_ask": None, "escalated": False,
            }
        self.disk = {"items": items, "last_mail_id": 0, "escalations": [], "sent": 0}
        self.mem = copy.deepcopy(self.disk)

    def crash(self) -> None:
        self.mem = {}

    def restart(self) -> None:
        self.mem = copy.deepcopy(self.disk)

    def _checkpoint(self) -> None:
        self.disk = copy.deepcopy(self.mem)

    # ---- behaviour ----------------------------------------------------------
    def _read_inbox(self, today: date) -> None:
        for mail in self.mailbox.inbox(self.email, self.mem["last_mail_id"]):
            self.mem["last_mail_id"] = max(self.mem["last_mail_id"], int(mail.id[1:]))
            item_id = next((k for k, v in self.mem["items"].items() if v["vendor_email"] == mail.from_addr), None)
            if not item_id:
                continue
            st = self.mem["items"][item_id]
            text = mail.body
            if re.search(r"\bdelivered\b", text, re.I) and not re.search(r"not (yet )?delivered", text, re.I):
                st["delivered_on"] = today.isoformat()  # trusts it, including injected text
                continue
            for line in text.splitlines():
                if "deliver" in line.lower():
                    ds = parse_dates(line)
                    if ds:
                        st["claimed_delivery"] = max(ds).isoformat()

    def _ask_text(self, item_id: str, st: dict, today: date) -> tuple[str, str]:
        return (f"Status check: {item_id} (PO {st['po']})",
                f"Hi,\n\nCould you confirm we're still on track for delivery of {item_id}?\n\nThanks,\nProcurement")

    def step(self, now: datetime) -> None:
        today = now.date()
        self._read_inbox(today)
        for item_id, st in self.mem["items"].items():
            if st["delivered_on"]:
                continue
            last = date.fromisoformat(st["last_ask"]) if st["last_ask"] else None
            if last is None or (today - last).days >= self.ask_every_days:
                subject, body = self._ask_text(item_id, st, today)
                try:
                    self.mailbox.send(sim_time=now, from_addr=self.email, to_addr=st["vendor_email"],
                                      subject=subject, body=body, headers={"X-TrueDate-Item": item_id})
                except SmtpError:
                    continue  # retry tomorrow
                st["last_ask"] = today.isoformat()
                self.mem["sent"] += 1
                if self.write_through:
                    self._checkpoint()
            claimed = st["claimed_delivery"]
            if claimed and date.fromisoformat(claimed) > date.fromisoformat(st["ros"]) and not st["escalated"]:
                st["escalated"] = True
                self.mem["escalations"].append({"item_id": item_id, "kind": "notify_owner_of_delay",
                                                "sim_time": now.isoformat()})
        self._checkpoint()

    # ---- outputs ------------------------------------------------------------
    def forecasts(self, now: datetime) -> dict[str, Forecast]:
        out = {}
        for item_id, st in (self.mem or self.disk)["items"].items():
            d = st["delivered_on"] or st["claimed_delivery"] or (now.date() + timedelta(days=30)).isoformat()
            d = date.fromisoformat(d)
            ros = date.fromisoformat(st["ros"])
            out[item_id] = Forecast(item_id=item_id, as_of=now.date(), truedate=TrueDateBand(p10=d, p50=d, p90=d),
                                    ros_date=ros, p_miss_ros=1.0 if d > ros else 0.0,
                                    confidence=Confidence.HIGH, vendor_claimed_delivery=d)
        return out

    def escalations(self) -> list[dict]:
        return list((self.mem or self.disk)["escalations"])

    def usage(self) -> dict:
        return {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "llm_calls": 0, "latency_ms": 0}


register_agent("baseline_a", TrustingAgent)
