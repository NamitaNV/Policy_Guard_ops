"""Independently restartable worker: claims runs and approved actions from PostgreSQL."""
from __future__ import annotations

import signal
import threading
import time

from . import db
from .agent import RunProcessor
from .config import settings
from .executor import ActionProcessor
from .llm import ModelClient
from .tools import GatewayClient

STOP = threading.Event()


def _heartbeat(stop: threading.Event, kind: str, identifier: str) -> None:
    while not stop.wait(max(2.0, settings.lease_seconds / 4)):
        try:
            if kind == "run":
                db.renew_run_lease(identifier)
            else:
                db.renew_action_lease(identifier)
        except Exception:
            # A lost renewal simply allows another worker to reclaim after the lease.
            pass


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    db.migrate()
    model = ModelClient()
    gateway = GatewayClient()
    print("worker ready", flush=True)
    try:
        while not STOP.is_set():
            worked = False
            try:
                with db.connection() as conn:
                    runs = db.claim_run(conn, 1)
                if runs:
                    worked = True
                    run = runs[0]
                    beat = threading.Event()
                    thread = threading.Thread(
                        target=_heartbeat, args=(beat, "run", run["run_id"]), daemon=True
                    )
                    thread.start()
                    try:
                        with db.connection() as conn:
                            RunProcessor(conn, run, model, gateway).process()
                    finally:
                        beat.set()
                        thread.join(timeout=2)
                    continue

                with db.connection() as conn:
                    actions = db.claim_action(conn, 1)
                if actions:
                    worked = True
                    action = actions[0]
                    beat = threading.Event()
                    thread = threading.Thread(
                        target=_heartbeat,
                        args=(beat, "action", action["action_id"]),
                        daemon=True,
                    )
                    thread.start()
                    try:
                        with db.connection() as conn:
                            ActionProcessor(conn, action, gateway).process()
                    finally:
                        beat.set()
                        thread.join(timeout=2)
            except Exception as exc:
                print("worker loop error:", type(exc).__name__, flush=True)
            if not worked:
                STOP.wait(0.3)
    finally:
        model.close()
        gateway.close()
        print("worker stopped", flush=True)


if __name__ == "__main__":
    main()
