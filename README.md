<p align="center">
  <img src="docs/assets/truedate-banner.svg" alt="TrueDate: Vendors tell you when. TrueDate tells you the truth." width="100%">
</p>

<p align="center">
  <a href="https://github.com/Sky00raider/truedate/actions/workflows/ci.yml"><img src="https://github.com/Sky00raider/truedate/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-5e6ad2?style=flat-square&logo=python&logoColor=white&labelColor=08090a" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/MCP-server-5e6ad2?style=flat-square&labelColor=08090a" alt="MCP server">
  <img src="https://img.shields.io/badge/Claude-Sonnet%20%C2%B7%20Haiku%205.5-5e6ad2?style=flat-square&logo=anthropic&logoColor=white&labelColor=08090a" alt="Claude">
  <img src="https://img.shields.io/badge/FastAPI-%2B%20React-5e6ad2?style=flat-square&logo=fastapi&logoColor=white&labelColor=08090a" alt="FastAPI + React">
  <img src="https://img.shields.io/badge/duplicate%20emails-0-5e6ad2?style=flat-square&labelColor=08090a" alt="0 duplicate emails">
</p>

<p align="center">
  <b>Kaya AI Grand Challenge 2026</b> · Track 01, challenge 1.3 "Work that takes days" · Student division<br>
  Niranjan Nishore, Subhash, Sagar, Rohan · MSRIT, Bangalore
</p>

<p align="center">
  <a href="#quickstart-2-minutes-no-api-key-no-docker">Quickstart</a> ·
  <a href="#run-the-control-room-ui">Control room</a> ·
  <a href="#api-and-mcp">MCP</a> ·
  <a href="#benchmark-test-split-synthetic-vendors">Benchmark</a> ·
  <a href="docs/PRD.md">Spec</a> ·
  <a href="docs/PROCURESIM.md">ProcureSim</a> ·
  <a href="docs/SCENARIOS.md">Write a scenario</a>
</p>

---

A crash-proof expediting agent for data-center long-lead equipment (switchgear, UPS, generators, transformers). It treats every vendor date as a claim, asks for proof, forecasts the real delivery date as a calibrated P10/P50/P90 range, and never repeats an action or takes an irreversible step without a human.

<p align="center"><img src="docs/assets/control-room.png" alt="TrueDate control room: vendor claim vs TrueDate's P10-P90 range for each item" width="100%"></p>

## What it does

| | |
|---|---|
| **Vendor dates are claims** | Each date is weighed against proof (FAT reports, ship notices, PDFs). TrueDate forecasts a P10/P50/P90 range from the vendor's track record. |
| **Early warning** | At the same false-alarm rate as an agent that trusts the vendor, it flags **2x as many slips**, a median **42 to 50 days** before the vendor admits them. |
| **Can't be fooled** | Only a quarantined extractor reads vendor text. Instructions aimed at an AI are dropped and flagged: **5/5 injection attacks resisted**. |
| **Never does it twice** | A write-ahead outbox plus idempotency keys: **0 duplicate emails** across 3,886 forced kills. |
| **You stay in control** | Escalations, expedite fees and vendor switches are only proposed. An approval is bound to the facts it was given, and it is re-requested if they change. |
| **Works with other agents** | An MCP server, so an orchestrator like Amber can delegate the whole job. |

## Quickstart (2 minutes, no API key, no Docker)

```bash
uv venv && uv pip install -e ".[dev]"
uv run truedate demo                                  # 6 vendors, crashes, an injection attack
uv run truedate explain SWGR-1A --date 2027-03-01     # what it believed on that date, and why
uv run python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --workers 4
make test                                             # unit, property and API tests (live Mailpit test runs if Mailpit is up)
make chaos                                            # 40 scenarios x random kills -> invariant report (bench/results/chaos.json)
```

## Run the control room (UI)

Run these from the repo root. They work on Windows too, and `make` is optional.

```bash
docker compose up -d mailpit                                        # mail server: SMTP :1025, UI http://localhost:8025
uv run uvicorn truedate.api.app:create_app --factory --port 8000    # API + MCP: http://localhost:8000/docs , /mcp/
cd ui && npm install && npm run dev                                 # control room: http://localhost:5173
make sim-live                                                       # optional: vendor bots reply in Mailpit, sim clock drives the agent
```

All in Docker: `docker compose --profile ui --profile sim up --build`. For LLM mode, `cp .env.example .env` and add `ANTHROPIC_API_KEY`. If the UI shows "Can't reach the TrueDate API", the API isn't running (or set `API_URL` to where it runs).

In the control room: **Job intake** -> Confirm plan -> watch items, approve escalations, then break it from **Chaos**
(kill mid-send: the email is in Mailpit exactly once and the restart log shows "reconciled 1, resent 0").

## Repo map and owners

| Path | What | Owner |
|---|---|---|
| `src/truedate/contracts/` | **Locked** shared models (PRD §7). Change only after telling the team | All |
| `src/truedate/runtime/` | Event store, scheduler, outbox + effect gateway, approvals, recovery, invariants | Subhash |
| `src/truedate/api/` | FastAPI + SSE, FastMCP server | Subhash |
| `ui/` | React control room | Subhash |
| `src/truedate/brain/` | Planner, quarantined extractor, ledger, forecaster, VoI, policy, comms | Niranjan |
| `src/truedate/sim/` | ProcureSim: clock, vendor bots, documents, faults, scenario generator | Niranjan |
| `src/truedate/eval/` | Runner, metrics, baselines A and B | Niranjan |
| `scenarios/` | Scenario YAML (synthetic, fictional vendors) | Niranjan |

## Rules
1. Import shared types only from `truedate.contracts`.
2. Every LLM decision is written as an event. Replay never re-calls the LLM.
3. The policy LLM never sees raw vendor text. Only the quarantined extractor does.
4. Irreversible actions always go through an approval bound to a `state_hash`.
5. Branches: `feat/<area>`, `fix/<area>`, `chore/<area>` (e.g. `feat/runtime`, `feat/brain`, `feat/specialists`). Open a PR to `main` at checkpoints.

<details>
<summary><b>Runtime: exactly-once, approvals, recovery</b></summary>

Everything the agent knows lives in one append-only SQLite (WAL) event log (`runtime/event_store.py`);
read models are rebuilt from it (`runtime/projector.py`).

| Guarantee | How | Where |
|---|---|---|
| Never sends the same thing twice | Idempotency key per intent (job, item, action, milestone, sim-day) claimed in the same transaction as `ActionProposed`; email carries `X-TrueDate-Key`; after a crash, `DISPATCHING` actions are looked up in the mailbox by key: found -> confirmed, not resent; unreachable -> wait, never guess | `runtime/outbox.py` |
| No irreversible step without a human | Irreversible kinds start `AWAITING_APPROVAL`; approval is bound to a `state_hash` of the facts; at execution the hash is recomputed, a mismatch invalidates it and re-requests with a diff (atomically); approvals expire, never auto-approve | `runtime/approvals.py` |
| Resumes after any crash | Boot = replay -> rebuild -> reconcile outbox; wakes are events, so overdue ones fire after downtime; recorded decisions are reused, the LLM is never re-called on replay | `runtime/recovery.py`, `runtime/scheduler.py` |
| Vendor text never reaches the policy | Raw bodies and attachments go to a content-addressed blob table; events carry only a `body_ref`; exact duplicate deliveries are flagged and ignored | `runtime/recovery.py` |

**The served agent** (`truedate_live`, `runtime/brain_agent.py`) is the TrueDate brain on this runtime. Brain state
(claim-vs-proof ledger per item, track record per vendor) is a fold over the event log: each vendor email is
extracted once into an `EvidenceExtracted` event (an LLM extraction is never re-run on replay), and sends and
escalations come back in through `ActionConfirmed` / `ActionProposed`. A crash drops it; recovery rebuilds it
from SQLite. On the 80-scenario test split it matches the benchmarked `truedate` adapter within 0.1 days on P50
error and within CI on every metric.

**Chaos proof** (`make chaos-live`, 40 held-out scenarios, kill after random event commits + kill-after-send +
SMTP errors + duplicate inbound): **3,886 kills, 5,205 emails, 129 sends reconciled after a crash, 0 duplicate
emails, 0 invariant violations, and in all 40 runs the brain state rebuilt from the log equals the live state**
(baselines on the benchmark: 31 and 51 duplicates). Invariants checked after every run: no duplicate effects
(against the mailbox), every irreversible action approved first, no lost wakes, live state == clean replay,
no action stuck without a pending approval (`runtime/invariants.py`). The same harness with the naive probe brain
(`--agent truedate_runtime`): 4,018 kills, 10,400 emails, 0 duplicates. A Hypothesis property test runs random
operation sequences with kills at random commits (`tests/test_runtime.py`).

</details>

## API and MCP

REST (FastAPI, docs at `/docs`): `POST /jobs`, `POST /jobs/{id}/confirm`, `GET /items`, `GET /items/{id}`,
`GET /items/{id}/forecast`, `GET /items/{id}/explain`, `GET /actions`, `GET /approvals`, `POST /approvals/{id}`,
`GET /events`, `GET /events/stream` (SSE), `GET /status`, `POST /sim/advance`, `POST /sim/chaos`, `GET /invariants`,
`GET /bench/latest`.

MCP (Streamable HTTP) at `http://localhost:8000/mcp/`: `start_expediting_job`, `confirm_plan`, `get_item_forecast`,
`explain_forecast`, `list_at_risk_items`, `list_pending_approvals`, `decide_approval`, `run_scenario`, `get_status`.

```bash
claude mcp add --transport http truedate http://localhost:8000/mcp/
```

## Mini-Amber (agent-to-agent over MCP)

`examples/amber_conductor.py` is a small orchestrator agent that knows nothing about vendors. It connects to
TrueDate as an MCP client and delegates the whole job: start the job, confirm the plan, check in, explain the
riskiest item (P10/P50/P90, P(miss), drivers, sources) and list what is waiting for a human. It never approves
anything: in `--llm` mode Claude Sonnet drives the tool calls but is not given `decide_approval`.

```bash
uv run uvicorn truedate.api.app:create_app --factory --port 8000   # terminal 1: TrueDate API + MCP
uv run python examples/amber_conductor.py                           # terminal 2: scripted, no API key
uv run python examples/amber_conductor.py --llm                     # Claude-driven (ANTHROPIC_API_KEY in .env)
```

Flags: `--mcp URL` (default `http://127.0.0.1:8000/mcp/`), `--advance-days N` to time-warp the API's own clock
first (ignored while ProcureSim drives the clock), `--polls N` for repeated check-ins. Model: `MODEL_POLICY`
(default `claude-sonnet-5-5`). Tests run the same code in-process against the MCP server (`tests/test_amber_conductor.py`).

The sim clock follows ProcureSim's `data/sim_clock.json` while `make sim-live` runs; otherwise `POST /sim/advance`
time-warps. Env: `DB_PATH`, `SCENARIO` (default `scenarios/demo.yaml`), `MAILBOX` (`mailpit`|`memory`), `AUTO_APPROVE`,
`EXTRACTOR` (`rule`, default, $0 | `llm`: Claude Haiku reads vendor mail, needs `ANTHROPIC_API_KEY`).

## Models, cost, latency
| Part | Model | Benchmark mode | Live demo mode |
|---|---|---|---|
| Vendor-mail extractor | Claude Haiku 5.5 (`claude-haiku-5-5`) | rule-based, $0 | LLMExtractor |
| Vendor bots (sim) | Claude Haiku 5.5 | template wording, $0 | LLMRenderer |
| Forecast, policy, VoI | none (numpy Monte Carlo + rules) | ~0.6 s per 100-day scenario | same |
| Planner / comms | rule-based (LLM optional) | $0 | $0 |

Benchmark: 80 test scenarios x 3 agents in ~1 minute on 4 cores.

## Benchmark (test split, synthetic vendors)

<p align="center"><img src="bench/plots/operating_curve.png" width="560" alt="Operating curve: slips flagged early vs false-alarm rate"></p>

See [`docs/BRAIN.md`](docs/BRAIN.md) for the table and [`bench/results/test.md`](bench/results/test.md) for CIs. Headline: at the same false-alarm rate as a trusting follow-up agent, TrueDate flags 2x as many slips before the vendor admits them (median 42 to 50 days early), cuts P50 error at T-60 from 11.9 to 6.5 days, covers the true date 82% of the time, resists 100% of 5 injection attacks, and sends 0 duplicate emails across 190 forced crashes.

<details>
<summary><b>Limitations (read these)</b></summary>

- Runtime/API: one live job at a time in the demo service; SQLite single-writer (fine for one agent process, Postgres would be next).
- The live "kill" in the Chaos panel drops all in-memory state and recovers in-process; `docker compose kill api && docker compose up api` is the real-process version and recovers the same way.
- The service runs one agent process; the brain state is rebuilt by replaying the whole log at boot (milliseconds for a demo job; a long-running job would add periodic brain snapshots).
- Reconciliation relies on the mail provider's search by Message-ID (verified against Mailpit); another provider needs the same lookup.
- Brain: more vendor emails per item than the baselines (it asks for proof, and asks more often when risk is high).
- Brain: at the default 0.6 threshold it raises more false alarms than the baselines; at a stricter threshold it matches their false-alarm rate and still catches 2x the slips.
- Brain: vendors who pad their dates (sandbaggers) still cause false alarms on tight deadlines until their track record builds.
- Brain: vendors who admit slips as soon as they know can't be beaten on early warning; TrueDate's edge is on vendors who hide them.
- Sim/eval: vendors are synthetic (ProcureSim personas), not field data. The numbers show the method works on a controlled benchmark, not how often real vendors behave this way.
- Eval: the LLM modes (`LLMExtractor`, `LLMRenderer`, Mini-Amber `--llm`) are not benchmarked yet; the benchmark runs the rule-based extractor and template vendor wording at $0.
- Channels: email only (no SMS, phone or ERP connectors).

</details>

---

<p align="center"><sub>Vendors, scenarios and numbers are synthetic (ProcureSim). Built for the Kaya AI Grand Challenge 2026.</sub></p>
