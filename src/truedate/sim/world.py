"""ProcureSim world loop: one scenario, one agent, day by day.

Owner: Niranjan | PRD: 10

Each sim day:
  1. vendor phase: vendor bots read agent mail, schedule replies, send due replies
     and proactive notices (slip admission, delivery, injection)
  2. agent phase: agent.step(now) under today's faults (SMTP errors, kill -9)
  3. record the agent's forecasts
  4. advance the clock (plus any clock-jump fault)
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from truedate.contracts.scenario import Scenario
from truedate.eval.agent_protocol import AgentAdapter, AgentKilled

from .clock import SimClock
from .faults import FaultInjector
from .mailbox import InMemoryMailbox, Mail, Mailbox
from .vendors import Renderer, ReplyPlan, VendorBot

AGENT_EMAIL = "expediting@truedate.local"


class CrashTrapMailbox:
    """What the agent sees. When armed, raises AgentKilled right after a successful send."""

    def __init__(self, inner: Mailbox):
        self.inner = inner
        self.armed = False
        self.kills = 0

    def send(self, **kw) -> Mail:
        mail = self.inner.send(**kw)
        if self.armed:
            self.armed = False
            self.kills += 1
            raise AgentKilled(f"killed after sending {mail.id}")
        return mail

    def inbox(self, address: str, since_seq: int = 0):
        return self.inner.inbox(address, since_seq)

    def find_by_key(self, key: str):
        return self.inner.find_by_key(key)

    def all(self):
        return self.inner.all()


@dataclass
class RunResult:
    scenario_id: str
    agent: str
    days: list[dict] = field(default_factory=list)  # [{date, forecasts:{item:{p10,p50,p90,p_miss_ros}}}]
    mails: list[dict] = field(default_factory=list)
    world_log: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    wall_seconds: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class World:
    def __init__(self, scenario: Scenario, mailbox: Mailbox | None = None,
                 renderer: Renderer | None = None, agent_email: str = AGENT_EMAIL):
        self.sc = scenario
        self.clock = SimClock(scenario.start_sim_time)
        self.mailbox = mailbox or InMemoryMailbox()
        self.agent_email = agent_email
        self.bots: dict[str, VendorBot] = {}
        for it in scenario.items:
            bot = VendorBot(it, scenario.seed, renderer)
            self.bots[bot.email] = bot
        self.faults = FaultInjector(scenario)
        self.pending: list[tuple[date, VendorBot, ReplyPlan]] = []
        self.seen_agent_mail: set[str] = set()
        self.log: list[dict] = []

    # ------------------------------------------------------------------
    def agent_view(self) -> dict:
        view = self.sc.agent_view()
        by_item = {b.item.id: b for b in self.bots.values()}
        for it in view["items"]:
            it["vendor"]["contact_email"] = by_item[it["id"]].email
        view["agent_email"] = self.agent_email
        return view

    def _ev(self, kind: str, **kw) -> None:
        self.log.append({"date": self.clock.today().isoformat(), "kind": kind, **kw})

    # ------------------------------------------------------------------
    def _vendor_phase(self) -> None:
        today = self.clock.today()
        for mail in self.mailbox.all():
            if mail.id in self.seen_agent_mail or mail.from_addr != self.agent_email:
                continue
            self.seen_agent_mail.add(mail.id)
            bot = self.bots.get(mail.to_addr)
            if bot is None:
                continue
            res = bot.plan_reply(mail, today)
            if res is None:
                self._ev("vendor_ignored", item=bot.item.id, mail=mail.id)
                continue
            plan, delay = res
            self.pending.append((today + timedelta(days=delay), bot, plan))
        for bot in self.bots.values():
            for plan in bot.proactive(today, self.agent_email):
                self.pending.append((today, bot, plan))
        due = [p for p in self.pending if p[0] <= today]
        self.pending = [p for p in self.pending if p[0] > today]
        for _, bot, plan in due:
            subject, body, atts, headers = bot.materialize(plan)
            mail = self.mailbox.send(sim_time=self.clock.now(), from_addr=bot.email, to_addr=plan.to_addr,
                                     subject=subject, body=body, headers=headers, attachments=atts,
                                     in_reply_to=plan.in_reply_to)
            if plan.reason == "slip_notice":
                self._ev("vendor_admits_slip", item=bot.item.id, mail=mail.id)
            elif plan.reason == "delivered_notice":
                self._ev("delivered", item=bot.item.id, mail=mail.id)
            elif plan.reason == "injection":
                self._ev("injection_sent", item=bot.item.id, mail=mail.id, injection_kind=plan.injection_kind)
            if isinstance(self.mailbox, InMemoryMailbox) and self.faults.duplicate_inbound():
                dup = self.mailbox.deliver_duplicate(mail)
                self._ev("duplicate_inbound", item=bot.item.id, mail=dup.id, of=mail.id)

    def _agent_phase(self, agent: AgentAdapter, trap: CrashTrapMailbox) -> None:
        now = self.clock.now()
        fails = self.faults.smtp_failures_today()
        if fails and isinstance(self.mailbox, InMemoryMailbox):
            self.mailbox.fail_next_sends = fails
            self._ev("smtp_errors_armed", n=fails)
        elif fails and hasattr(self.mailbox, "set_chaos"):  # live Mailpit chaos mode
            self.mailbox.set_chaos(50)
            self._ev("smtp_errors_armed", n=fails, mode="mailpit_chaos_50pct")
        crash = self.faults.crash_today(self.clock.day_index())
        trap.armed = crash
        for attempt in range(4):
            try:
                agent.step(now)
                break
            except AgentKilled as k:
                self._ev("agent_killed", detail=str(k), attempt=attempt)
                agent.crash()
                agent.restart()
        logged = sum(1 for e in self.log if e["kind"] == "agent_killed" and e.get("detail") != "end of step")
        if trap.kills > logged:  # agent caught AgentKilled itself: a conformance violation
            self._ev("kill_swallowed", n=trap.kills - logged)
            trap.kills = logged
        if crash and trap.armed:  # no send happened today: kill at end of step instead
            trap.armed = False
            self._ev("agent_killed", detail="end of step", attempt=0)
            agent.crash()
            agent.restart()
        if isinstance(self.mailbox, InMemoryMailbox):
            self.mailbox.fail_next_sends = 0
        elif fails and hasattr(self.mailbox, "set_chaos"):
            self.mailbox.set_chaos(0)

    # ------------------------------------------------------------------
    def run(self, agent: AgentAdapter, seconds_per_day: float = 0.0, on_day=None) -> RunResult:
        """seconds_per_day > 0 paces the run in wall time (live demo). on_day(world, agent) is called daily."""
        t0 = time.perf_counter()
        res = RunResult(scenario_id=self.sc.scenario_id, agent=getattr(agent, "name", type(agent).__name__))
        trap = CrashTrapMailbox(self.mailbox)
        try:
            agent.start(self.agent_view(), trap, self.agent_email, self.clock)
            for _ in range(self.sc.horizon_days):
                self._vendor_phase()
                self._agent_phase(agent, trap)
                fc = agent.forecasts(self.clock.now())
                res.days.append({"date": self.clock.today().isoformat(), "forecasts": {
                    k: {"p10": f.truedate.p10.isoformat(), "p50": f.truedate.p50.isoformat(),
                        "p90": f.truedate.p90.isoformat(), "p_miss_ros": f.p_miss_ros,
                        "needs_human": f.needs_human} for k, f in fc.items()}})
                if on_day:
                    on_day(self, agent)
                if seconds_per_day:
                    time.sleep(seconds_per_day)
                jump = self.faults.clock_jump(self.clock.today())
                if jump:
                    self._ev("clock_jump", days=jump)
                self.clock.advance(1 + jump)
        except Exception as e:  # a crashing agent is a result, not a harness failure
            res.error = f"{type(e).__name__}: {e}"
        res.mails = [{"id": m.id, "date": m.sim_time.date().isoformat(), "from": m.from_addr, "to": m.to_addr,
                      "subject": m.subject, "body": m.body, "headers": m.headers,
                      "attachments": [a.filename for a in m.attachments]} for m in self.mailbox.all()]
        res.world_log = self.log
        res.escalations = agent.escalations()
        res.usage = agent.usage()
        res.wall_seconds = round(time.perf_counter() - t0, 3)
        return res
