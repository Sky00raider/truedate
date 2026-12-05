.PHONY: setup up down api test bench bench-all sim-live plots chaos scenarios

setup:        ## local dev env
	uv venv && uv pip install -e ".[dev]"

up:           ## mailpit + api
	docker compose up --build

down:
	docker compose down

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

chaos:        ## random kills + invariant checks (Subhash)
	uv run python -m truedate.runtime.invariants
