"""Environment configuration. All secrets arrive from the environment, never from requests."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Settings:
    database_url: str = _env(
        "DATABASE_URL",
        "postgresql://assessment_ai:local-assessment-only@db:5432/assessment_ai",
    )
    data_dir: str = _env("DATA_DIR", "/assessment-data")
    llm_base_url: str = _env("LLM_BASE_URL", "http://kit:8091/v1")
    llm_api_key: str = _env("LLM_API_KEY", "kit-model-token")
    llm_model: str = _env("LLM_MODEL", "fixture")
    tool_base_url: str = _env("TOOL_BASE_URL", "http://kit:8091")
    tool_api_key: str = _env("TOOL_API_KEY", "kit-tool-token")

    max_body_bytes: int = 65536
    max_message_chars: int = 12000
    max_id_chars: int = 64
    max_answer_chars: int = 8000
    max_reason_chars: int = 500
    max_quote_chars: int = 1500

    max_model_requests: int = 6
    max_read_calls: int = 3
    max_repairs: int = 1
    max_execute_attempts: int = 8
    max_pending_runs: int = 5000
    model_timeout_s: float = float(_env("MODEL_TIMEOUT_S", "9.0"))
    tool_read_timeout_s: float = 5.0
    tool_write_timeout_s: float = 8.0
    processing_deadline_s: float = float(_env("PROCESSING_DEADLINE_S", "60.0"))
    lease_seconds: float = 20.0

    @property
    def provider_label(self) -> str:
        return f"{self.llm_model}@{self.llm_base_url}"

    @property
    def fixture_mode(self) -> bool:
        return self.llm_model.lower() == "fixture" or "kit:8091" in self.llm_base_url


settings = Settings()
