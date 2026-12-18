"""Optional, environment-driven LangSmith tracing for the support copilot.

Tracing is off unless `LANGSMITH_TRACING` is enabled. No key is ever hardcoded,
and ordinary tests never require a LangSmith account. Customer PII is masked by
the agent's input/output middleware before model calls; the triage command also
masks its model input so traces do not receive raw personal data.
"""

from __future__ import annotations

import os
from typing import Any

from copilot.safety import mask_pii


TRUTHY = {"1", "true", "yes", "on"}
DEFAULT_PROJECT = "quickbasket-copilot"


def tracing_enabled() -> bool:
    """Return whether tracing was explicitly enabled in the environment."""
    return os.getenv("LANGSMITH_TRACING", "").strip().casefold() in TRUTHY


def configure_tracing() -> dict[str, Any]:
    """Enable LangSmith when configured, or return a disabled status.

    Raises:
        ValueError: tracing was enabled but `LANGSMITH_API_KEY` is missing.
    """
    if not tracing_enabled():
        return {"enabled": False, "project": None}

    api_key = os.getenv("LANGSMITH_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "LANGSMITH_TRACING is enabled but LANGSMITH_API_KEY is missing."
        )

    project = os.getenv("LANGSMITH_PROJECT", "").strip() or DEFAULT_PROJECT
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_PROJECT"] = project
    return {"enabled": True, "project": project}


def trace_metadata(thread_id: str | None = None) -> dict[str, Any]:
    """Return safe trace metadata with no credentials or customer text."""
    metadata: dict[str, Any] = {
        "app": "quickbasket-copilot",
        "pii": "masked-before-model",
    }
    if thread_id:
        metadata["thread_id"] = thread_id
    return metadata


def safe_trace_input(text: str) -> str:
    """Mask personal data before a standalone structured-output model call."""
    return mask_pii(text)