.PHONY: setup up down test bench chaos scenarios

setup:        ## local dev env
	uv venv && uv pip install -e ".[dev]"

up:           ## mailpit + api
	docker compose up --build

down:
	docker compose down

test:
	uv run pytest -q

scenarios:    ## generate 240 scenarios (Niranjan)
	uv run python -c "from truedate.sim.scenario_gen import generate; generate()"

bench:        ## run all agents on test split + metrics (Niranjan)
	uv run python -c "from truedate.eval.runner import run; [run(a) for a in ('truedate','baseline_a','baseline_b')]"

chaos:        ## random kills + invariant checks (Subhash)
	uv run python -m truedate.runtime.invariants
