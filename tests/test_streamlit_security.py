"""UI-level authentication boundary tests for the Streamlit console."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from streamlit.testing.v1 import AppTest

from copilot.auth import hash_password


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _app(tmp_path: Path) -> AppTest:
    del tmp_path
    return AppTest.from_file(str(PROJECT_ROOT / "streamlit_app.py"), default_timeout=45)


def test_unauthenticated_visitor_only_sees_login(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setenv("QUICKBASKET_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("STAFF_USERNAME", "staff")
    monkeypatch.setenv("STAFF_PASSWORD_HASH", hash_password("test-password"))

    app = _app(tmp_path)
    app.run()

    assert len(app.exception) == 0
    assert [title.value for title in app.title] == ["Staff sign in"]
    assert len(app.text_input) == 2
    assert len(app.chat_input) == 0
    assert app.radio == []


def test_login_rate_limit_covers_username_and_client_ip(
    monkeypatch: Any, tmp_path: Path
) -> None:
    import importlib

    from copilot.database import Database

    app = importlib.import_module("copilot.streamlit_app")

    ip_limited = Database(tmp_path / "ip.sqlite")
    ip_limited.initialize()
    monkeypatch.setattr(app, "_client_ip", lambda: "203.0.113.7")
    assert app.login_rate_ok(ip_limited, "staff") is True
    for index in range(4):
        assert app.login_rate_ok(ip_limited, f"other-{index}") is True
    assert app.login_rate_ok(ip_limited, "another-user") is False

    username_limited = Database(tmp_path / "user.sqlite")
    username_limited.initialize()
    counter = iter(f"203.0.113.{index}" for index in range(1, 10))
    monkeypatch.setattr(app, "_client_ip", lambda: next(counter))
    for _ in range(5):
        assert app.login_rate_ok(username_limited, "staff") is True
    assert app.login_rate_ok(username_limited, "staff") is False


def test_missing_staff_configuration_fails_closed(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setenv("QUICKBASKET_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.delenv("STAFF_USERNAME", raising=False)
    monkeypatch.delenv("STAFF_PASSWORD_HASH", raising=False)

    app = _app(tmp_path)
    app.run()

    assert len(app.exception) == 0
    assert len(app.text_input) == 0
    assert any("not configured" in error.value for error in app.error)


def test_streamlit_cloud_secrets_configure_login_and_model(
    monkeypatch: Any, tmp_path: Path
) -> None:
    monkeypatch.setenv("QUICKBASKET_DB", str(tmp_path / "app.sqlite"))
    secret_names = (
        "STAFF_USERNAME",
        "STAFF_PASSWORD_HASH",
        "GOOGLE_API_KEY",
        "MODEL",
    )
    for name in secret_names:
        monkeypatch.delenv(name, raising=False)

    app = _app(tmp_path)
    app.secrets["STAFF_USERNAME"] = "staff"
    app.secrets["STAFF_PASSWORD_HASH"] = hash_password("test-password")
    app.secrets["GOOGLE_API_KEY"] = "test-key"
    app.secrets["MODEL"] = "google_genai:gemini-3.1-flash-lite"
    try:
        app.run()

        assert len(app.exception) == 0
        assert [title.value for title in app.title] == ["Staff sign in"]
        assert len(app.text_input) == 2
        assert not any("not configured" in error.value for error in app.error)
        assert os.environ.get("GOOGLE_API_KEY") == "test-key"
        assert os.environ.get("MODEL") == "google_genai:gemini-3.1-flash-lite"
    finally:
        for name in secret_names:
            os.environ.pop(name, None)