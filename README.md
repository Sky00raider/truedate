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
docker compose up --build     # mailpit (http://localhost:8025) + api (http://localhost:8000)
make test
```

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
_TODO (Sunday): table of models used, $ and seconds per sim-day and per item._

## Benchmark
_TODO: `make bench` results vs baselines. Synthetic scenarios; see PRD §16.3 honesty note._

## Limitations
_TODO_
