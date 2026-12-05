.PHONY: demo ui setup up down api test chaos-live bench bench-all sim-live plots chaos scenarios

demo:         ## no API key, no Docker: demo scenario + one explanation
	uv run truedate demo
	uv run truedate explain SWGR-1A --date 2027-03-01

setup:        ## local dev env
	uv venv && uv pip install -e ".[dev]"

up:           ## mailpit + api
	docker compose up --build

down:
	docker compose down

ui:           ## control room on http://localhost:5173 (run `make api` in another terminal first)
	cd ui && npm install && npm run dev

api:          ## API + MCP locally (needs Mailpit: docker compose up -d mailpit)
	uv run uvicorn truedate.api.app:create_app --factory --port 8000 --reload

test:
	uv run pytest -q

scenarios:    ## generate 240 scenarios (Niranjan)
	uv run python -m truedate.sim.scenario_gen --n 240 --out scenarios/generated

bench:        ## baselines on test split -> bench/results/test.md (add truedate once registered)
	uv run python -m truedate.eval.runner --agents baseline_a baseline_b --split test --workers 4

bench-all:    ## truedate vs baselines
	uv run python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --workers 4

sim-live:     ## live vendor bots on Mailpit (demo scenario)
	uv run python -m truedate.sim.run --scenario scenarios/demo.yaml --seconds-per-day 3 --fresh

plots:        ## deck charts -> bench/plots
	uv run python -m truedate.eval.plots
	uv run python -m truedate.eval.plots --timeline scenarios/demo.yaml SWGR-1A

chaos:        ## strict conformance: kills, SMTP errors, zero duplicates
	uv run python -m truedate.eval.conformance truedate

chaos-live:   ## the served agent (brain on the event-sourced runtime): 40 scenarios x random kills -> invariants
	uv run python -m truedate.runtime.invariants --agent truedate_live --out bench/results/chaos_live.json
