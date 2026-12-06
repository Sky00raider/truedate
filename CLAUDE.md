# TrueDate: guide for Claude Code

Kaya AI Grand Challenge entry (Track 01, 1.3 "Work that takes days", Student division).
TrueDate is a crash-proof expediting agent for data-center long-lead equipment (switchgear, UPS,
generators, transformers). It treats vendor dates as claims, asks for proof, forecasts the true
delivery date as a calibrated P10/P50/P90 range, never repeats an action, and never takes an
irreversible step without a human approval.

Deadline: Sun Dec 6, 10pm IST submit. Feature freeze Sun 3pm IST. After freeze: bug fixes only.

## Read first
- `docs/PRD.md`: full spec (contracts in section 7)
- `docs/BRAIN.md`: agent logic + the benchmark results table
- `docs/PROCURESIM.md`: simulator, personas, injection attacks, metrics, conformance
- `docs/DEMO_SCRIPT.md`: video shot list with exact demo dates and numbers
- `docs/DEVPOST.md`: submission text

## Layout
| Path | What |
|---|---|
| `src/truedate/contracts/` | Shared Pydantic contracts (models, events, forecast, scenario, keys, doccheck). LOCKED: change only additively and say so in the PR |
| `src/truedate/brain/` | Agent logic: quarantined extractor, claim-vs-proof ledger, slip-model forecaster, calibration, VoI, policy, comms, planner |
| `src/truedate/agent.py` | `truedate` benchmark agent: brain + lite write-ahead outbox |
| `src/truedate/runtime/` | Event-sourced runtime: event store, projector, outbox + effect gateway, approvals (material-change rules), scheduler, recovery, invariants. `brain_agent.py` registers `truedate_live` (brain on the runtime, what the API serves) |
| `src/truedate/api/` | FastAPI app (`app.py`), `LiveService` (`service.py`), FastMCP server (`mcp_server.py`, mounted at `/mcp`) |
| `src/truedate/sim/` | ProcureSim: clock, truth timelines, vendor bots (TemplateRenderer / LLMRenderer), PDFs, faults, world loop, Mailpit client, scenario generator + validator |
| `src/truedate/eval/` | Agent protocol + registry, baselines A/B, metrics, runner, conformance, plots |
| `src/truedate/cli.py` | `truedate demo`, `truedate explain ITEM --date D`, `truedate live` |
| `ui/` | React + Vite + Tailwind control room |
| `scenarios/` | `demo.yaml` (video), `generated/{train,calib,test}` (240), `templates/minimal.yaml` |
| `bench/` | `results/test.{md,json}`, `plots/*.png` (committed). `bench/runs/` is gitignored |
| `examples/` | Mini-Amber: an orchestrator agent calling TrueDate over MCP |

## Commands
```bash
uv venv && uv pip install -e ".[dev]"
uv run pytest -q                                           # all tests
uv run python -m truedate.eval.conformance truedate        # strict: kills, SMTP errors, zero duplicates
uv run truedate demo                                       # no key, no Docker
uv run truedate explain SWGR-1A --date 2027-03-01
uv run python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --workers 4
uv run python -m truedate.eval.plots

docker compose up -d mailpit                                       # mail server (:1025 SMTP, :8025 UI/API)
uv run uvicorn truedate.api.app:create_app --factory --port 8000   # API + MCP at http://127.0.0.1:8000/mcp/
cd ui && npm run dev                                               # http://localhost:5173
uv run python -m truedate.sim.run --scenario scenarios/demo.yaml --seconds-per-day 2   # vendor bots drive the clock
```
`make` targets exist (`make demo/api/ui/test/bench/chaos`) but `make` may be missing on Windows: use the raw commands.

## Gates before any PR
1. `uv run pytest -q` passes
2. `uv run python -m truedate.eval.conformance truedate` prints CONFORMANT
3. If you touched `brain/`, `agent.py`, `sim/` or `eval/metrics.py`: rerun the benchmark and diff `bench/results/test.md`. Numbers must not change unless the PR is meant to change them; say so explicitly if they do
4. If you touched `ui/`: `npx tsc --noEmit -p .` and `npm run build` pass

## Rules (don't break these)
- Never catch `AgentKilled` inside an agent. The world uses it to simulate kill -9
- Every outbound vendor email carries `X-TrueDate-Key` (idempotency) and `X-TrueDate-Item`. Exactly-once = write-ahead outbox + reconcile by key with `mailbox.find_by_key` after a crash
- The policy never sees raw vendor text. Only the quarantined extractor reads it; lines with instructions to an AI are dropped and flagged
- Irreversible actions (escalate, expedite fee, owner notice, resequence, vendor switch) are only proposed; they execute only with an approval (see `runtime/approvals.py` material-change rules)
- Agents only see `scenario.agent_view()`: never read truth, persona or `injection_kind`
- Honest benchmark: tune on `train`, calibrate on `calib` (`python -m truedate.brain.calibrate`), report on `test`. Don't tune against test numbers
- Vendor names in scenarios are fictional (the validator rejects real manufacturers)
- Use `mail.seq` (not `mail.id`) for "since" cursors

## Gotchas
- `pypdf` is a hard dependency: without it every vendor PDF is unreadable and the benchmark silently changes
- No Docker (or Docker's engine erroring): `winget install axllent.mailpit`, run `mailpit --listen 127.0.0.1:8025 --smtp 127.0.0.1:1025`, and start the API and sim with `MAILPIT_SMTP_HOST=127.0.0.1 MAILPIT_API=http://127.0.0.1:8025` (`.env.example` uses the Docker hostname `mailpit`)
- Mailpit canonicalizes header names (`X-Truedate-Key`); `MailpitMailbox` maps them back
- UI proxies `/api` to `http://127.0.0.1:8000` (not `localhost`: IPv6 `::1` breaks it on Windows)
- Benchmark runs are deterministic (seeded); a fresh clone reproduces `bench/results/test.md` exactly
- LLM paths (`LLMExtractor`, `LLMRenderer`, Mini-Amber `--llm`) need `ANTHROPIC_API_KEY` in `.env`. Models: `claude-sonnet-5-5` (decisions), `claude-haiku-5-5` (extraction, vendor wording)

## Conventions
- Branches: `feat/<area>`, `fix/<area>`, `chore/<area>`. Never put people's names in branch names or PR titles
- Small PRs into `main`, one topic each, with a body that says what changed, why, and how it was verified
- Docs and user-facing text: plain, direct, no em dashes
- Keep `docs/` in sync when behaviour or numbers change

## Team
Niranjan (sim, eval, brain, pitch), Subhash (runtime, API, MCP, UI), Sagar (video, specialists), Rohan (out). MSRIT, Bangalore.
