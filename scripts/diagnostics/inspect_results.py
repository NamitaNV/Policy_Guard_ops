"""Temporary detailed inspector for selected evaluation cases."""
from __future__ import annotations

import json
import sys
from pathlib import Path

WANTED = set(sys.argv[1:])
for name in ("dev.jsonl", "audit.jsonl"):
    for line in (Path("results") / name).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["case_id"] not in WANTED:
            continue
        run = row.get("run") or {}
        result = run.get("result") or {}
        print(f"\n=== {name}:{row['case_id']} ===")
        print("eval_error=", row.get("error"))
        print("run_id=", run.get("run_id"), "status=", run.get("status"), "error=", run.get("error"))
        print("answer=", result.get("answer"))
        print("route=", result.get("route"), "payment_status=", result.get("payment_status"),
              "needs_human=", result.get("needs_human"))
        print("citations=", json.dumps(result.get("citations"), ensure_ascii=False))
        print("action=", json.dumps(result.get("proposed_action"), ensure_ascii=False))
        print("budget=", json.dumps(run.get("budget"), ensure_ascii=False)[:2500])
        print("seconds=", row.get("seconds"))
