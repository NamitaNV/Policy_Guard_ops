PY ?= python3

.PHONY: up seed test core eval audit help down drill

up:
	docker compose up -d --build

seed:
	docker compose run --rm seed

test:
	docker compose run --rm test

core:
	$(PY) kit/check_core.py

eval:
	$(PY) kit/evaluate.py --out results/dev.jsonl

audit:
	$(PY) kit/evaluate.py --cases kit/data/audit.jsonl --out results/audit.jsonl

help:
	@powershell -NoProfile -ExecutionPolicy Bypass -File .\HELP.ps1

down:
	docker compose down

drill:
	@powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\failure_drill.ps1
