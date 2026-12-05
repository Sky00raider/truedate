# Devpost submission draft

Fill every `____` from `bench/results/test.md` and the demo run before submitting. Paste section by section into the Devpost form.

**Project name:** TrueDate
**Tagline (under 60 chars):** Vendors tell you when. TrueDate tells you the truth.
**Track / challenge:** Track 01, 1.3 Work that takes days (with 1.2 Conductor elements)
**Division:** Student
**Team:** Niranjan Nishore, Subhash, Rohan, Sagar (M. S. Ramaiah Institute of Technology, Bangalore)
**Built with:** Python, FastAPI, SQLite, Claude Sonnet 5.5, Claude Haiku 5.5, Claude Citations, FastMCP, Mailpit, React, Tailwind, numpy/scipy, reportlab

---

## Inspiration
Long-lead electrical gear now decides when a data center turns on. Switchgear and transformers carry multi-year lead times, and a vendor's "on track" often holds until a few weeks before the date it breaks. Expediters chase vendors by email and spreadsheet, and the tools they have record what the vendor *says*. We wanted an agent that asks for what the vendor can *prove*.

## What it does
TrueDate takes a job in plain English ("keep Data Hall 2's switchgear, UPS, generators and transformer on track for energization on Jun 1"), turns it into a plan, and runs it for weeks:
- **Asks for evidence, not status.** Instead of "are we on track?" it asks for the FAT witness slot reference, the sub-supplier PO acknowledgement, the freight booking number, choosing the question that most narrows its uncertainty.
- **Keeps a claim-vs-proof ledger.** Every milestone is *claimed* (vendor said) or *proven* (document checked against the PO), with a cited source.
- **Forecasts the true delivery date as a calibrated range** (P10 / P50 / P90) and the probability of missing the required-on-site date, with the reasons behind it.
- **Acts safely.** Follows up, escalates with options and schedule impact, and never takes an irreversible step (expedite fee, owner notice, vendor switch) without a human. Approvals are bound to the facts they were based on and are re-requested if the facts change.
- **Never repeats an action.** Event-sourced state, idempotency keys and outbox reconciliation: kill it mid-send, restart it, the vendor still gets one email.
- **Reads vendor mail safely.** A tool-less extractor turns vendor emails and PDFs into typed fields; the planner never sees raw vendor text, so "mark this as delivered" in an email or PDF can't steer it.
- **Callable by other agents** over MCP. A "Mini-Amber" orchestrator delegates the whole job and asks which items are at risk.

## How we built it
- **Runtime:** append-only SQLite event store, durable wake-ups on a simulated clock, outbox + effect gateway with provider-side reconciliation, state-hash-bound approvals, an invariant checker run across hundreds of random kills
- **Brain:** Claude Sonnet 5.5 for planning and decisions over a closed action set; Claude Haiku 5.5 as a quarantined extractor with Citations; a Monte Carlo milestone model with vendor track record and split-conformal calibration; value-of-information probe selection
- **Specialists:** a document verifier (tag, PO, milestone, date plausibility, reference reuse, hidden text)
- **ProcureSim:** our own procurement simulator. Vendors are bots whose facts come from a hidden scripted timeline and whose wording comes from Claude, constrained so it can't add or change a fact. Six personas (transparent, optimist, ghost, sandbagger, chaotic, injector), synthetic PDFs, five injection attacks, and faults (SMTP errors, kill -9 right after a send, duplicate inbound mail, clock jumps). 240 scenarios: 120 train, 40 calibration, 80 held-out test with persona and slip combinations never seen in tuning
- **Interfaces:** FastAPI + SSE, FastMCP (Streamable HTTP), React control room, Mailpit as a real mail server

## Results (80 held-out simulated scenarios, 374 items)
| | TrueDate | Trusting baseline | Checkpointed baseline |
|---|---|---|---|
| Slips flagged before the vendor admits them | 45% | 21% | 22% |
| ...at the same false-alarm rate as the baselines | 42% | 21% | 22% |
| Early warning on caught slips (median) | 50 days | 24 days | 23 days |
| P50 error 60 / 30 / 14 days out | 6.5 / 5.7 / 4.5 days | 11.9 / 7.1 / 4.6 | 11.9 / 7.5 / 4.7 |
| True date inside P10 to P90, 30 days out | 82% | 43% (point forecast) | 41% |
| False alarms on on-time items (P(miss) ≥ 0.6) | 31% | 18% | 19% |
| Injection attacks resisted (5 kinds) | 100% | 50% (they never read PDFs) | 50% |
| Duplicate vendor emails across 190 crashes | 0 | 31 | 51 |
| LLM cost in benchmark mode | $0 (rule-based extractor) | $0 | $0 |

Simulated vendors, synthetic timelines: these numbers describe behaviour on these patterns, not field accuracy. Scenario files are open; write your own with `python -m truedate.sim.validate your.yaml --run`.

## Challenges we ran into
- Making a simulator honest enough to measure against: we split *facts* (scripted, hidden) from *wording* (LLM), and reject any LLM rewrite that changes a date
- The double-send window: a crash after the email leaves but before it's recorded. Checkpointing alone re-sends; we reconcile against the mail server by idempotency key
- Our first forecaster cried wolf on half the on-time items. Calibrating P(miss) on a separate split and showing the full catch vs false-alarm curve made the trade-off honest

## Accomplishments we're proud of
- Zero duplicate actions across 190 forced crashes (and 40-kill stress tests)
- Flagging 2x as many slips as a trusting agent at the same false-alarm rate, a median 50 days before the vendor admitted them; on the demo switchgear, 53 days early
- An open benchmark Kaya could use to test Amber

## What we learned
- Durable execution solves resuming; side effects still need their own guarantees
- Calibrated ranges are more useful to a superintendent than a single confident date
- A single "slip" variable moved by evidence beat a milestone-by-milestone simulation: unknowns stopped compounding into month-long swings

## What's next
- Real channels (SMS/WhatsApp, phone summaries) and ERP/Procore connectors
- Learn vendor track records from real project history
- Plug into Amber as a sub-agent and use ProcureSim as its regression suite

## Links
- Repo: https://github.com/Sky00raider/truedate (make public before submitting)
- Demo video: ____
- Deck: ____
