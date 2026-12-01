# Diagnostics (one-off, not production)

These scripts were used while investigating real-model failures and collecting evidence. They are **not** part of the application, the freeze hash, or the public audit. The supported verification entry points are `scripts/local_verify.py` and `scripts/failure_drill.ps1`.

| Script | Use |
| --- | --- |
| `diag_api.py` | Start API + gateway with a temporary Postgres and print health/log tails. |
| `probe_model_latency.py` | Time the local model with the real system prompt and tools on/off. |
| `probe_outputs.py` | Print raw model JSON for selected cases after a simulated authoritative tool result. |
| `summarize_results.py` | Compact pass/fail summary of `results/dev.jsonl` and `results/audit.jsonl`. |
| `dump_traces.py` | Dump trace events for selected case IDs from a retained temp Postgres data directory. |
| `inspect_results.py` | Print detailed final fields for selected evaluation cases. |
| `trace_stats.py` | Sum model calls, tokens and latency from trace events for the final runs. |

Several scripts take a temporary PostgreSQL data directory as their first argument, for example:

```powershell
python scripts/diagnostics/trace_stats.py 'C:\Users\namit\AppData\Local\Temp\policyguard-verify-150922'
```

That directory is machine-local and may have been cleaned up. The conclusions drawn from it are recorded in `EVAL.md`.
