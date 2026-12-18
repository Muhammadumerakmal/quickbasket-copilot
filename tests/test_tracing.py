"""Optional LangSmith configuration tests. No network or credentials are used."""

from __future__ import annotations

from typing import Any

import pytest

from copilot.tracing import (
    configure_tracing,
    safe_trace_input,
    trace_metadata,
    tracing_enabled,
)


def test_tracing_is_disabled_by_default(monkeypatch: Any) -> None:
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    assert tracing_enabled() is False
    assert configure_tracing() == {"enabled": False, "project": None}


def test_tracing_empty_key_fails_closed(monkeypatch: Any) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    with pytest.raises(ValueError, match="LANGSMITH_API_KEY"):
        configure_tracing()


def test_tracing_uses_environment_project_and_never_returns_the_key(
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "yes")
    monkeypatch.setenv("LANGSMITH_API_KEY", "fake-langsmith-key")
    monkeypatch.delenv("LANGSMITH_PROJECT", raising=False)

    result = configure_tracing()

    assert result == {"enabled": True, "project": "quickbasket-copilot"}
    assert "fake-langsmith-key" not in str(result)
    assert "fake-langsmith-key" not in str(trace_metadata("thread-1"))


def test_tracing_metadata_and_input_are_privacy_safe() -> None:
    metadata = trace_metadata("thread-1")

    assert metadata["app"] == "quickbasket-copilot"
    assert metadata["thread_id"] == "thread-1"
    assert metadata["pii"] == "masked-before-model"
    assert safe_trace_input("Call 0300-1234567") == "Call [PHONE]"