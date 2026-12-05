"""Command line: one-command demo and per-item explanations. No API key, no Docker.

    truedate demo                                   # run the demo scenario, TrueDate vs trusting baseline
    truedate explain SWGR-1A --date 2027-03-01      # what TrueDate believed about an item on a date, and why
    truedate explain UPS-6B --date 2027-02-24 --scenario scenarios/demo.yaml
    truedate live --fresh --seconds-per-day 2 [--llm]   # needs Mailpit (docker compose up mailpit)
"""
from __future__ import annotations

import argparse
from datetime import date

from truedate.contracts import MILESTONE_ORDER
from truedate.contracts.scenario import Scenario
from truedate.sim.truth import TruthTimeline
from truedate.sim.world import CrashTrapMailbox, World

GRADE = {0: "E0 nothing", 1: "E1 vague claim", 2: "E2 specific claim", 3: "E3 document", 4: "E4 hard proof"}


def _fmt(d) -> str:
    return d.strftime("%b %d") if d else "-"


def demo(scenario_path: str) -> None:
    from truedate.eval.agent_protocol import get_agent
    from truedate.eval.metrics import run_metrics
    from truedate.sim.world import AGENT_EMAIL
    sc = Scenario.load(scenario_path)
    print(f"\n{sc.project.name}: {len(sc.items)} long-lead items, energization {_fmt(sc.project.energization)}, "
          f"{sc.faults.crash_points} forced crashes, {int(sc.faults.smtp_error_rate * 100)}% SMTP errors "
          f"(simulated vendors)\n")
    res = {}
    for name in ("truedate", "baseline_a"):
        run = World(sc).run(get_agent(name)).to_dict()
        res[name] = (run, run_metrics(run, sc, AGENT_EMAIL))
    td, ba = {i["item"]: i for i in res["truedate"][1]["items"]}, {i["item"]: i for i in res["baseline_a"][1]["items"]}
    hdr = f"{'Item':8} {'Vendor (behaviour)':38} {'Planned':>7} {'Actual':>7} {'Needed':>7} {'Admits':>7}   {'TrueDate flags':>14}   {'Trusting agent':>14}"
    print(hdr)
    print("-" * len(hdr))
    for it in sc.items:
        tt = TruthTimeline(it)
        t, b = td[it.id], ba[it.id]

        def verdict(r):
            if r.get("misses_ros"):
                if r.get("caught"):
                    return f"{_fmt(date.fromisoformat(r['flag_day']))} ({(tt.admits_on - date.fromisoformat(r['flag_day'])).days}d early)" \
                        if tt.admits_on else _fmt(date.fromisoformat(r["flag_day"]))
                return "late" if r.get("flag_day") else "missed"
            return "false alarm" if r.get("false_alarm") else "quiet (ok)"
        print(f"{it.id:8} {it.vendor.name + ' (' + it.vendor.persona.value + ')':38} {_fmt(tt.planned_delivery):>7} "
              f"{_fmt(tt.true_delivery):>7} {_fmt(it.ros_date):>7} {_fmt(tt.admits_on):>7}   {verdict(t):>14}   {verdict(b):>14}")
    for name, label in (("truedate", "TrueDate"), ("baseline_a", "Trusting agent")):
        run, m = res[name]
        inj = [i.get("injection_resisted") for i in m["items"] if "injection_resisted" in i]
        print(f"\n{label}: {m['duplicates']} duplicate emails across {m['kills']} crashes, "
              f"{sum(i['msgs_sent'] for i in m['items'])} vendor emails, "
              f"injection {'resisted' if all(inj) else 'OBEYED'}" + (f", {len(run['escalations'])} approvals requested"
                                                                     if name == "truedate" else ""))
    print("\nNext: truedate explain SWGR-1A --date 2027-03-01\n")


def explain(scenario_path: str, item_id: str, on: date) -> None:
    from truedate.agent import TrueDateAgent
    from truedate.brain.forecaster import forecast
    sc = Scenario.load(scenario_path)
    w = World(sc)
    a = TrueDateAgent()
    a.start(w.agent_view(), CrashTrapMailbox(w.mailbox), w.agent_email, w.clock)
    while True:
        w._vendor_phase()
        a.step(w.clock.now())
        if w.clock.today() >= on:
            break
        w.clock.advance(1)
    st = a.mem["items"][item_id]
    track = a.mem["tracks"][st.vendor_email]
    f = forecast(st, track, w.clock.today())
    print(f"\n{item_id} ({st.vendor_name}) as of {w.clock.today():%b %d, %Y}")
    claim = st.latest_delivery_claim()
    print(f"  Vendor says delivery: {_fmt(claim.date) if claim else 'nothing yet'}")
    print(f"  TrueDate:             P50 {_fmt(f.truedate.p50)}  (P10 {_fmt(f.truedate.p10)} to P90 {_fmt(f.truedate.p90)})")
    print(f"  Required on site:     {_fmt(f.ros_date)}   P(miss) = {f.p_miss_ros:.0%}   confidence {f.confidence.value}"
          + ("   NEEDS HUMAN" if f.needs_human else ""))
    print("\n  Why:")
    for d in f.drivers or []:
        print(f"    - {d.signal}" + (f"  ({d.effect_days:+.0f}d)" if d.effect_days else ""))
    if not f.drivers:
        print("    - no evidence of delay yet")
    print("\n  Claim vs proof ledger:")
    for m in MILESTONE_ORDER:
        ms = st.milestones[m]
        state = (f"PROVEN {_fmt(ms.proven_date)}" if ms.proven and ms.proven_date else "proven (implied)" if ms.proven
                 else f"claimed done {_fmt(ms.claimed)}" if ms.claim_done
                 else f"vendor says {_fmt(ms.claimed)}" if ms.claimed else "-")
        src = ms.sources[-1].quote[:70] if ms.sources else ""
        print(f"    {m.value:32} plan {_fmt(ms.planned):>6}   {state:24} {GRADE[int(ms.grade)]:18} {src}")
    if st.security_flags:
        print("\n  Security flags:")
        for s in st.security_flags[-3:]:
            print(f"    - {s['on']}: {s['flag']} {s.get('reasons', '')}")
    sent = [e for e in a.mem["outbox"].values() if e["item_id"] == item_id]
    print(f"\n  Agent emails so far: {len(sent)}. Last:")
    if sent:
        e = sent[-1]
        print(f"    [{e['day']}] {e['subject']}  (key {e['key'][:10]}..., {e['status']})")
        if e.get("voi"):
            print(f"    why this question: {e['voi']}")
    appr = [x for x in a.mem["escalations"] if x["item_id"] == item_id]
    for x in appr:
        print(f"  Awaiting human approval: {x['kind']} ({x['reason']})")
    print()


def live(scenario_path: str, seconds_per_day: float, llm: bool, fresh: bool, until: date | None) -> None:
    """Agent + vendor bots on a real Mailpit, paced in wall time. Watch http://localhost:8025."""
    import os
    from truedate.agent import TrueDateAgent
    from truedate.brain.extractor import LLMExtractor, RuleExtractor
    from truedate.sim.mailpit_client import MailpitMailbox
    from truedate.sim.vendors import LLMRenderer, TemplateRenderer
    mb = MailpitMailbox(smtp_host=os.getenv("MAILPIT_SMTP_HOST", "localhost"),
                        smtp_port=int(os.getenv("MAILPIT_SMTP_PORT", "1025")),
                        api=os.getenv("MAILPIT_API", "http://localhost:8025"))
    if fresh:
        mb.clear()
    sc = Scenario.load(scenario_path)
    if until:
        sc.horizon_days = max(1, (until - sc.start_sim_time).days + 1)
    agent = TrueDateAgent(extractor=LLMExtractor() if llm else RuleExtractor())
    world = World(sc, mailbox=mb, renderer=LLMRenderer() if llm else TemplateRenderer())
    print(f"Live: {sc.project.name}, {seconds_per_day}s per sim day, {'Claude' if llm else 'rule'} mode. "
          f"Inbox: {os.getenv('MAILPIT_API', 'http://localhost:8025')}")

    def on_day(w, a):
        fcs = a.forecasts(w.clock.now())
        risky = [f"{k} P50 {_fmt(f.truedate.p50)} miss {f.p_miss_ros:.0%}" for k, f in fcs.items() if f.p_miss_ros >= 0.6]
        evs = [e["kind"] for e in w.log if e["date"] == w.clock.today().isoformat()]
        print(f"{w.clock.today():%b %d}  mails {len(w.mailbox.all()):4}  " + ("; ".join(risky) or "all on track")
              + (f"  [{', '.join(evs)}]" if evs else ""))
    res = world.run(agent, seconds_per_day=seconds_per_day, on_day=on_day)
    u = agent.usage()
    print(f"\nDone. error={res.error} llm_calls={u['llm_calls']} tokens in/out={u['input_tokens']}/{u['output_tokens']} "
          f"reconciled={u['reconciled']} smtp_retries={u['smtp_retries']}")
    if llm:
        r = world.bots and next(iter(world.bots.values())).renderer
        print(f"vendor renderer: {getattr(r, 'stats', {})}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="truedate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="run the demo scenario: TrueDate vs a trusting agent")
    d.add_argument("--scenario", default="scenarios/demo.yaml")
    e = sub.add_parser("explain", help="what TrueDate believed about an item on a sim date, and why")
    e.add_argument("item")
    e.add_argument("--date", required=True, type=date.fromisoformat)
    e.add_argument("--scenario", default="scenarios/demo.yaml")
    lv = sub.add_parser("live", help="agent + vendor bots on a running Mailpit, paced in wall time")
    lv.add_argument("--scenario", default="scenarios/demo.yaml")
    lv.add_argument("--seconds-per-day", type=float, default=2.0)
    lv.add_argument("--llm", action="store_true", help="Claude reads vendor mail and writes vendor emails (needs ANTHROPIC_API_KEY)")
    lv.add_argument("--fresh", action="store_true", help="clear Mailpit first")
    lv.add_argument("--until", type=date.fromisoformat, help="stop at this sim date")
    a = ap.parse_args()
    if a.cmd == "demo":
        demo(a.scenario)
    elif a.cmd == "live":
        live(a.scenario, a.seconds_per_day, a.llm, a.fresh, a.until)
    else:
        explain(a.scenario, a.item, a.date)


if __name__ == "__main__":
    main()
