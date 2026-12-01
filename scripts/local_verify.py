"""Host-only verification harness (no Docker). Uses temporary Postgres + the supplied gateway.

This exercises the real application code but fixture-mode results are systems evidence only.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import hashlib
import pgserver
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "kit" / "data"
RESULTS = ROOT / "results"
RESULTS.mkdir(exist_ok=True)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_http(url: str, seconds: float = 40.0, procs=(), logs=()) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    details = [f"health check timed out: {url}"]
    for name, proc in procs:
        details.append(f"{name}.poll={proc.poll()}")
    for name, handle in logs:
        try:
            handle.flush()
            text = Path(handle.name).read_text(encoding="utf-8")
        except Exception as exc:
            text = f"<log unavailable: {exc}>"
        details.append(f"--- {name}.log ---\n{text[-4000:]}")
    raise RuntimeError("\n".join(details))


def run(cmd, env, cwd=ROOT, name="step") -> tuple[int, str]:
    print(f"\n=== {name} ===", flush=True)
    proc = subprocess.run(
        cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=1800
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    print(output[-12000:], flush=True)
    (RESULTS / f"local-{name}.log").write_text(
        f"$ {' '.join(str(x) for x in cmd)}\n{output}", encoding="utf-8"
    )
    return proc.returncode, output


def main() -> int:
    api_port, kit_port = free_port(), free_port()
    while api_port == kit_port:
        kit_port = free_port()
    tmp = Path(tempfile.gettempdir()) / ("policyguard-verify-" + datetime.now(timezone.utc).strftime("%H%M%S"))
    tmp.mkdir(parents=True, exist_ok=True)

    pg = pgserver.PostgresServer(tmp / "pgdata", cleanup_mode="stop")
    pg.ensure_pgdata_inited()
    pg.ensure_postgres_running()
    uri = pg.get_uri()

    real_mode = os.environ.get("POLICYGUARD_VERIFY_MODEL", "").lower() == "real"
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": uri,
            "DATA_DIR": str(DATA),
            "LLM_BASE_URL": (
                "http://127.0.0.1:11434/v1" if real_mode
                else f"http://127.0.0.1:{kit_port}/v1"
            ),
            "LLM_API_KEY": "ollama" if real_mode else "kit-model-token",
            "LLM_MODEL": "llama3.2" if real_mode else "fixture",
            "TOOL_BASE_URL": f"http://127.0.0.1:{kit_port}",
            "TOOL_API_KEY": "kit-tool-token",
            # Local Ollama is CPU-bound; the fixture gateway is effectively instant.
            "MODEL_TIMEOUT_S": "40" if real_mode else "9",
            "PROCESSING_DEADLINE_S": "70" if real_mode else "60",
            "PYTHONUNBUFFERED": "1",
        }
    )
    mode = "real" if real_mode else "fixture"
    config_text = "|".join(
        [
            mode,
            env["LLM_BASE_URL"],
            env["LLM_MODEL"],
            "temperature=0",
            "max_tokens=1200",
            f"model_timeout={env['MODEL_TIMEOUT_S']}",
            f"processing_deadline={env['PROCESSING_DEADLINE_S']}",
        ]
    )
    source_text = "".join(
        (ROOT / p).read_text(encoding="utf-8")
        for p in ("app/config.py", "app/llm.py", "app/agent.py", "app/validation.py",
                  "app/retrieval.py", "app/tools.py", "app/executor.py")
    )
    config_hash = hashlib.sha256((config_text + source_text).encode("utf-8")).hexdigest()
    (RESULTS / f"config-hash-{mode}.txt").write_text(
        f"mode={mode}\nconfig={config_text}\nsha256={config_hash}\n", encoding="utf-8"
    )
    print(f"MODE={mode} CONFIG_HASH={config_hash}", flush=True)

    procs = []
    try:
        kit_log = (tmp / "kit.log").open("w", encoding="utf-8")
        p_kit = subprocess.Popen(
            [sys.executable, str(ROOT / "kit" / "mock_gateway.py"),
             "--port", str(kit_port), "--data", str(DATA), "--db", str(tmp / "kit.sqlite")],
            cwd=ROOT, env=env, stdout=kit_log, stderr=subprocess.STDOUT,
        )
        procs.append(p_kit)
        wait_http(
            f"http://127.0.0.1:{kit_port}/healthz",
            procs=[("kit", p_kit)],
            logs=[("kit", kit_log)],
        )

        api_log = (tmp / "api.log").open("w", encoding="utf-8")
        p_api = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.api:app",
             "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=ROOT, env=env, stdout=api_log, stderr=subprocess.STDOUT,
        )
        procs.append(p_api)
        wait_http(
            f"http://127.0.0.1:{api_port}/healthz",
            procs=[("kit", p_kit), ("api", p_api)],
            logs=[("kit", kit_log), ("api", api_log)],
        )

        rc, _ = run([sys.executable, "-m", "app.seed"], env, name="seed")
        if rc:
            return rc

        failures = 0
        # Tests drive the agent/executor directly; keep the background worker
        # out of the way so it cannot claim the same test runs. In real mode,
        # only DB-free validation tests run to avoid extra model cost.
        test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
        if real_mode:
            test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests",
                        "-p", "test_validation.py", "-v"]
        rc, _ = run(test_cmd, env, name="tests")
        failures += bool(rc)

        worker_log = (tmp / "worker.log").open("w", encoding="utf-8")
        p_worker = subprocess.Popen(
            [sys.executable, "-m", "app.worker"],
            cwd=ROOT, env=env, stdout=worker_log, stderr=subprocess.STDOUT,
        )
        procs.append(p_worker)
        time.sleep(1)
        rc, _ = run([sys.executable, "check_core.py", "--api", f"http://127.0.0.1:{api_port}",
                     "--kit", f"http://127.0.0.1:{kit_port}"],
                    env, cwd=ROOT / "kit", name="check-core")
        failures += bool(rc)
        dev_out = RESULTS / ("dev.jsonl" if real_mode else "dev-fixture.jsonl")
        audit_out = RESULTS / ("audit.jsonl" if real_mode else "audit-fixture.jsonl")
        rc, _ = run([sys.executable, "evaluate.py", "--api", f"http://127.0.0.1:{api_port}",
                     "--cases", str(DATA / "dev.jsonl"), "--out", str(dev_out)],
                    env, cwd=ROOT / "kit", name="dev-" + mode)
        failures += bool(rc)
        if os.environ.get("POLICYGUARD_VERIFY_DEV_ONLY", "").lower() in ("1", "true", "yes"):
            print("\nDEV ONLY: public audit skipped", flush=True)
        else:
            rc, _ = run([sys.executable, "evaluate.py", "--api", f"http://127.0.0.1:{api_port}",
                         "--cases", str(DATA / "audit.jsonl"), "--out", str(audit_out)],
                        env, cwd=ROOT / "kit", name="audit-" + mode)
            failures += bool(rc)

        for name, handle in (("api", api_log), ("worker", worker_log), ("kit", kit_log)):
            try:
                handle.flush()
                handle.close()
                text = Path(handle.name).read_text(encoding="utf-8")
            except Exception:
                text = ""
            if text:
                (RESULTS / f"local-{name}.log").write_text(text, encoding="utf-8")
        print(f"\nLOCAL VERIFICATION {'FAILED' if failures else 'COMPLETE'} ({mode} mode)", flush=True)
        return failures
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
        pg.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
