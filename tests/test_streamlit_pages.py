"""Authenticated Streamlit page and chat-flow verification with fake models."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest

from copilot.auth import hash_password
from tests.fakes import FakeChatModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _app_test() -> AppTest:
    """Create an AppTest with a fresh script module so LOG_PATH re-reads env."""
    sys.modules.pop("copilot.streamlit_app", None)
    return AppTest.from_file(
        str(PROJECT_ROOT / "streamlit_app.py"), default_timeout=60
    )


def _page_text(app: AppTest) -> str:
    """Collect native titles and HTML header markdown for page assertions."""
    return "\n".join(
        [title.value for title in app.title]
        + [markdown.value for markdown in app.markdown]
    )


def test_authenticated_staff_console_pages_and_chat(
    monkeypatch: Any, tmp_path: Path
) -> None:
    import copilot.config as config

    db_path = tmp_path / "console.sqlite"
    monkeypatch.setenv("QUICKBASKET_DB", str(db_path))
    monkeypatch.setenv("QUICKBASKET_LOG", str(tmp_path / "copilot.jsonl"))
    monkeypatch.setenv("STAFF_USERNAME", "staff")
    monkeypatch.setenv("STAFF_PASSWORD_HASH", hash_password("test-password"))
    monkeypatch.setattr(
        config,
        "get_model",
        lambda: FakeChatModel(responses=["Hello from the console."]),
    )

    app = _app_test()
    app.run()
    app.text_input[0].input("staff")
    app.text_input[1].input("test-password")
    app.button[0].click().run()

    assert len(app.exception) == 0
    assert "Support chat" in _page_text(app)

    for page, expected_title in (
        ("Dashboard", "Support dashboard"),
        ("Tickets", "Tickets"),
        ("Refunds", "Refunds"),
        ("Audit", "Audit trail"),
        ("Chat", "Support chat"),
    ):
        app.radio[0].set_value(page).run()
        assert len(app.exception) == 0, page
        assert expected_title in _page_text(app), page

    app.chat_input[0].set_value("Where is my order QB-1005?").run()

    assert len(app.exception) == 0
    rendered = [
        markdown.value
        for message in app.chat_message
        for markdown in message.markdown
    ]
    assert "Where is my order QB-1005?" in rendered
    assert "Hello from the console." in rendered

    with sqlite3.connect(db_path) as connection:
        message_count = connection.execute(
            "SELECT COUNT(*) FROM chat_messages"
        ).fetchone()[0]
    assert message_count == 2


def test_failed_chat_turn_saves_safe_fallback_reply(
    monkeypatch: Any, tmp_path: Path
) -> None:
    import streamlit as st

    import copilot.config as config

    st.cache_resource.clear()
    db_path = tmp_path / "console.sqlite"
    monkeypatch.setenv("QUICKBASKET_DB", str(db_path))
    monkeypatch.setenv("QUICKBASKET_LOG", str(tmp_path / "copilot.jsonl"))
    monkeypatch.setenv("STAFF_USERNAME", "staff")
    monkeypatch.setenv("STAFF_PASSWORD_HASH", hash_password("test-password"))

    class BoomModel(FakeChatModel):
        def _generate(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")

    monkeypatch.setattr(config, "get_model", lambda: BoomModel(responses=[]))

    app = _app_test()
    app.run()
    app.text_input[0].input("staff")
    app.text_input[1].input("test-password")
    app.button[0].click().run()
    assert len(app.exception) == 0

    app.chat_input[0].set_value("Where is my order QB-1005?").run()

    assert len(app.exception) == 0
    rendered = [
        markdown.value
        for message in app.chat_message
        for markdown in message.markdown
    ]
    joined = "\n".join(rendered)
    assert "Where is my order QB-1005?" in joined
    assert "rate-limited" in joined.casefold()

    with sqlite3.connect(db_path) as connection:
        roles = [
            row[0]
            for row in connection.execute(
                "SELECT role FROM chat_messages ORDER BY rowid"
            ).fetchall()
        ]
    assert roles == ["user", "assistant"]

    log_records = [
        json.loads(line)
        for line in (tmp_path / "copilot.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]
    failure = next(
        record
        for record in log_records
        if record.get("event") == "error" and record.get("where") == "streamlit_chat"
    )
    assert failure["error"] == "Chat turn failed (RuntimeError)."
