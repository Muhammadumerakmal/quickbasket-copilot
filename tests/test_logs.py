"""Acceptance tests for Feature 2 JSONL logging and terminal log views."""

from __future__ import annotations

import importlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _logs_module() -> Any:
    return importlib.import_module("copilot.logs")


def test_L1a_log_event_appends_one_jsonl_record(tmp_path: Path) -> None:
    log_path = tmp_path / "nested" / "copilot.jsonl"
    logs = _logs_module()

    result = logs.log_event(log_path, "message_in", text="Hello", thread_id="chat-1")

    lines = log_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == result
    assert isinstance(result, dict)
    assert result["chars"] == 5


def test_L2a_chat_events_have_required_fields(tmp_path: Path) -> None:
    record = _logs_module().log_event(
        tmp_path / "events.jsonl", "message_out", text="Hi", thread_id="thread-42"
    )

    datetime.fromisoformat(record["time"])
    assert record["level"] == "INFO"
    assert record["event"] == "message_out"
    assert record["thread_id"] == "thread-42"


def test_L3a_required_event_names_and_levels_are_supported(tmp_path: Path) -> None:
    logs = _logs_module()
    events = (
        ("message_in", "INFO"), ("message_out", "INFO"), ("tool_call", "INFO"),
        ("approval", "INFO"), ("guardrail_blocked", "WARNING"),
        ("prompt_leak_blocked", "WARNING"), ("chat_flagged", "WARNING"), ("error", "ERROR"),
    )
    for event, level in events:
        result = logs.log_event(tmp_path / "events.jsonl", event, thread_id="t")
        assert result["event"] == event
        assert result["level"] == level


def test_L4a_masks_pii_in_nested_fields(tmp_path: Path) -> None:
    record = _logs_module().log_event(
        tmp_path / "pii.jsonl",
        "message_in",
        thread_id="chat",
        text="Call 0300-1234567 or name@example.com",
        args={"note": "CNIC 12345-1234567-1", "cards": ["1234 5678 9012 3456"]},
        credentials={"GOOGLE_API_KEY": "fake-test-secret", "Authorization": "Bearer fake-test-token"},
    )
    serialized = json.dumps(record)

    assert "[PHONE]" in serialized
    assert "[EMAIL]" in serialized
    assert "[CNIC]" in serialized
    assert "[CARD]" in serialized
    for personal_value in ("0300-1234567", "name@example.com", "12345-1234567-1", "1234 5678 9012 3456"):
        assert personal_value not in serialized
    assert "fake-test-secret" not in serialized
    assert "fake-test-token" not in serialized


def test_L4c_langsmith_key_is_masked(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    _logs_module().log_event(
        path,
        "error",
        level="ERROR",
        where="trace",
        error="LANGSMITH_API_KEY=lsv2_secret_value",
    )

    text = path.read_text(encoding="utf-8")
    assert "lsv2_secret_value" not in text
    assert "[REDACTED]" in text


def test_L4b_message_and_blocked_text_are_truncated(tmp_path: Path) -> None:
    logs = _logs_module()
    message = logs.log_event(tmp_path / "long.jsonl", "message_in", text="m" * 700)
    blocked = logs.log_event(tmp_path / "long.jsonl", "guardrail_blocked", level="WARNING", text="b" * 300)

    assert len(message["text"]) == 500
    assert len(blocked["text"]) == 200


def test_L5a_tool_event_records_timing_arguments_and_result(tmp_path: Path) -> None:
    record = _logs_module().log_event(
        tmp_path / "tool.jsonl",
        "tool_call",
        thread_id="thread",
        tool="find_products",
        args={"query": "0300-1234567 milk"},
        ok=False,
        ms=12.5,
    )

    assert record["tool"] == "find_products"
    assert record["args"]["query"] == "[PHONE] milk"
    assert record["ok"] is False
    assert record["ms"] >= 0


def test_L6a_approval_decisions_keep_required_details(tmp_path: Path) -> None:
    logs = _logs_module()
    records = [
        logs.log_event(
            tmp_path / "approval.jsonl", "approval", tool="issue_refund",
            decision=decision, reason=f"decision {decision}", thread_id="t",
        )
        for decision in ("approve", "reject", "auto")
    ]

    assert [(record["tool"], record["decision"], record["reason"]) for record in records] == [
        ("issue_refund", "approve", "decision approve"),
        ("issue_refund", "reject", "decision reject"),
        ("issue_refund", "auto", "decision auto"),
    ]


def test_L7a_summary_counts_exact_event_categories(tmp_path: Path) -> None:
    logs = _logs_module()
    path = tmp_path / "summary.jsonl"
    records = [
        ("message_in", "INFO", {}), ("message_out", "INFO", {}),
        ("tool_call", "INFO", {"ok": True}), ("tool_call", "INFO", {"ok": False}),
        ("guardrail_blocked", "WARNING", {}), ("prompt_leak_blocked", "WARNING", {}),
        ("approval", "INFO", {"tool": "issue_refund", "decision": "approve"}),
        ("approval", "INFO", {"tool": "issue_refund", "decision": "auto"}),
        ("approval", "INFO", {"tool": "issue_refund", "decision": "reject"}),
        ("error", "ERROR", {}),
    ]
    for event, level, fields in records:
        logs.log_event(path, event, level=level, **fields)
    path.write_text(path.read_text(encoding="utf-8") + "malformed json\n", encoding="utf-8")

    summary = logs.summarize_logs(path)

    assert summary == {
        "messages_in": 1,
        "messages_out": 1,
        "tool_calls": 2,
        "tool_errors": 1,
        "blocked": 2,
        "refunds_approved": 2,
        "refunds_rejected": 1,
        "errors": 1,
    }


def test_L7b_missing_log_returns_zero_counts(tmp_path: Path) -> None:
    assert _logs_module().summarize_logs(tmp_path / "missing.jsonl") == {
        "messages_in": 0, "messages_out": 0, "tool_calls": 0, "tool_errors": 0,
        "blocked": 0, "refunds_approved": 0, "refunds_rejected": 0, "errors": 0,
    }


def test_L8a_cli_displays_summary_and_recent_lines(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    logs = importlib.import_module("copilot.logs")
    path = tmp_path / "cli.jsonl"
    logs.log_event(path, "message_in", text="First", thread_id="t")
    logs.log_event(path, "message_out", text="Second", thread_id="t")
    cli = importlib.import_module("copilot.cli")
    monkeypatch.setattr(cli, "DEFAULT_LOG_PATH", path)

    cli.main(["logs"])
    summary_output = capsys.readouterr().out
    cli.main(["logs", "--last", "1"])
    recent_output = capsys.readouterr().out

    assert '"messages_in": 1' in summary_output
    assert "Second" in recent_output
    assert "First" not in recent_output
