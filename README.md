# TrueDate

> Vendors tell you when. TrueDate tells you the truth.

A crash-proof expediting agent for data-center long-lead equipment (switchgear, UPS, generators, transformers). It treats every vendor date as a claim, asks for proof, forecasts the real delivery date as a calibrated P10/P50/P90 range, and never repeats an action or takes an irreversible step without a human.

**Kaya AI Grand Challenge 2026** · Track 01, challenge 1.3 "Work that takes days" · Student division
Team: Niranjan Nishore, Subhash, Rohan (MSRIT, Bangalore)

Full spec: [`docs/PRD.md`](docs/PRD.md) · Simulator + benchmark: [`docs/PROCURESIM.md`](docs/PROCURESIM.md) · Write your own scenario: [`docs/SCENARIOS.md`](docs/SCENARIOS.md)

## Quickstart

```bash
cp .env.example .env          # add ANTHROPIC_API_KEY
make setup                    # uv venv + deps
make test                     # unit, property and API tests (live Mailpit test runs if Mailpit is up)
make chaos                    # 40 scenarios x random kills -> invariant report (bench/results/chaos.json)
```

Run the live demo (3 terminals, or `docker compose --profile ui --profile sim up --build` for all of it):

```bash
docker compose up -d mailpit                     # mail server: UI http://localhost:8025
make api                                         # API + MCP: http://localhost:8000/docs , http://localhost:8000/mcp/
cd ui && npm install && npm run dev              # control room: http://localhost:5173
make sim-live                                    # optional: vendor bots reply in Mailpit, sim clock drives the agent
```

In the control room: **Job intake** -> Confirm plan -> watch items, approve escalations, then break it from **Chaos**
(kill mid-send: the email is in Mailpit exactly once and the restart log shows "reconciled 1, resent 0").

## Repo map and owners

| Path | What | Owner |
|---|---|---|
| `src/truedate/contracts/` | **Locked** shared models (PRD §7). Change only after telling the team | All |
| `src/truedate/runtime/` | Event store, scheduler, outbox + effect gateway, approvals, recovery, invariants | Subhash |
| `src/truedate/api/` | FastAPI + SSE, FastMCP server | Subhash |
| `ui/` | React control room | Subhash |
| `src/truedate/brain/` | Planner, quarantined extractor, ledger, forecaster, VoI, policy, comms | Rohan |
| `src/truedate/sim/` | ProcureSim: clock, vendor bots, documents, faults, scenario generator | Niranjan |
| `src/truedate/eval/` | Runner, metrics, baselines A and B | Niranjan |
| `scenarios/` | Scenario YAML (synthetic, fictional vendors) | Niranjan |

## Rules
1. Import shared types only from `truedate.contracts`.
2. Every LLM decision is written as an event. Replay never re-calls the LLM.
3. The policy LLM never sees raw vendor text. Only the quarantined extractor does.
4. Irreversible actions always go through an approval bound to a `state_hash`.
5. Branches: `feat/<area>`, `fix/<area>`, `chore/<area>` (e.g. `feat/runtime`, `feat/brain`, `feat/specialists`). Open a PR to `main` at checkpoints.

## Runtime: exactly-once, approvals, recovery (Subhash)

Everything the agent knows lives in one append-only SQLite (WAL) event log (`runtime/event_store.py`);
read models are rebuilt from it (`runtime/projector.py`).

| Guarantee | How | Where |
|---|---|---|
| Never sends the same thing twice | Idempotency key per intent (job, item, action, milestone, sim-day) claimed in the same transaction as `ActionProposed`; email carries `X-TrueDate-Key`; after a crash, `DISPATCHING` actions are looked up in the mailbox by key: found -> confirmed, not resent; unreachable -> wait, never guess | `runtime/outbox.py` |
| No irreversible step without a human | Irreversible kinds start `AWAITING_APPROVAL`; approval is bound to a `state_hash` of the facts; at execution the hash is recomputed, a mismatch invalidates it and re-requests with a diff (atomically); approvals expire, never auto-approve | `runtime/approvals.py` |
| Resumes after any crash | Boot = replay -> rebuild -> reconcile outbox; wakes are events, so overdue ones fire after downtime; recorded decisions are reused, the LLM is never re-called on replay | `runtime/recovery.py`, `runtime/scheduler.py` |
| Vendor text never reaches the policy | Raw bodies and attachments go to a content-addressed blob table; events carry only a `body_ref`; exact duplicate deliveries are flagged and ignored | `runtime/recovery.py` |

**Chaos proof** (`make chaos`, 40 held-out scenarios, kill after random event commits + kill-after-send + SMTP errors + duplicate inbound):
4,018 kills, 10,400 emails, 187 sends reconciled after a crash, **0 duplicate emails, 0 invariant violations**
(baselines on the benchmark: 31 and 51 duplicates). Invariants checked after every run: no duplicate effects
(against the mailbox), every irreversible action approved first, no lost wakes, live state == clean replay,
no action stuck without a pending approval (`runtime/invariants.py`). A Hypothesis property test runs random
operation sequences with kills at random commits (`tests/test_runtime.py`).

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

The sim clock follows ProcureSim's `data/sim_clock.json` while `make sim-live` runs; otherwise `POST /sim/advance`
time-warps. Env: `DB_PATH`, `SCENARIO` (default `scenarios/demo.yaml`), `MAILBOX` (`mailpit`|`memory`), `AUTO_APPROVE`.

## Models, cost, latency
_TODO (Sunday): table of models used, $ and seconds per sim-day and per item._

## Benchmark
_TODO: `make bench` results vs baselines. Synthetic scenarios; see PRD §16.3 honesty note._

## Limitations
- Runtime/API: one live job at a time in the demo service; SQLite single-writer (fine for one agent process, Postgres would be next).
- The live "kill" in the Chaos panel drops all in-memory state and recovers in-process; `docker compose kill api && docker compose up api` is the real-process version and recovers the same way.
- Until the brain is wired in, the service runs the runtime with a naive stand-in forecaster (labelled `naive-probe` in the UI) and a register-lookup planner (labelled in job intake).
- Reconciliation relies on the mail provider's search by Message-ID (verified against Mailpit); another provider needs the same lookup.
- _TODO (others): brain, sim, eval limitations._
