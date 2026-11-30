.PHONY: test lint bench endpoint demo

test:
	python -m pytest -q

lint:
	ruff check src tests scripts

bench:
	python scripts/make_pilot_v0.py > benchmark/pilot_v0.jsonl

endpoint:
	docker compose up -d --build --wait fuseki
	python -m petropi.ontology.endpoint

demo:
	streamlit run src/petropi/demo/app.py
