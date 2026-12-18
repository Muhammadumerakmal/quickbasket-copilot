"""UI-level authentication boundary tests for the Streamlit console."""

from __future__ import annotations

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


def test_missing_staff_configuration_fails_closed(monkeypatch: Any, tmp_path: Path) -> None:
    monkeypatch.setenv("QUICKBASKET_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.delenv("STAFF_USERNAME", raising=False)
    monkeypatch.delenv("STAFF_PASSWORD_HASH", raising=False)

    app = _app(tmp_path)
    app.run()

    assert len(app.exception) == 0
    assert len(app.text_input) == 0
    assert any("not configured" in error.value for error in app.error)