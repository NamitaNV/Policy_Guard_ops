# PolicyGuard Ops

A small, tenant-scoped operations agent. It retrieves only the authenticated tenant's **active policy**, uses a real OpenAI-compatible model to choose and use a read tool, validates every structured result, and proposes a follow-up that a same-tenant reviewer must approve before any external effect.

## Status and honesty

- **Time spent so far:** roughly 1–2 focused hours of implementation in this session. The 20-hour clock starts after model-access preflight and written recruiter confirmation, so no timer is claimed here.
- **Host fallback verification:** `python scripts/local_verify.py` ran the real application code against a temporary PostgreSQL (`pgserver`) and the supplied gateway because Docker was not available when the declared real runs were made. Fixture mode: **12/12 tests**, **14/14 smoke checks**, **16/16 dev**, **12/12 audit** — systems evidence only. Real Ollama `llama3.2`: **6/6 DB-free validation tests**, **14/14 smoke checks**, **8/16 dev**, **11/12 declared public audit**. Full details and frozen hash are in `EVAL.md`.
- **Container verification:** after Docker/WSL was fixed, `HELP.ps1` passed build, health, seed, **12/12 tests**, **14/14 smoke checks** and **16/16 fixture dev** (`results/container-help.log`); the fixture audit replay is **12/12** (`results/audit-fixture.jsonl`, `results/container-audit-fixture.log`). The failure/recovery drill passed with **one external effect** and the action completed after the worker crash (`results/failure-drill.log`). These are systems evidence only; the declared real audit was not rerun after config freeze.
- **Do not read fixture output as AI evidence.** The shipped fixture is a deterministic orchestration test only.

## Machine used

Windows 11 Home, Python 3.12.6, Intel i7-13620H (10 cores / 16 logical), 15.7 GB RAM, 48.8 GB free on C:. Meets the supplied preflight minimum. Docker/WSL was initially the missing piece and is now fixed; Ollama with `llama3.2` is installed locally and can serve as a real (local) model.

## Install Docker (then reopen PowerShell)

Docker Desktop was installed on this host, but its engine could not start until WSL2 was installed. See `docs/DOCKER_INSTALL.md` for the exact WSL-first recovery steps. In short: run `wsl --install` in an **administrator** PowerShell, reboot, start Docker Desktop, then reopen PowerShell.

Option A — Docker Desktop installer from <https://www.docker.com/products/docker-desktop/>, accept defaults, ensure WSL2 is enabled, then reopen PowerShell and run `docker --version` and `docker compose version`.

Option B — winget in an elevated PowerShell:

```powershell
winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
```

After installation, start Docker Desktop once and confirm the engine is running.

## Run

```powershell
copy .env.example .env        # Windows cmd; Linux/macOS: cp .env.example .env
docker compose up -d --build
curl http://localhost:8091/healthz
curl http://localhost:8090/healthz
make seed                       # idempotent; safe after fixture facts change
make test                       # application tests inside containers
python3 kit/check_core.py                                             # public smoke checks (fixture mode)
python3 kit/evaluate.py --out results/dev-fixture.jsonl
python3 kit/evaluate.py --cases kit/data/audit.jsonl --out results/audit-fixture.jsonl
```

Those evaluation outputs are **fixture systems evidence**. Do not overwrite `results/dev.jsonl` or `results/audit.jsonl`; those are the declared real artifacts.

If `python3` is not the host Python launcher, use `make core PY=python`, `make eval PY=python`, etc. On Windows without GNU make, a `make.cmd` shim in this folder supports the same target names (`make seed`, `make test`, ...) from the project directory; it still requires Docker Compose on PATH.

Host-only fallback used for the retained real evidence (containers are verified only in fixture mode):

```powershell
python scripts/local_verify.py                                      # fixture
$env:POLICYGUARD_VERIFY_MODEL='real'; python scripts/local_verify.py # declared real run
```

Set `POLICYGUARD_VERIFY_DEV_ONLY=1` for dev-only tuning. Do not rerun the public audit after freezing config; `results/audit.jsonl` is the single declared real audit and `results/README.md` lists retained failed/tuned artifacts.

For a real local model with Ollama, edit `.env` before startup:

```
LLM_BASE_URL=http://host.docker.internal:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=llama3.2
```

Start Ollama (`ollama serve`) and pull the model (`ollama pull llama3.2`) first. On Linux replace `host.docker.internal` with `172.17.0.1` or add `extra_hosts`.

## Architecture and guarantees

- **API** (`app/api.py`, FastAPI): auth from `auth_tokens`, strict JSON schemas, tenant from token only, body limits, 202 only after durable insert. Routes: `/healthz`, `POST /v1/runs`, `GET /v1/runs/{id}`, `POST /v1/runs/{id}/approve`, `GET /v1/runs/{id}/trace`.
- **Worker** (`app/worker.py`): claims runs and approved actions from PostgreSQL with `FOR UPDATE SKIP LOCKED`, 20-second leases with heartbeat, reclaim within 30 seconds after a crash. Independently restartable; scale with `docker compose up -d --scale worker=2`.
- **Agent** (`app/agent.py`): bounded state machine — max 6 model requests, 3 read-tool calls, 1 malformed-output repair. The declared real run used a 40-second model timeout and 70-second active deadline (defaults are 9/60; both are env-configurable). Budgets are persisted in `runs.budget` so a restart cannot reset the loop. Tools are validated for exact name and arguments, tenant is injected server-side, and no tool is offered after the authoritative payment read. Route, payment status, action eligibility and the governing payout citation are pinned from authoritative sources before model prose is published.
- **Evidence** (`app/retrieval.py`): SQL filter `tenant_id + status='active' + authority='policy'`; superseded, reference and untrusted documents are never put in model context. Citations are checked as exact substrings of the stored active document at the stated version.
- **Approval** (`app/service.py`, `app/executor.py`): proposal is frozen into the action row at commit time with SHA-256 of `json.dumps({"type","tenant_id","payment_id","reason","schema":"policyguard-action-v1"}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`. Only a same-tenant reviewer can approve; approval is committed before 202. Execution uses one stable `Idempotency-Key` (`pg-` + SHA-256 of tenant/action/payment) and reconciles lost responses through the gateway read endpoint. Paid/missing payments are refused by application policy before the external call.
- **UI** (`GET /ui`, `app/ui.py`): a minimal page that submits requests, shows evidence and status, approves the exact displayed proposal and shows the receipt, using only the documented API and the same bearer token.
- **Trace** (`app/db.py`): per-run ordered events with retrieval IDs/versions, model attempt counts and usage, validated tool arguments and statuses, validation decisions, approval identity/role, external key and receipt. No tokens, DB URLs, keys or chain-of-thought are stored.

## HELP automation

Typing **HELP** in the agent session runs `HELP.ps1` (or `make help`) and then reports what passed, what failed and what remains. In fixture mode the evaluation is written to `results/dev-fixture.jsonl` and labelled as a systems test, never as an AI result. See `HELP.md`.

## Layout

`app/` application code, `tests/` production-function tests, `kit/` unchanged supplied fixtures, `docs/` drill and Docker notes, `scripts/local_verify.py` (host verifier), `scripts/failure_drill.ps1` (container replay), `scripts/diagnostics/` (labelled one-off probes), `EVAL.md`, `DESIGN.md`, `AI_USAGE.md`, `results/README.md` (artifact inventory).
"# Policy_Guard_ops" 
