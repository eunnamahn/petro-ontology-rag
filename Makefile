.PHONY: test lint bench

test:
	python -m pytest -q

lint:
	ruff check src tests scripts

bench:
	python scripts/make_pilot_v0.py > benchmark/pilot_v0.jsonl
