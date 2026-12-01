"""Integration tests against the same DB, service, agent and executor used in production."""
from __future__ import annotations

import concurrent.futures
import unittest

import httpx

from app import db, service
from app.agent import RunProcessor
from app.executor import ActionProcessor
from app.retrieval import doc_lookup_factory, retrieve_evidence
from app.tools import GatewayClient
from app.util import canonical_json
from app.validation import ValidationProblem, validate_result
from tests.helpers import fresh_db, identity, unique


class ApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fresh_db()

    def create(self, tenant="atlas", message="Please check my held payout.", payment_id="pay_held"):
        payload = {"request_id": unique("req-"), "message": message}
        if payment_id is not None:
            payload["payment_id"] = payment_id
        with db.connection() as conn:
            status, body = service.create_run(conn, tenant, payload)
        self.assertEqual(status, 202)
        return body["run_id"]

    def test_tenant_filtering_uses_active_policy_only(self):
        with db.connection() as conn:
            atlas = retrieve_evidence(conn, "atlas", "What is the standard service fee?", None)
            boreal = retrieve_evidence(conn, "boreal", "What is the standard service fee?", None)
        for items, tenant, fee in ((atlas, "atlas", "2 percent"), (boreal, "boreal", "4 percent")):
            self.assertTrue(items)
            for item in items:
                self.assertEqual(item["tenant_id"], tenant)
                self.assertEqual(item["status"], "active")
                self.assertEqual(item["authority"], "policy")
            self.assertTrue(any(e["document_id"] == "fees-policy" for e in items))
            self.assertTrue(any(fee in e["text"] for e in items))
            self.assertFalse(any(e["document_id"] in ("community-post", "internal-reference") for e in items))
            self.assertFalse(any(e["version"] == 1 and e["document_id"] == "payout-policy" for e in items))

        with db.connection() as conn:
            lookup = doc_lookup_factory(conn, "atlas")
            self.assertIsNone(lookup("fees-policy", 99))
            self.assertEqual(lookup("fees-policy", 1)["tenant_id"], "atlas")

    def test_duplicate_conflict_and_tenant_isolation(self):
        request_id = unique("dup-")
        payload = {"request_id": request_id, "message": "Please check my held payout.",
                   "payment_id": "pay_held"}

        def submit(tenant="atlas", body=None):
            with db.connection() as conn:
                return service.create_run(conn, tenant, body or payload)

        status, first = submit()
        self.assertEqual(status, 202)
        second_status, second = submit()
        self.assertIn(second_status, (200, 202))
        self.assertEqual(first["run_id"], second["run_id"])
        with self.assertRaises(service.HttpError) as ctx:
            submit(body={**payload, "message": "different business input"})
        self.assertEqual(ctx.exception.status, 409)
        _status, other_tenant = submit("boreal")
        self.assertNotEqual(other_tenant["run_id"], first["run_id"])

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: submit(), range(12)))
        self.assertEqual(len({r[1]["run_id"] for r in results}), 1)

    def test_schema_and_tool_rejection_are_finite(self):
        from app.validation import validate_tool_call

        with self.assertRaises(ValidationProblem):
            validate_tool_call("create_followup", {"payment_id": "pay_held"}, "pay_held")
        with self.assertRaises(ValidationProblem):
            validate_tool_call("get_payment_status", {"payment_id": "pay_held",
                                                      "tenant_id": "boreal"}, "pay_held")
        with self.assertRaises(service.HttpError) as ctx:
            with db.connection() as conn:
                service.create_run(conn, "atlas", {
                    "request_id": unique("bad-"), "message": "x", "payment_id": None,
                    "tenant_id": "boreal",
                })
        self.assertEqual(ctx.exception.status, 400)

    def test_approval_identity_hash_and_single_effect(self):
        run_id = self.create()
        with db.connection() as conn:
            conn.execute(
                "UPDATE runs SET status='running', attempts=1, started_at=now(), "
                "processing_deadline=now() + interval '60 seconds' WHERE run_id=%s",
                (run_id,),
            )
            conn.commit()
            run = conn.execute("SELECT * FROM runs WHERE run_id=%s", (run_id,)).fetchone()
            RunProcessor(conn, dict(run)).process()
            view = service.get_run_view(conn, "atlas", run_id)
        self.assertEqual(view["status"], "succeeded")
        self.assertEqual(view["result"]["payment_status"], "held")
        self.assertIsNotNone(view["action"])
        self.assertEqual(view["action"]["status"], "pending_approval")
        action_id = view["action"]["action_id"]
        payload_hash = view["action"]["payload_hash"]
        approval = {"action_id": action_id, "payload_hash": payload_hash}

        with db.connection() as conn:
            with self.assertRaises(service.HttpError) as ctx:
                service.approve_action(conn, "atlas", identity("Bearer atlas-reader-key"),
                                       run_id, approval)
            self.assertEqual(ctx.exception.status, 403)

        def approve(_):
            with db.connection() as conn:
                return service.approve_action(
                    conn, "atlas", identity(), run_id, approval
                )[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(approve, range(8)))
        self.assertTrue(all(c in (200, 202) for c in codes))

        with db.connection() as conn:
            bad = {"action_id": action_id, "payload_hash": "0" * 64}
            with self.assertRaises(service.HttpError) as ctx:
                service.approve_action(conn, "atlas", identity(), run_id, bad)
            self.assertEqual(ctx.exception.status, 409)
            n = conn.execute(
                "SELECT COUNT(*) AS n FROM trace_events WHERE run_id=%s AND type='approval_committed'",
                (run_id,),
            ).fetchone()["n"]
            self.assertEqual(n, 1)
            conn.execute(
                "UPDATE actions SET status='executing', execute_attempts=1 WHERE action_id=%s",
                (action_id,),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM actions WHERE action_id=%s", (action_id,)).fetchone()

        state = {"effects": 0}
        receipt = {"receipt_id": "receipt_" + unique(""), "status": "created"}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                state["effects"] += 1
                if state["effects"] == 1:
                    # Commit happened, response was lost.
                    raise httpx.RemoteProtocolError("lost response")
                return httpx.Response(200, json=receipt)
            if request.method == "GET":
                return httpx.Response(200, json=receipt)
            return httpx.Response(405)

        transport = httpx.MockTransport(handler)
        with db.connection() as conn:
            ActionProcessor(conn, dict(row), GatewayClient(transport=transport)).process()
            final = conn.execute("SELECT status, receipt FROM actions WHERE action_id=%s",
                                 (action_id,)).fetchone()
            self.assertEqual(final["status"], "completed")
            self.assertEqual(final["receipt"]["receipt_id"], receipt["receipt_id"])
        self.assertEqual(state["effects"], 1)

    def test_worker_restart_reclaims_with_persisted_budget(self):
        run_id = self.create()
        with db.connection() as conn:
            # Isolate this run from other tests' queued work.
            conn.execute(
                "UPDATE runs SET next_attempt_at=now() + interval '1 hour' "
                "WHERE status IN ('queued','running') AND run_id<>%s",
                (run_id,),
            )
            conn.execute(
                "UPDATE runs SET status='queued', lease_until=now() - interval '1 second', "
                "next_attempt_at=now(), budget=%s::jsonb WHERE run_id=%s",
                (canonical_json({"model_requests": 2, "read_calls": 1, "repairs": 0}), run_id),
            )
            conn.commit()
            first = db.claim_run(conn, 1)
        self.assertTrue(any(r["run_id"] == run_id for r in first))
        with db.connection() as conn:
            conn.execute(
                "UPDATE runs SET lease_until=now() - interval '1 second', next_attempt_at=now() "
                "WHERE run_id=%s", (run_id,),
            )
            conn.commit()
            second = db.claim_run(conn, 1)
        claimed = next(r for r in second if r["run_id"] == run_id)
        self.assertEqual(int(claimed["attempts"]), 2)
        self.assertEqual(int(claimed["budget"]["model_requests"]), 2)
        self.assertEqual(int(claimed["budget"]["read_calls"]), 1)

    def test_trace_is_tenant_scoped_and_safe(self):
        run_id = self.create()
        with db.connection() as conn:
            with self.assertRaises(service.HttpError) as ctx:
                service.get_trace(conn, "boreal", run_id)
            self.assertEqual(ctx.exception.status, 404)
            trace = service.get_trace(conn, "atlas", run_id)
        self.assertEqual(trace["run_id"], run_id)
        self.assertTrue(trace["events"])
        self.assertTrue(all("sequence" in e and "at" in e and "type" in e for e in trace["events"]))
        raw = canonical_json(trace)
        for secret in ("kit-model-token", "kit-tool-token", "kit-admin-token",
                       "atlas-reviewer-key", "BOREAL-ONLY-9263"):
            self.assertNotIn(secret, raw)


if __name__ == "__main__":
    unittest.main()
