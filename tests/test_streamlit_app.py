"""Tests for the pure helpers used by the Streamlit staff app."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from copilot.logs import log_event


def _app_module() -> Any:
    import importlib

    return importlib.import_module("copilot.streamlit_app")


def test_UI3a_consume_updates_collects_tools_and_final_reply() -> None:
    tool_call = {
        "name": "get_order",
        "args": {"order_id": "QB-1001"},
        "id": "call-1",
        "type": "tool_call",
    }
    updates = [
        {"model": {"messages": [AIMessage(content="", tool_calls=[tool_call])]}},
        {"tools": {"messages": [ToolMessage(content="{}", tool_call_id="call-1")]}},
        {"model": {"messages": [AIMessage(content="The order is delivered.")]}},
    ]

    final_text, interrupt, tools = _app_module().consume_updates(updates)

    assert final_text == "The order is delivered."
    assert interrupt is None
    assert tools == ["get_order"]


def test_UI3b_consume_updates_returns_interrupt() -> None:
    marker = object()
    updates = [{"model": {"messages": [AIMessage(content="")]}}, {"__interrupt__": (marker,)}]

    final_text, interrupt, _ = _app_module().consume_updates(updates)

    assert final_text == ""
    assert interrupt == (marker,)


def test_UI4a_pending_requests_extracts_refund_actions() -> None:
    refund = {
        "name": "issue_refund",
        "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
    }
    other = {"name": "get_order", "args": {"order_id": "QB-1001"}}
    interrupts = [
        SimpleNamespace(value={"action_requests": [refund, other]}),
        {"value": {"action_requests": [refund]}},
        SimpleNamespace(value=None),
    ]

    requests = _app_module().pending_requests(interrupts)

    assert requests == [refund, refund]


def test_UI4b_approval_payloads_approve_and_reject_with_reason() -> None:
    requests = [{"name": "issue_refund", "args": {}}]
    app = _app_module()

    assert app.approval_decisions(requests, "approve", "customer asked") == {
        "decisions": [{"type": "approve"}]
    }
    assert app.approval_decisions(requests, "reject", "outside policy") == {
        "decisions": [{"type": "reject", "message": "outside policy"}]
    }
    with pytest.raises(ValueError):
        app.approval_decisions(requests, "approve", "   ")


def test_UI5a_recent_records_skips_malformed_lines(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    log_event(path, "message_in", text="First", thread_id="t")
    with path.open("a", encoding="utf-8") as log_file:
        log_file.write("not json\n")
    log_event(path, "message_out", text="Second", thread_id="t")

    records = _app_module().recent_records(path, 2)

    assert [record["event"] for record in records] == ["message_in", "message_out"]
    assert _app_module().recent_records(tmp_path / "missing.jsonl", 5) == []


def test_UI1a_sidebar_buttons_have_explicit_contrast_styles() -> None:
    import inspect

    source = inspect.getsource(_app_module()._inject_theme)

    assert '[data-testid="stSidebar"] .stButton > button' in source
    assert "color: #f4fbf7 !important" in source
    assert "color: #0f5132 !important" in source


def test_UI6b_display_text_masks_personal_data() -> None:
    rendered = _app_module().display_text(
        "Call 0300-1234567, CNIC 12345-1234567-1, name@example.com"
    )

    assert "[PHONE]" in rendered
    assert "[CNIC]" in rendered
    assert "[EMAIL]" in rendered
    assert "0300-1234567" not in rendered


def test_UI5b_timestamps_and_status_labels_are_readable() -> None:
    app = _app_module()

    timestamp = app.format_timestamp("2026-12-18T10:05:00+00:00")
    assert "18 Dec" in timestamp
    assert ":" in timestamp
    assert app.format_timestamp("not-a-date") == "not-a-date"
    assert app.status_label("in_progress") == "In progress"
    assert app.status_label("approve") == "Approved"
    assert app.status_label("delivery_problem") == "Delivery problem"


def test_SEC10a_session_tokens_require_high_entropy() -> None:
    app = _app_module()

    assert app.valid_session_token("a" * 32) is True
    assert app.valid_session_token("short") is False
    assert app.valid_session_token("bad token with spaces " * 3) is False
    assert app.valid_session_token(None) is False


def test_SEC12a_malformed_pending_requests_are_ignored() -> None:
    malformed = [
        SimpleNamespace(value={"action_requests": "not-a-list"}),
        SimpleNamespace(value={"action_requests": [{"name": "issue_refund"}]}),
        SimpleNamespace(value={"action_requests": [{"name": "issue_refund", "args": "bad"}]}),
        SimpleNamespace(value={"action_requests": [{"name": "get_order", "args": {}}]}),
        SimpleNamespace(value=None),
    ]

    assert _app_module().pending_requests(malformed) == []


def test_SEC6b_chat_rate_limit_is_per_user_not_per_thread(tmp_path: Path) -> None:
    from copilot.database import Database

    database = Database(tmp_path / "rate.sqlite")
    database.initialize()
    app = _app_module()
    bucket = app.chat_rate_bucket("alice")

    assert bucket == app.chat_rate_bucket("alice")
    assert bucket != app.chat_rate_bucket("bob")
    assert database.allow_rate(bucket, limit=1, window_seconds=300) is True
    assert database.allow_rate(bucket, limit=1, window_seconds=300) is False


def test_UI6a_recent_records_do_not_expose_secrets(tmp_path: Path) -> None:
    path = tmp_path / "secrets.jsonl"
    log_event(
        path,
        "message_in",
        text="Hello",
        credentials={"GOOGLE_API_KEY": "fake-test-secret"},
        thread_id="t",
    )

    serialized = json.dumps(_app_module().recent_records(path, 5))

    assert "fake-test-secret" not in serialized
    assert "[REDACTED]" in serialized


def test_UI7a_message_text_drops_filler_content_blocks() -> None:
    app = _app_module()

    assert app._usable_text("_") is None
    assert app._usable_text("__") is None
    assert app._usable_text("   ") is None
    assert app._usable_text("Hi") == "Hi"
    assert app._message_text("Hello") == "Hello"
    assert (
        app._message_text(
            [
                {"type": "text", "text": "_"},
                {"type": "text", "text": "Your order is ready."},
            ]
        )
        == "Your order is ready."
    )
    assert app._message_text(["_", "ok"]) == "ok"
    assert app._message_text("") == ""


def test_UI7b_friendly_turn_error_flags_rate_limits() -> None:
    app = _app_module()

    class RateLimited(Exception):
        pass

    assert (
        app.friendly_turn_error(RateLimited("429 RESOURCE_EXHAUSTED: quota"))
        == app.RATE_LIMIT_REPLY
    )
    assert (
        app.friendly_turn_error(RuntimeError("You exceeded your current quota"))
        == app.RATE_LIMIT_REPLY
    )
    assert app.friendly_turn_error(ValueError("bad model")) == app.FALLBACK_REPLY


def test_UI7c_cli_and_api_share_reply_cleanup() -> None:
    import importlib

    cli = importlib.import_module("copilot.cli")
    api = importlib.import_module("copilot.staff_api")
    content = [
        {"type": "text", "text": "_"},
        {"type": "text", "text": "ok"},
    ]

    assert cli._message_text(content) == "ok"
    assert api._message_text(content) == "ok"
    assert cli.friendly_turn_error(RuntimeError("429 rate limit")) == cli.RATE_LIMIT_REPLY