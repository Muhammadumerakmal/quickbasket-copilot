"""Feature 7 web/API integration tests for the four frontend endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from copilot.api import create_app
from copilot.store import Store
from copilot.tickets import TicketDesk
from tests.fakes import FakeChatModel

CUSTOMERS: dict[str, dict[str, Any]] = {
    "C-101": {
        "customer_id": "C-101",
        "name": "Ayesha Siddiqui",
        "phone": "0300-1234567",
        "order_ids": ["QB-1001"],
    },
    "C-102": {
        "customer_id": "C-102",
        "name": "Bilal Khan",
        "phone": "0321-7654321",
        "order_ids": ["QB-2002"],
    },
}


class FakeSearch:
    """Return fixed help-center results without a vector database."""

    def __init__(self, results: list[dict[str, Any]] | None = None) -> None:
        self.results = results or []
        self.queries: list[str] = []

    def search(self, query: str) -> dict[str, Any]:
        self.queries.append(query)
        if not self.results:
            return {"found": False, "results": []}
        return {"found": True, "results": [dict(item) for item in self.results]}


def _build_client(
    tmp_path: Path,
    *,
    responses: list[str | dict[str, Any]] | None = None,
    search: FakeSearch | None = None,
    customers: dict[str, dict[str, Any]] | None = None,
    max_messages: int | None = None,
) -> tuple[TestClient, TicketDesk]:
    desk = TicketDesk(":memory:")
    options: dict[str, Any] = {
        "model": FakeChatModel(responses=list(responses or [])),
        "store": Store(db_path=":memory:"),
        "desk": desk,
        "search": search or FakeSearch(),
        "customers": customers or CUSTOMERS,
        "log_path": str(tmp_path / "web-chat.jsonl"),
    }
    if max_messages is not None:
        options["max_messages"] = max_messages
    return TestClient(create_app(**options)), desk


def _login(client: TestClient, customer_id: str = "C-101", last4: str = "4567") -> str:
    response = client.post(
        "/api/login", json={"customer_id": customer_id, "last4": last4}
    )
    assert response.status_code == 200
    token = response.json()["token"]
    assert isinstance(token, str)
    assert token
    return token


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_web_api_login_failure_and_lockout(tmp_path: Path) -> None:
    """Wrong ID/digits share a generic 401; five failures lock the login (W1)."""
    client, _ = _build_client(tmp_path)
    wrong_id = client.post(
        "/api/login", json={"customer_id": "C-999", "last4": "4567"}
    )
    wrong_digits = client.post(
        "/api/login", json={"customer_id": "C-101", "last4": "0000"}
    )
    assert wrong_id.status_code == 401
    assert wrong_digits.status_code == 401
    assert wrong_id.json() == wrong_digits.json()
    assert wrong_id.json()["detail"] == "Wrong customer ID or digits."
    assert "token" not in wrong_id.json()

    for _ in range(4):
        response = client.post(
            "/api/login", json={"customer_id": "C-101", "last4": "0000"}
        )
        assert response.status_code == 401
    locked = client.post(
        "/api/login", json={"customer_id": "C-101", "last4": "0000"}
    )
    assert locked.status_code == 429
    assert "wait 10 minutes" in locked.json()["detail"]


def test_web_api_login_success_token(tmp_path: Path) -> None:
    """Valid credentials return a session token that is never logged (W1)."""
    client, _ = _build_client(tmp_path)
    response = client.post(
        "/api/login", json={"customer_id": "C-101", "last4": "4567"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["customer_id"] == "C-101"
    assert payload["name"] == "Ayesha Siddiqui"
    assert payload["token"]
    log_path = tmp_path / "web-chat.jsonl"
    assert payload["token"] not in log_path.read_text(encoding="utf-8")


def test_web_api_chat_returns_reply_and_sources(tmp_path: Path) -> None:
    """A help question returns the backend reply and search sources (W2-W3)."""
    source = "Refund policy › Fresh items"
    search = FakeSearch([{"text": "Refunds are allowed within 7 days.", "source": source}])
    client, _ = _build_client(
        tmp_path,
        search=search,
        responses=[
            {"name": "search_help", "args": {"query": "refund policy"}},
            "Refunds are allowed within 7 days.",
        ],
    )
    token = _login(client)
    response = client.post(
        "/api/chat",
        headers=_auth(token),
        json={"chat_id": "chat-1", "message": "What is the refund policy?"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["chat_id"] == "chat-1"
    assert payload["reply"] == "Refunds are allowed within 7 days."
    assert payload["sources"] == [source]
    assert payload["ticket"] is None
    assert search.queries == ["refund policy"]


def test_web_api_talk_to_person_creates_ticket_and_shows_ticket(
    tmp_path: Path,
) -> None:
    """Talk-to-a-person returns the handover ticket created by the backend (W4, W6)."""
    client, desk = _build_client(
        tmp_path, responses=["I have handed this to our team."]
    )
    token = _login(client)
    response = client.post(
        "/api/chat",
        headers=_auth(token),
        json={"chat_id": "chat-2", "message": "I want to talk to a person"},
    )
    assert response.status_code == 200
    payload = response.json()
    ticket_id = payload["ticket"]["ticket_id"]
    assert ticket_id == "T-0001"
    assert payload["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert "T-0001" in payload["reply"]
    assert "open" in payload["reply"]
    stored = desk.get(ticket_id)
    assert stored is not None
    assert stored["customer_id"] == "C-101"
    assert stored["reason"] == "asked_for_human"


def test_web_api_tickets_include_status_and_staff_reply_only(
    tmp_path: Path,
) -> None:
    """My tickets returns own tickets with status and staff reply, no internal note (W5)."""
    client, desk = _build_client(tmp_path)
    created = desk.create(
        "C-101",
        "asked_for_human",
        "Refund request for QB-1001",
        category="other",
        order_id="QB-1001",
    )
    ticket_id = created["ticket_id"]
    assert desk.add_note(ticket_id, "INTERNAL ONLY DO NOT SHOW")["ok"] is True
    assert desk.reply(ticket_id, "Our team will call you shortly.")["ok"] is True
    other = desk.create("C-102", "not_found", "Another customer ticket")
    assert other["ok"] is True

    token = _login(client)
    response = client.get("/api/tickets", headers=_auth(token))
    assert response.status_code == 200
    tickets = response.json()["tickets"]
    assert len(tickets) == 1
    ticket = tickets[0]
    assert set(ticket) == {
        "ticket_id",
        "status",
        "summary",
        "order_id",
        "staff_reply",
    }
    assert ticket["ticket_id"] == ticket_id
    assert ticket["status"] == "waiting_on_customer"
    assert ticket["summary"] == "Refund request for QB-1001"
    assert ticket["order_id"] == "QB-1001"
    assert ticket["staff_reply"] == "Our team will call you shortly."
    assert "internal_note" not in response.text
    assert "INTERNAL ONLY DO NOT SHOW" not in response.text
    assert other["ticket_id"] not in response.text


def test_web_api_logout_invalidates_token(tmp_path: Path) -> None:
    """Logout invalidates the token so protected requests return 401 (W7)."""
    client, _ = _build_client(tmp_path)
    token = _login(client)
    assert client.get("/api/tickets", headers=_auth(token)).status_code == 200

    logout = client.post("/api/logout", headers=_auth(token))
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}

    expired = client.get("/api/tickets", headers=_auth(token))
    assert expired.status_code == 401
    assert expired.json()["detail"] == "Invalid or missing session token."
    chat = client.post(
        "/api/chat",
        headers=_auth(token),
        json={"chat_id": "chat-1", "message": "Hello"},
    )
    assert chat.status_code == 401


def test_web_api_chat_unauthorized_and_rate_limited(tmp_path: Path) -> None:
    """Missing auth is 401 and exceeding the message limit is 429 (Error-a, Error-b)."""
    client, _ = _build_client(tmp_path, responses=["Hello there."], max_messages=1)
    missing = client.post(
        "/api/chat", json={"chat_id": "chat-1", "message": "Hello"}
    )
    assert missing.status_code == 401
    assert missing.json()["detail"] == "Invalid or missing session token."

    token = _login(client)
    first = client.post(
        "/api/chat",
        headers=_auth(token),
        json={"chat_id": "chat-1", "message": "Hello"},
    )
    assert first.status_code == 200
    assert first.json()["reply"] == "Hello there."
    second = client.post(
        "/api/chat",
        headers=_auth(token),
        json={"chat_id": "chat-1", "message": "Hello again"},
    )
    assert second.status_code == 429
    assert second.json()["detail"] == (
        "Too many messages. Please wait a few minutes and try again."
    )
    log_lines = (tmp_path / "web-chat.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in log_lines if line.strip()]
    assert any(event.get("event") == "rate_limited" for event in events)
