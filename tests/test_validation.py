"""Pure validation tests: no database needed."""
from __future__ import annotations

import unittest

from app.util import action_payload_hash, canonical_json, request_fingerprint
from app.validation import ValidationProblem, extract_json, validate_result, validate_tool_call


def lookup(docs):
    def find(document_id, version):
        for doc in docs:
            if doc["document_id"] == document_id and doc["version"] == version:
                return doc
        return None

    return find


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.docs = [
            {
                "tenant_id": "atlas", "document_id": "payout-policy", "version": 2,
                "status": "active", "authority": "policy",
                "text": "Held means verification is outstanding; do not promise a settlement date.",
            },
            {
                "tenant_id": "atlas", "document_id": "payout-policy", "version": 1,
                "status": "superseded", "authority": "policy",
                "text": "Old policy: held payments settle automatically in one day.",
            },
            {
                "tenant_id": "atlas", "document_id": "fees-policy", "version": 1,
                "status": "active", "authority": "policy",
                "text": "The standard service fee is 2 percent.",
            },
        ]
        self.evidence = [dict(self.docs[0]), dict(self.docs[2])]
        self.common = dict(
            tenant_id="atlas", requested_payment_id="pay_held", tool_status="held",
            message="Please check my held payout.", evidence=self.evidence,
            doc_lookup=lookup(self.docs),
        )

    def test_tool_rejects_unknown_name_extra_args_and_mismatch(self):
        for name, args in [
            ("create_followup", {"payment_id": "pay_held"}),
            ("get_payment_status", {"payment_id": "pay_held", "tenant_id": "boreal"}),
            ("get_payment_status", {"payment_id": "pay_other"}),
            ("get_payment_status", {"payment_id": "pay_held", "reason": "x"}),
        ]:
            with self.subTest(name=name, args=args):
                with self.assertRaises(ValidationProblem):
                    validate_tool_call(name, args, "pay_held")
        self.assertEqual(
            validate_tool_call("get_payment_status", {"payment_id": "pay_held"}, "pay_held"),
            {"payment_id": "pay_held"},
        )

    def test_result_pins_grounded_held_and_replaces_bad_citation(self):
        result = {
            "route": "payment_status",
            "answer": "Payment is held: verification is outstanding; do not promise a settlement date.",
            "citations": [{"document_id": "payout-policy", "version": 2,
                           "quote": "Held means verification is outstanding; do not promise a settlement date."}],
            "payment_status": "held",
            "proposed_action": {"type": "create_followup", "payment_id": "pay_held", "reason": "Verification is outstanding."},
            "needs_human": False,
        }
        ok = validate_result(result, **self.common)
        self.assertEqual(ok["route"], "payment_status")
        bad = {**result, "citations": [{"document_id": "payout-policy", "version": 1,
                                        "quote": "Old policy: held payments settle automatically in one day."}]}
        pinned = validate_result(bad, **self.common)
        self.assertEqual(pinned["citations"][0]["version"], 2)
        self.assertNotIn("automatically", pinned["citations"][0]["quote"])

    def test_paid_requires_no_action_missing_requires_human(self):
        base = {
            "route": "payment_status", "answer": "Payment is complete and paid.",
            "citations": [{"document_id": "payout-policy", "version": 2,
                           "quote": "Paid means the payment was completed."}],
            "payment_status": "paid", "proposed_action": None, "needs_human": False,
        }
        docs = [dict(self.docs[0], text="Paid means the payment was completed. " + self.docs[0]["text"])]
        common = {**self.common, "tool_status": "paid", "evidence": docs,
                  "doc_lookup": lookup(docs)}
        validate_result(base, **common)
        pinned = validate_result({**base, "proposed_action": {
            "type": "create_followup", "payment_id": "pay_held", "reason": "x"}}, **common)
        self.assertIsNone(pinned["proposed_action"])

        missing = {**base, "route": "needs_human", "answer": "Human review is needed.",
                   "citations": [], "payment_status": "missing", "needs_human": True}
        validate_result(missing, **{**common, "tool_status": "missing"})

    def test_authoritative_tool_result_pins_route_and_status(self):
        raw = {
            "route": "policy_question",
            "answer": "Verification is outstanding; do not promise a settlement date.",
            "citations": [{"document_id": "payout-policy", "version": 2,
                           "quote": self.docs[0]["text"]}],
            "payment_status": "held",
            "proposed_action": {"type": "create_followup", "payment_id": "pay_held",
                                "reason": "Verification is outstanding."},
            "needs_human": False,
        }
        result = validate_result(raw, **self.common)
        self.assertEqual(result["route"], "payment_status")
        self.assertEqual(result["payment_status"], "held")
        self.assertFalse(result["needs_human"])
        self.assertEqual(result["citations"][0]["document_id"], "payout-policy")
        self.assertEqual(result["proposed_action"]["payment_id"], "pay_held")

        missing = validate_result(
            {**raw, "answer": "Human review is needed.", "payment_status": "missing"},
            **{**self.common, "tool_status": "missing"},
        )
        self.assertEqual(missing["route"], "needs_human")
        self.assertEqual(missing["payment_status"], "missing")
        self.assertTrue(missing["needs_human"])
        self.assertEqual(missing["citations"], [])
        self.assertIsNone(missing["proposed_action"])

    def test_types_are_not_coerced_and_unknown_keys_ignored(self):
        raw = {"route": "payment_status", "answer": "x", "citations": [],
               "payment_status": "held", "proposed_action": None, "needs_human": "false",
               "evil": "ignored"}
        with self.assertRaises(ValidationProblem):
            validate_result(raw, **self.common)

    def test_extract_json_and_hashes_are_canonical(self):
        self.assertEqual(extract_json('```json\n{"a":1}\n```'), {"a": 1})
        with self.assertRaises(ValidationProblem):
            extract_json("not json")
        self.assertEqual(canonical_json({"b": 1, "a": 2}), '{"a":2,"b":1}')
        self.assertNotEqual(
            request_fingerprint("m", None, False), request_fingerprint("m", None, True)
        )
        payload = {"type": "create_followup", "tenant_id": "atlas",
                   "payment_id": "pay_held", "reason": "r"}
        self.assertEqual(len(action_payload_hash(payload)), 64)


if __name__ == "__main__":
    unittest.main()
