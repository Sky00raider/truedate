.PHONY: setup up down test bench bench-all sim-live chaos scenarios

setup:        ## local dev env
	uv venv && uv pip install -e ".[dev]"

up:           ## mailpit + api
	docker compose up --build

down:
	docker compose down

test:
	uv run pytest -q

scenarios:    ## generate 240 scenarios (Niranjan)
	uv run python -m truedate.sim.scenario_gen --n 240 --out scenarios/generated

bench:        ## baselines on test split -> bench/results/test.md (add truedate once registered)
	uv run python -m truedate.eval.runner --agents baseline_a baseline_b --split test --workers 4

bench-all:    ## truedate vs baselines
	uv run python -m truedate.eval.runner --agents truedate baseline_a baseline_b --split test --workers 4

sim-live:     ## live vendor bots on Mailpit
	uv run python -m truedate.sim.run --scenario scenarios/example_dh2_swgr_optimist.yaml --seconds-per-day 3

chaos:        ## random kills + invariant checks (Subhash)
	uv run python -m truedate.runtime.invariants
