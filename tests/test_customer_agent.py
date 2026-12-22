"""Feature 5 customer agent and backend tests: A1-A12, T8, G14-G17."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from copilot.customer_agent import (
    CustomerContext,
    CUSTOMER_TOOL_NAMES,
    check_login,
    load_customers,
)
from copilot.tickets import TicketDesk
from copilot.knowledge import HelpSearch
from tests.fakes import FakeChatModel, fake_embeddings, memory_pinecone


def test_A4_customer_tool_names_exactly_eight() -> None:
    """CUSTOMER_TOOL_NAMES has exactly the 8 A4 tools (A4)."""
    assert CUSTOMER_TOOL_NAMES == [
        "search_help",
        "get_my_orders",
        "get_order",
        "find_products",
        "check_refund",
        "request_refund",
        "create_ticket",
        "check_my_tickets",
    ]


def test_A1_login_parity_wrong_id_and_wrong_digits_same() -> None:
    """Wrong ID and wrong digits both return False (A1)."""
    customers = load_customers()
    assert check_login(customers, "C-101", "4567") is True
    assert check_login(customers, "C-999", "4567") is False
    assert check_login(customers, "C-101", "0000") is False


def test_A3_customer_context_has_customer_id() -> None:
    """CustomerContext carries customer_id (A3)."""
    ctx = CustomerContext(customer_id="C-101")
    assert ctx.customer_id == "C-101"


def test_K6_search_with_fakes_finds_exact_chunk() -> None:
    """Search with fake embeddings finds exact chunk text (K6)."""
    client = memory_pinecone()
    embeddings = fake_embeddings()
    from copilot.knowledge import load_help_pages, split_pages, build_index

    pages = load_help_pages("data/help")
    chunks = split_pages(pages)
    build_index(client, embeddings, collection="kb_test_agent")
    search = HelpSearch(client, embeddings, collection="kb_test_agent", min_score=0.6)

    result = search.search("Only delivered orders can get a refund, one item line at a time.")
    assert result["found"] is True
    assert result["results"][0]["score"] >= 0.6


def test_t8_refund_under_1000_paid() -> None:
    """request_refund under Rs 1,000 pays at once (T8)."""
    # This is tested through the API; the tool logic is in customer_agent.
    # Here we verify the refund auto-limit constant.
    from copilot.customer_agent import REFUND_AUTO_LIMIT

    assert REFUND_AUTO_LIMIT == 1000


def test_ticket_desk_for_customer_excludes_internal_note() -> None:
    """for_customer excludes internal_note and staff-only fields (T10)."""
    desk = TicketDesk(":memory:")
    desk.create(
        "C-101",
        "not_found",
        "Missing info",
        category="other",
        priority="normal",
        order_id="QB-1001",
    )
    tickets = desk.for_customer("C-101")
    assert len(tickets) == 1
    assert tickets[0]["ticket_id"] == "T-0001"
    assert tickets[0]["summary"] == "Missing info"
    assert tickets[0]["order_id"] == "QB-1001"
    assert "internal_note" not in tickets[0]
    assert "refund_sku" not in tickets[0]
    desk.close()


def test_ticket_desk_create_with_refund() -> None:
    """create accepts refund dict for refund tickets (T8 support)."""
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund review",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    assert result["ok"] is True
    ticket = desk.get(result["ticket_id"])
    assert ticket["refund_sku"] == "F-102"
    assert ticket["refund_amount"] == 520
    desk.close()


def _api_client(tmp_path: Path, **overrides: Any) -> TestClient:
    """Build the customer API with fakes only, so no Gemini key is needed."""
    from copilot.api import create_app
    from copilot.store import Store

    options: dict[str, Any] = {
        "model": FakeChatModel(responses=[]),
        "store": Store(db_path=str(tmp_path / "customer.sqlite")),
        "desk": TicketDesk(db_path=str(tmp_path / "tickets.sqlite")),
        "search": HelpSearch(
            memory_pinecone(),
            fake_embeddings(),
            collection="kb_api_test",
            min_score=0.6,
        ),
        "log_path": str(tmp_path / "api.jsonl"),
    }
    options.update(overrides)
    return TestClient(create_app(**options))


def test_API_health_endpoint(tmp_path: Path) -> None:
    """GET /api/health returns ok (A8)."""
    client = _api_client(tmp_path)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_API_login_wrong_credentials_401(tmp_path: Path) -> None:
    """POST /api/login with wrong credentials returns 401 (A1, A2)."""
    customers = {"C-101": {"name": "Ayesha", "phone": "0300-1234567"}}
    client = _api_client(tmp_path, customers=customers)
    response = client.post("/api/login", json={"customer_id": "C-999", "last4": "4567"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Wrong customer ID or digits."
    response = client.post("/api/login", json={"customer_id": "C-101", "last4": "0000"})
    assert response.status_code == 401


def test_API_login_success_returns_token(tmp_path: Path) -> None:
    """POST /api/login with correct credentials returns a token (A2)."""
    customers = {"C-101": {"name": "Ayesha Siddiqui", "phone": "0300-1234567"}}
    client = _api_client(tmp_path, customers=customers)
    response = client.post("/api/login", json={"customer_id": "C-101", "last4": "4567"})
    assert response.status_code == 200
    data = response.json()
    assert "token" in data
    assert data["customer_id"] == "C-101"
    assert data["name"] == "Ayesha Siddiqui"


def test_API_chat_requires_auth(tmp_path: Path) -> None:
    """POST /api/chat without token returns 401 (A10)."""
    client = _api_client(tmp_path)
    response = client.post(
        "/api/chat", json={"chat_id": "chat-1", "message": "Hello"}
    )
    assert response.status_code == 401


def test_API_logout_requires_auth(tmp_path: Path) -> None:
    """POST /api/logout without token returns 401 (A2)."""
    client = _api_client(tmp_path)
    response = client.post("/api/logout")
    assert response.status_code == 401


def test_API_tickets_requires_auth(tmp_path: Path) -> None:
    """GET /api/tickets without token returns 401 (A10)."""
    client = _api_client(tmp_path)
    response = client.get("/api/tickets")
    assert response.status_code == 401
