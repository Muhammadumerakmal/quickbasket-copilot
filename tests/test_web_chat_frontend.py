"""Feature 7 static frontend contract checks for web/index.html (W1-W8)."""

from __future__ import annotations

import re
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "web" / "index.html"
WEB_DIR = PAGE.parent


def _html() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_W1_login_screen_and_clear_failure_message() -> None:
    """The page has the login fields, button, labels, and inline alert (W1)."""
    html = _html()
    for element_id in (
        "login-screen",
        "login-customer-id",
        "login-last4",
        "login-btn",
        "login-error",
    ):
        assert f'id="{element_id}"' in html
    assert "Customer ID" in html
    assert "Last 4 digits of your phone" in html
    assert "Log in" in html
    assert re.search(r'id="login-error"[^>]*role="alert"', html)
    assert "/api/login" in html


def test_W2_chat_screen_and_typing_controls() -> None:
    """The chat screen has the conversation, composer, and session controls (W2-W7)."""
    html = _html()
    for element_id in (
        "chat-screen",
        "chat-panel",
        "chat-input",
        "send-btn",
        "new-chat-btn",
        "my-tickets-btn",
        "talk-human-btn",
        "logout-btn",
        "tickets-screen",
        "tickets-list",
        "back-to-chat-btn",
    ):
        assert f'id="{element_id}"' in html
    for label in (
        "Send",
        "New chat",
        "My tickets",
        "Talk to a person",
        "Log out",
    ):
        assert label in html
    assert re.search(r"typing", html, re.IGNORECASE)
    assert "No staff reply yet." in html
    assert "New chat started." in html
    assert "sessionStorage" in html
    assert "qb_session_token" in html


def test_W8_no_secrets_and_only_backend_endpoints() -> None:
    """The page contains no credentials, unsafe sinks, or unknown endpoints (W8)."""
    html = _html()
    for forbidden in (
        "GOOGLE_API_KEY",
        "PINECONE_API_KEY",
        "QDRANT_API_KEY",
        "QB-SECRET-7731",
        "AIza",
        "localStorage",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "console.log",
        "https://",
    ):
        assert forbidden.lower() not in html.lower()
    assert not re.search(r"\bsecret\b", html, re.IGNORECASE)
    assert re.search(r"\btoken\b", html, re.IGNORECASE)
    assert len(re.findall(r"<script\b", html, re.IGNORECASE)) == 1
    assert not re.search(r"<script[^>]*\bsrc\s*=", html, re.IGNORECASE)
    assert not re.search(r"<link[^>]*\bhref\s*=", html, re.IGNORECASE)
    endpoints = set(re.findall(r"""["'`](/api/[A-Za-z0-9_/-]+)""", html))
    assert endpoints == {"/api/login", "/api/logout", "/api/chat", "/api/tickets"}
    assert "Authorization" in html
    assert "Bearer " in html


def test_W8_responsive_markup_and_text_only_rendering() -> None:
    """The page is phone-sized and renders dynamic values as text (W8)."""
    html = _html()
    assert re.search(r'<meta\s+name="viewport"\s+content="[^"]*width=device-width', html)
    assert re.search(r"@media\s*\(", html)
    assert re.search(r"overflow-wrap\s*:\s*anywhere", html)
    assert "textContent" in html
    assert "createElement" in html
    assert 'id="tickets-list"' in html


def test_W8_every_web_file_avoids_credentials_storage_and_remote_urls() -> None:
    """No file served or shipped with the page holds credentials or remote assets (W8)."""
    forbidden = (
        "GOOGLE_API_KEY",
        "PINECONE_API_KEY",
        "QDRANT_API_KEY",
        "QB-SECRET-7731",
        "AIza",
        "sk-",
        "localStorage",
        "innerHTML",
        "secret",
    )
    files = sorted(path for path in WEB_DIR.rglob("*") if path.is_file())
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            assert token.lower() not in text.lower(), f"{token} found in {path}"
        for url in re.findall(r"https?://[^\s\"'`<>)]+", text):
            host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
            assert host in {"localhost", "127.0.0.1"}, f"remote URL {url} in {path}"
