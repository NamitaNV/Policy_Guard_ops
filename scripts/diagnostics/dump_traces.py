"""Temporary trace dumper for selected evaluation cases."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pgserver
import psycopg

TMP = Path(sys.argv[1])
CASES = sys.argv[2:]

pg = pgserver.PostgresServer(TMP / "pgdata", cleanup_mode="stop")
pg.ensure_postgres_running()
run_ids = {}
for line in (Path("results/dev.jsonl").read_text(encoding="utf-8") + Path("results/audit.jsonl").read_text(encoding="utf-8")).splitlines():
    row = json.loads(line)
    if row["case_id"] in CASES:
        run_ids[row["case_id"]] = (row.get("run") or {}).get("run_id")

with psycopg.connect(pg.get_uri()) as conn:
    for case_id, run_id in run_ids.items():
        print(f"\n=== {case_id} {run_id} ===")
        rows = conn.execute(
            "SELECT seq,type,data FROM trace_events WHERE run_id=%s ORDER BY seq", (run_id,)
        ).fetchall()
        for seq, typ, data in rows:
            print(seq, typ, json.dumps(data, default=str)[:1200])
pg.cleanup()
