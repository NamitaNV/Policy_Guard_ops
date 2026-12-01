"""Temporary diagnostic: start the API under the same env as local_verify.py."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import pgserver

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "kit" / "data"
TMP = Path(tempfile.gettempdir()) / "policyguard-api-diag"
TMP.mkdir(parents=True, exist_ok=True)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


api_port, kit_port = free_port(), free_port()
while api_port == kit_port:
    kit_port = free_port()

pg = pgserver.PostgresServer(TMP / "pgdata", cleanup_mode="stop")
pg.ensure_pgdata_inited()
pg.ensure_postgres_running()

real_mode = os.environ.get("POLICYGUARD_VERIFY_MODEL", "").lower() == "real"
env = os.environ.copy()
env.update(
    {
        "DATABASE_URL": pg.get_uri(),
        "DATA_DIR": str(DATA),
        "LLM_BASE_URL": "http://127.0.0.1:11434/v1" if real_mode else f"http://127.0.0.1:{kit_port}/v1",
        "LLM_API_KEY": "ollama" if real_mode else "kit-model-token",
        "LLM_MODEL": "llama3.2" if real_mode else "fixture",
        "TOOL_BASE_URL": f"http://127.0.0.1:{kit_port}",
        "TOOL_API_KEY": "kit-tool-token",
        "PYTHONUNBUFFERED": "1",
    }
)

handles = []
procs = []
try:
    kit_log = (TMP / "kit.log").open("w", encoding="utf-8")
    api_log = (TMP / "api.log").open("w", encoding="utf-8")
    handles.extend([kit_log, api_log])
    procs.append(
        subprocess.Popen(
            [sys.executable, str(ROOT / "kit" / "mock_gateway.py"), "--port", str(kit_port),
             "--data", str(DATA), "--db", str(TMP / "kit.sqlite")],
            cwd=ROOT, env=env, stdout=kit_log, stderr=subprocess.STDOUT,
        )
    )
    procs.append(
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1",
             "--port", str(api_port)],
            cwd=ROOT, env=env, stdout=api_log, stderr=subprocess.STDOUT,
        )
    )
    print(f"mode={'real' if real_mode else 'fixture'} api_port={api_port} kit_port={kit_port}", flush=True)
    for i in range(30):
        time.sleep(1)
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{api_port}/healthz", timeout=1) as r:
                print(f"HEALTHY status={r.status} after={i + 1}s body={r.read()[:100]!r}", flush=True)
                break
        except Exception:
            pass
    else:
        print("HEALTH TIMEOUT", flush=True)
    for name, p in zip(("kit", "api"), procs):
        print(f"{name}: poll={p.poll()}", flush=True)
    for handle in handles:
        handle.flush()
        print(f"--- {Path(handle.name).name} ---", flush=True)
        print(Path(handle.name).read_text(encoding="utf-8")[-4000:], flush=True)
finally:
    for p in reversed(procs):
        try:
            p.terminate()
        except Exception:
            pass
    for p in reversed(procs):
        try:
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    for h in handles:
        try:
            h.close()
        except Exception:
            pass
    pg.cleanup()
