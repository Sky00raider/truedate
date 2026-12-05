# TrueDate

> Vendors tell you when. TrueDate tells you the truth.

A crash-proof expediting agent for data-center long-lead equipment (switchgear, UPS, generators, transformers). It treats every vendor date as a claim, asks for proof, forecasts the real delivery date as a calibrated P10/P50/P90 range, and never repeats an action or takes an irreversible step without a human.

**Kaya AI Grand Challenge 2026** · Track 01, challenge 1.3 "Work that takes days" · Student division
Team: Niranjan Nishore, Subhash, Rohan (MSRIT, Bangalore)

Full spec: [`docs/PRD.md`](docs/PRD.md) · Simulator + benchmark: [`docs/PROCURESIM.md`](docs/PROCURESIM.md) · Write your own scenario: [`docs/SCENARIOS.md`](docs/SCENARIOS.md)

![ci](https://github.com/Sky00raider/truedate/actions/workflows/ci.yml/badge.svg)

## Quickstart (2 minutes, no API key, no Docker)

```bash
uv venv && uv pip install -e ".[dev]"
uv run truedate demo                                  # 6 vendors, crashes, an injection attack
uv run truedate explain SWGR-1A --date 2027-03-01     # what it believed on that date, and why
uv run python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --workers 4
```

Full stack (live demo): `cp .env.example .env` (add `ANTHROPIC_API_KEY`), then `docker compose up --build` for Mailpit (http://localhost:8025) and the API (http://localhost:8000).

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

## Models, cost, latency
| Part | Model | Benchmark mode | Live demo mode |
|---|---|---|---|
| Vendor-mail extractor | Claude Haiku 5.5 (`claude-haiku-5-5`) | rule-based, $0 | LLMExtractor |
| Vendor bots (sim) | Claude Haiku 5.5 | template wording, $0 | LLMRenderer |
| Forecast, policy, VoI | none (numpy Monte Carlo + rules) | ~0.6 s per 100-day scenario | same |
| Planner / comms | rule-based (LLM optional) | $0 | $0 |

Benchmark: 80 test scenarios x 3 agents in ~1 minute on 4 cores.

## Benchmark (test split, synthetic vendors)
See [`docs/BRAIN.md`](docs/BRAIN.md) for the table and [`bench/results/test.md`](bench/results/test.md) for CIs. Headline: at the same false-alarm rate as a trusting follow-up agent, TrueDate flags 2x as many slips before the vendor admits them (median 42 to 50 days early), cuts P50 error at T-60 from 11.9 to 6.5 days, covers the true date 82% of the time, resists 100% of 5 injection attacks, and sends 0 duplicate emails across 190 forced crashes.

## Limitations
_TODO_
