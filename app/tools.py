"""Backend-only gateway client. Model output never selects URLs, tenants or HTTP methods."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

import httpx

from .config import settings
from .util import parse_retry_after


class ToolError(Exception):
    pass


class ToolTransient(ToolError):
    pass


class ToolRateLimited(ToolError):
    def __init__(self, retry_after: float):
        self.retry_after = retry_after
        super().__init__("tool_rate_limited")


class PaymentMissing(ToolError):
    pass


class WriteConflict(ToolError):
    pass


class WriteRejected(ToolError):
    pass


class GatewayClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.base = settings.tool_base_url.rstrip("/")
        self.headers = {"Authorization": "Bearer " + settings.tool_api_key}
        self._client = httpx.Client(transport=transport, timeout=settings.tool_read_timeout_s)

    def read_payment(self, tenant_id: str, payment_id: str) -> dict[str, Any]:
        url = f"{self.base}/v1/payments/{quote(payment_id, safe='')}?tenant_id={quote(tenant_id, safe='')}"
        try:
            response = self._client.get(
                url, headers=self.headers, timeout=settings.tool_read_timeout_s
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            raise ToolTransient("payment_read_timeout_or_network") from None
        if response.status_code == 404:
            raise PaymentMissing("missing")
        if response.status_code == 429:
            raise ToolRateLimited(parse_retry_after(response.headers.get("Retry-After")))
        if response.status_code >= 500:
            raise ToolTransient(f"http_{response.status_code}")
        if response.status_code != 200:
            raise ToolError(f"http_{response.status_code}")
        try:
            payload = response.json()
        except ValueError:
            raise ToolTransient("malformed_tool_response") from None
        if payload.get("tenant_id") != tenant_id or payload.get("payment_id") != payment_id:
            raise ToolError("tool_identity_mismatch")
        status = payload.get("status")
        if status not in {"held", "paid", "missing"}:
            raise ToolError("tool_status_invalid")
        return {"payment_id": payment_id, "status": status}

    def create_followup(
        self, *, tenant_id: str, payment_id: str, reason: str, action_id: str,
        idempotency_key: str,
    ) -> dict[str, Any]:
        body = {
            "tenant_id": tenant_id,
            "payment_id": payment_id,
            "reason": reason,
            "action_id": action_id,
        }
        headers = {**self.headers, "Idempotency-Key": idempotency_key}
        try:
            response = self._client.post(
                f"{self.base}/v1/followups",
                headers=headers,
                json=body,
                timeout=settings.tool_write_timeout_s,
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            # The effect may have committed; never infer failure from a lost response.
            raise ToolTransient("write_response_lost") from None
        if response.status_code in (200, 201):
            try:
                receipt = response.json()
            except ValueError:
                raise ToolTransient("malformed_receipt") from None
            if not isinstance(receipt, dict) or not receipt.get("receipt_id"):
                raise ToolTransient("malformed_receipt")
            return receipt
        if response.status_code == 409:
            raise WriteConflict("idempotency_conflict_or_ineligible")
        if response.status_code == 429:
            raise ToolRateLimited(parse_retry_after(response.headers.get("Retry-After")))
        if response.status_code >= 500:
            raise ToolTransient(f"http_{response.status_code}")
        raise WriteRejected(f"http_{response.status_code}")

    def get_receipt(self, tenant_id: str, idempotency_key: str) -> dict[str, Any] | None:
        url = (
            f"{self.base}/v1/followups/{quote(idempotency_key, safe='')}"
            f"?tenant_id={quote(tenant_id, safe='')}"
        )
        try:
            response = self._client.get(
                url, headers=self.headers, timeout=settings.tool_read_timeout_s
            )
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            raise ToolTransient("reconcile_network") from None
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            raise ToolRateLimited(parse_retry_after(response.headers.get("Retry-After")))
        if response.status_code >= 500:
            raise ToolTransient(f"http_{response.status_code}")
        if response.status_code != 200:
            raise ToolError(f"http_{response.status_code}")
        try:
            receipt = response.json()
        except ValueError:
            raise ToolTransient("malformed_receipt") from None
        return receipt if isinstance(receipt, dict) and receipt.get("receipt_id") else None

    def close(self) -> None:
        self._client.close()


def dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
