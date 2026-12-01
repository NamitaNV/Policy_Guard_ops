# Result artifacts

Read this file before quoting any number. Fixture mode is systems evidence only; it is never live-AI evidence.

## Declared final runs

| File | Meaning |
| --- | --- |
| `config-hash-real.txt` | Frozen real config, hash `d6c9df7a479469eba1b1a6281a17382d4f2c87dcc951925374f6e96a6567502b`. |
| `dev.jsonl` | Declared final real development run: **8/16**. |
| `audit.jsonl` | Declared final real public audit: **11/12**. Run once after freezing the config; not reruned. |
| `local-check-core.log` | Final real smoke checks: **14/14**. |
| `local-tests.log` | Final real-mode DB-free validation tests: **6/6**. |
| `local-dev-real.log`, `local-audit-real.log` | Final real evaluation console logs. |

## Fixture systems evidence

| File | Meaning |
| --- | --- |
| `config-hash-fixture.txt` | Fixture config, hash `643528f77a568fc9b8852c6e75f20edb44879db43daabd1375b43ec1fd1646b9`. |
| `dev-fixture.jsonl` | **16/16** deterministic development run, most recently produced by the container HELP run. |
| `audit-fixture.jsonl` | **12/12** deterministic audit-shaped run, produced by the container audit replay. |
| `container-help.log` | Full container HELP run: build, health, seed, 12/12 tests, 14/14 smoke checks, 16/16 fixture dev. |
| `container-audit-fixture.log` | Container fixture audit-shaped run: 12/12. |
| `failure-drill.log` | Container fixture failure/recovery replay: worker kill/restart after `commit_then_disconnect`; one effect and action completed. |
| `local-dev-fixture.log`, `local-audit-fixture.log` | Earlier host harness fixture evaluation console logs. |
| `local-seed.log`, `local-api.log`, `local-kit.log`, `local-worker.log` | Host harness service logs from the declared real run. |

## Retained failures and tuning — not declared results

| File | Meaning |
| --- | --- |
| `audit-real-attempt1.jsonl` | First real public audit: failed before config freeze; retained instead of overwritten. |
| `dev-real-attempt1.jsonl`, `dev-real-attempt2.jsonl`, `dev-real-attempt3.jsonl` | Earlier real development attempts with 9-second timeouts, tool loops or un-pinned model fields. |
| `config-hash-real-attempt1.txt`, `config-hash-real-attempt2.txt`, `config-hash-real-attempt3.txt`, `config-hash-real-timeout9.txt` | Config hashes for those attempts. |
| `real-attempt1-check-core.log`, `real-attempt2-check-core.log`, `real-attempt3-check-core.log`, `real-attempt4-check-core.log` | Failed or pre-final smoke-check logs. |

A dev-only check under the final hash reached 13/16 before the declared run, but it was not saved as a separate file and is **not** claimed. The retained declared `dev.jsonl` is 8/16.

## Trace evidence

The final real trace database was written to `C:\Users\namit\AppData\Local\Temp\policyguard-verify-150922` by `scripts/local_verify.py`. `scripts/diagnostics/trace_stats.py` and `scripts/diagnostics/dump_traces.py` can read a retained copy of that temporary PostgreSQL data directory. Tokens and latency totals from those traces are recorded in `EVAL.md`; the temp directory may not survive a machine cleanup.
