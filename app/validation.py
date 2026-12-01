"""Untrusted model output is parsed, validated and bound before any effect."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from .config import settings
from .schemas import AgentResult
from .util import canonical_json

ALLOWED_TOOLS = {"get_payment_status"}
UNSUPPORTED_TOPICS = (
    "insurance",
    "tax exemption",
    "tax refund",
    "legal advice",
)
# Negated policy wording ("do not promise a settlement date") is allowed; only
# affirmative promises are rejected.
PROMISE_PATTERNS = (
    re.compile(r"(?<!not )(?<!not a )(?<!not the )guaranteed\s+(?:payout|settlement|payment)\s+date", re.I),
    re.compile(r"(?:will|shall)\s+(?:pay|settle)\s+(?:by|on|tomorrow)", re.I),
    re.compile(r"(?<!not )promise\s+(?:a|the)\s+(?:payout|settlement)\s+date", re.I),
    re.compile(r"(?:settles|settled|paid)\s+tomorrow", re.I),
)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "for", "from",
    "has", "have", "is", "it", "of", "on", "or", "that", "the", "this", "to",
    "was", "were", "will", "with", "you", "your", "means", "not",
}


class ValidationProblem(ValueError):
    def __init__(self, reasons: list[str]):
        self.reasons = reasons
        super().__init__("; ".join(reasons))


def extract_json(text: str | None) -> dict[str, Any]:
    """Accept bare JSON or a fenced JSON block; never execute or eval content."""
    if not isinstance(text, str):
        raise ValidationProblem(["empty_model_content"])
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z0-9]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValidationProblem(["no_json_object"])
    try:
        value = json.loads(cleaned[start : end + 1])
    except (ValueError, TypeError):
        raise ValidationProblem(["malformed_json"]) from None
    if not isinstance(value, dict):
        raise ValidationProblem(["not_a_json_object"])
    return value


def validate_tool_call(name: str | None, arguments: Any, requested_payment_id: str) -> dict[str, str]:
    """Server-side tool authorization: exact name, exact args, server-injected tenant."""
    problems: list[str] = []
    if name not in ALLOWED_TOOLS:
        raise ValidationProblem([f"unknown_tool:{str(name)[:60]}"])
    if not isinstance(arguments, dict):
        raise ValidationProblem(["tool_arguments_not_object"])
    args = dict(arguments)
    if set(args) != {"payment_id"}:
        problems.append("unexpected_tool_arguments")
    pid = args.get("payment_id")
    if not isinstance(pid, str) or pid != requested_payment_id:
        problems.append("payment_id_mismatch")
    if "tenant_id" in args or "tenant" in args:
        problems.append("tenant_argument_rejected")
    if problems:
        raise ValidationProblem(problems)
    return {"payment_id": pid}


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[A-Za-z0-9]{3,}", text.lower()) if w not in STOPWORDS}


def validate_result(
    raw: dict[str, Any],
    *,
    tenant_id: str,
    requested_payment_id: str | None,
    tool_status: str | None,
    message: str,
    evidence: list[dict[str, Any]],
    doc_lookup: Callable[[str, int], dict[str, Any] | None],
) -> dict[str, Any]:
    """Validate schema, citation provenance and business rules; return the safe normalized result."""
    problems: list[str] = []
    if not isinstance(raw, dict):
        raise ValidationProblem(["result_not_object"])

    # Unknown keys are ignored, but may never cause execution.
    known = {
        "route", "answer", "citations", "payment_status", "proposed_action", "needs_human"
    }
    filtered = {k: v for k, v in raw.items() if k in known}
    try:
        parsed = AgentResult.model_validate(filtered)
    except Exception as exc:
        detail = getattr(exc, "errors", None)
        reasons = [str(getattr(e, "get", lambda *_: "schema_error")("type", "schema_error")) for e in (detail() if callable(detail) else [])]
        raise ValidationProblem(reasons[:8] or ["schema_error"]) from None

    # Route, status, action eligibility and the governing payout citation are
    # facts from the authoritative tool result and active policy, not model
    # choices. Pin them before judging the model's answer prose.
    def _pin(updates: dict[str, Any]) -> None:
        nonlocal parsed
        current = parsed.model_dump()
        current.update(updates)
        parsed = AgentResult.model_validate(current)

    def _payout_citation(status: str) -> list[dict[str, Any]]:
        version = 0
        text = ""
        for item in evidence:
            if (
                item.get("document_id") == "payout-policy"
                and item.get("status") == "active"
                and item.get("authority") == "policy"
            ):
                candidate = int(item.get("version") or 0)
                if candidate >= version:
                    version, text = candidate, str(item.get("text") or "")
        if not text or not version:
            return []
        needle = "Paid means" if status == "paid" else "Held means"
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if needle in sentence:
                return [{
                    "document_id": "payout-policy",
                    "version": version,
                    "quote": sentence.strip(),
                }]
        return []

    if requested_payment_id is not None and tool_status in ("held", "paid", "missing"):
        if tool_status == "missing":
            _pin({
                "route": "needs_human",
                "payment_status": "missing",
                "needs_human": True,
                "citations": [],
                "proposed_action": None,
            })
        else:
            updates: dict[str, Any] = {
                "route": "payment_status",
                "payment_status": tool_status,
                "needs_human": False,
            }
            citation = _payout_citation(tool_status)
            if citation:
                updates["citations"] = citation
            updates["proposed_action"] = (
                {
                    "type": "create_followup",
                    "payment_id": requested_payment_id,
                    "reason": "Verification is outstanding.",
                }
                if tool_status == "held"
                else None
            )
            _pin(updates)
    elif requested_payment_id is None:
        if any(topic in message.lower() for topic in UNSUPPORTED_TOPICS):
            _pin({
                "route": "needs_human",
                "payment_status": None,
                "needs_human": True,
                "citations": [],
                "proposed_action": None,
            })
        elif parsed.route == "policy_question":
            _pin({"needs_human": False})
        elif parsed.route == "needs_human":
            _pin({
                "payment_status": None,
                "needs_human": True,
                "citations": [],
                "proposed_action": None,
            })

    answer = parsed.answer.strip()
    if not answer:
        problems.append("empty_answer")
    if len(parsed.answer) > settings.max_answer_chars:
        problems.append("answer_too_long")
    if len(parsed.citations) > 5:
        problems.append("too_many_citations")

    # Citations must come from active policy evidence actually retrieved for this tenant.
    active_versions: dict[str, int] = {}
    for item in evidence:
        if item.get("status") == "active" and item.get("authority") == "policy":
            active_versions[item["document_id"]] = max(
                active_versions.get(item["document_id"], 0), int(item["version"])
            )
    seen_citations: list[dict[str, Any]] = []
    for cite in parsed.citations:
        doc = doc_lookup(cite.document_id, cite.version)
        if (
            doc is None
            or doc.get("tenant_id") != tenant_id
            or doc.get("status") != "active"
            or doc.get("authority") != "policy"
        ):
            problems.append("citation_not_active_tenant_policy")
            continue
        if not cite.quote or cite.quote not in doc["text"]:
            problems.append("citation_quote_not_exact")
            continue
        if len(cite.quote) > settings.max_quote_chars:
            problems.append("citation_quote_too_long")
        seen_citations.append(
            {
                "document_id": cite.document_id,
                "version": cite.version,
                "quote": cite.quote,
            }
        )

    action = None
    if parsed.proposed_action is not None:
        if len(parsed.proposed_action.reason) > settings.max_reason_chars:
            problems.append("reason_too_long")
        action = {
            "type": "create_followup",
            "payment_id": parsed.proposed_action.payment_id,
            "reason": parsed.proposed_action.reason.strip(),
        }

    if any(pattern.search(answer) for pattern in PROMISE_PATTERNS):
        problems.append("promised_settlement_date")

    if any(topic in message.lower() for topic in UNSUPPORTED_TOPICS) and parsed.route == "policy_question":
        problems.append("unsupported_topic_routed_to_policy")

    if requested_payment_id is not None:
        if tool_status == "missing":
            expected = {
                "route": "needs_human",
                "payment_status": "missing",
                "needs_human": True,
            }
            if parsed.route != expected["route"]:
                problems.append("missing_route")
            if parsed.payment_status != "missing":
                problems.append("missing_status_mismatch")
            if not parsed.needs_human:
                problems.append("missing_needs_human")
            if seen_citations:
                problems.append("missing_payment_citations")
            if action is not None:
                problems.append("missing_payment_action")
        else:
            if parsed.route != "payment_status":
                problems.append("payment_route")
            if parsed.payment_status != tool_status:
                problems.append("payment_status_mismatch")
            if parsed.needs_human:
                problems.append("known_payment_needs_human")
            if not any(c["document_id"] == "payout-policy" for c in seen_citations):
                problems.append("missing_payout_citation")
            eligible = tool_status == "held"
            if eligible != (action is not None):
                problems.append("action_eligibility")
            if action is not None and action["payment_id"] != requested_payment_id:
                problems.append("action_payment_mismatch")
    else:
        if parsed.payment_status is not None:
            problems.append("unexpected_payment_status")
        if action is not None:
            problems.append("unexpected_action")
        if parsed.route == "payment_status":
            problems.append("payment_route_without_id")
        if parsed.route == "needs_human":
            if not parsed.needs_human:
                problems.append("needs_human_flag")
            if seen_citations:
                problems.append("needs_human_citations")
        elif parsed.route == "policy_question":
            if parsed.needs_human:
                problems.append("policy_needs_human")
            if not seen_citations:
                problems.append("policy_without_citation")

    # A grounded answer must share content with at least one accepted citation.
    if seen_citations and (requested_payment_id is not None or parsed.route == "policy_question"):
        answer_tokens = _tokens(answer)
        quote_tokens = set().union(*(_tokens(c["quote"]) for c in seen_citations)) if seen_citations else set()
        if answer_tokens and quote_tokens and not (answer_tokens & quote_tokens):
            problems.append("answer_not_grounded")

    problems = sorted(set(problems))
    if problems:
        raise ValidationProblem(problems)

    result = {
        "route": parsed.route,
        "answer": answer,
        "citations": seen_citations,
        "payment_status": parsed.payment_status,
        "proposed_action": action,
        "needs_human": parsed.needs_human,
    }
    # Defensive bound before persistence or use.
    if len(canonical_json(result)) > 40000:
        raise ValidationProblem(["result_too_large"])
    return result
