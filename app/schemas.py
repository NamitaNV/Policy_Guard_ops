"""Strict request schemas. Unknown fields and wrong JSON types are rejected."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .util import ID_RE

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class RunCreate(StrictModel):
    request_id: str = Field(pattern=ID_PATTERN)
    message: str = Field(min_length=1, max_length=12000)
    payment_id: str | None = Field(default=None, pattern=ID_PATTERN)

    @field_validator("message")
    @classmethod
    def message_safe(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("NUL bytes are not permitted")
        return value

    @field_validator("payment_id")
    @classmethod
    def payment_safe(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("NUL bytes are not permitted")
        return value


class ApprovalCreate(StrictModel):
    action_id: str = Field(pattern=ID_PATTERN)
    payload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class Citation(StrictModel):
    document_id: str
    version: int
    quote: str


class ProposedAction(StrictModel):
    type: Literal["create_followup"]
    payment_id: str
    reason: str


class AgentResult(StrictModel):
    route: Literal["payment_status", "policy_question", "needs_human"]
    answer: str
    citations: list[Citation]
    payment_status: Literal["held", "paid", "missing"] | None
    proposed_action: ProposedAction | None
    needs_human: bool


def valid_id(value: str) -> bool:
    return bool(ID_RE.fullmatch(value))
