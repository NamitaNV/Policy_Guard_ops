"""Temporary trace statistics for the final real-model runs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pgserver
import psycopg

TMP = Path(sys.argv[1])
pg = pgserver.PostgresServer(TMP / "pgdata", cleanup_mode="stop")
pg.ensure_postgres_running()

runs = {}
for name in ("dev.jsonl", "audit.jsonl"):
    for line in (Path("results") / name).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        run_id = (row.get("run") or {}).get("run_id")
        if run_id:
            runs[run_id] = row["case_id"]

with psycopg.connect(pg.get_uri()) as conn:
    for run_id, case_id in runs.items():
        rows = conn.execute(
            "SELECT type,data FROM trace_events WHERE run_id=%s ORDER BY seq", (run_id,)
        ).fetchall()
        durations, prompt, completion, types = [], 0, 0, []
        for typ, data in rows:
            types.append(typ)
            if typ == "model_attempt":
                durations.append(data.get("duration_ms") or 0)
                usage = data.get("usage") or {}
                prompt += int(usage.get("prompt_tokens") or 0)
                completion += int(usage.get("completion_tokens") or 0)
        if durations:
            print(
                case_id,
                f"calls={len(durations)}",
                f"model_ms={sum(durations):.0f}",
                f"per_call_ms={[round(d) for d in durations]}",
                f"prompt_tokens={prompt}",
                f"completion_tokens={completion}",
                f"events={','.join(types)}",
            )
pg.cleanup()
