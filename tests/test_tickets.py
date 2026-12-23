"""Feature 6 tickets tests: T1–T13, detect_handover, approve/reject."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from copilot import cli
from copilot.api import create_app
from copilot.customer_agent import (
    CUSTOMER_TOOL_NAMES,
    build_customer_agent,
    chat_once,
    load_customers,
)
from copilot.store import Store
from copilot.tickets import (
    REASONS,
    STATUSES,
    MOVES,
    detect_handover,
    TicketDesk,
    approve_refund_ticket,
    reject_refund_ticket,
)
from tests.fakes import FakeChatModel


class _StubSearch:
    """A help search that always says not found."""

    def search(self, query: str) -> dict[str, Any]:
        del query
        return {"found": False, "results": [], "error": None}


def _records(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _agent_harness(
    tmp_path: Path, model: FakeChatModel
) -> tuple[Any, Store, TicketDesk, Path]:
    store = Store()
    desk = TicketDesk(":memory:")
    log_path = tmp_path / "tickets.jsonl"
    agent = build_customer_agent(
        model=model,
        store=store,
        desk=desk,
        search=_StubSearch(),
        customers=load_customers(),
        log_path=str(log_path),
    )
    return agent, store, desk, log_path


def _api_harness(
    tmp_path: Path, responses: list[Any]
) -> tuple[TestClient, TicketDesk, Path]:
    model = FakeChatModel(responses=responses)
    store = Store(db_path=str(tmp_path / "api-store.sqlite"))
    desk = TicketDesk(db_path=str(tmp_path / "api-tickets.sqlite"))
    log_path = tmp_path / "api-tickets.jsonl"
    app = create_app(
        model=model,
        store=store,
        desk=desk,
        search=_StubSearch(),
        customers=load_customers(),
        log_path=str(log_path),
        frontend_origin="http://localhost:3000",
    )
    return TestClient(app), desk, log_path


def test_T1_ticket_desk_persists_across_reopen(tmp_path: Path) -> None:
    """Tickets, counters, and refunds survive closing and reopening SQLite (T1)."""
    db_path = str(tmp_path / "desk.sqlite")
    store = Store(db_path=db_path)
    desk = TicketDesk(db_path)
    paid = store.issue_refund("QB-1001", "F-102", "damaged")
    assert paid["ok"] is True
    assert paid["refund_id"] == "RF-0001"
    first = desk.create("C-101", "safety", "Fire in kitchen", category="other")
    assert first["ticket_id"] == "T-0001"
    store.close()
    desk.close()

    reopened_store = Store(db_path=db_path)
    reopened_desk = TicketDesk(db_path)
    assert [refund["refund_id"] for refund in reopened_store.list_refunds()] == ["RF-0001"]
    duplicate = reopened_store.issue_refund("QB-1001", "F-102", "damaged")
    assert duplicate["ok"] is False
    persisted = reopened_desk.get("T-0001")
    assert persisted is not None
    assert persisted["summary"] == "Fire in kitchen"
    second = reopened_desk.create("C-102", "legal", "Going to court", category="other")
    assert second["ticket_id"] == "T-0002"
    reopened_store.close()
    reopened_desk.close()


def test_T2_create_ticket_fields_and_masking() -> None:
    """Ticket fields are stored and the chat summary is masked and capped (T2)."""
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund for QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        chat_summary="Call 0300-1234567 or email ali@example.com " + "x" * 600,
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    ticket = desk.get(result["ticket_id"])
    assert ticket is not None
    for field in (
        "ticket_id",
        "customer_id",
        "order_id",
        "category",
        "priority",
        "status",
        "reason",
        "summary",
        "chat_summary",
        "created_at",
        "updated_at",
        "staff_reply",
        "internal_note",
        "refund_sku",
        "refund_amount",
        "refund_reason",
    ):
        assert field in ticket
    assert ticket["refund_reason"] == "damaged"
    assert len(ticket["chat_summary"]) <= 500
    assert "0300-1234567" not in ticket["chat_summary"]
    assert "ali@example.com" not in ticket["chat_summary"]
    assert "[PHONE]" in ticket["chat_summary"]
    assert "[EMAIL]" in ticket["chat_summary"]
    desk.close()


def test_T2_validation_rejects_bad_inputs() -> None:
    """Invalid reason, category, priority, or summary creates nothing (T2)."""
    desk = TicketDesk(":memory:")
    assert desk.create("C-101", "bogus", "Issue")["ok"] is False
    assert desk.create("C-101", "not_found", "x" * 201)["ok"] is False
    assert desk.create("C-101", "not_found", "")["ok"] is False
    assert desk.create("C-101", "not_found", "Issue", category="bogus")["ok"] is False
    assert desk.create("C-101", "not_found", "Issue", priority="bogus")["ok"] is False
    assert desk.open_tickets() == []
    assert desk.get("T-0001") is None
    desk.close()


def test_T3_allowed_and_denied_status_moves() -> None:
    """Every T3 move is enforced and denied moves keep the old status (T3)."""
    assert set(MOVES["open"]) == {"in_progress", "waiting_on_customer", "resolved"}
    assert set(MOVES["in_progress"]) == {"waiting_on_customer", "resolved"}
    assert set(MOVES["waiting_on_customer"]) == {"in_progress", "resolved"}
    assert set(MOVES["resolved"]) == {"closed", "in_progress"}
    assert MOVES["closed"] == frozenset()

    desk = TicketDesk(":memory:")
    counter = 0

    def fresh() -> str:
        nonlocal counter
        counter += 1
        return desk.create(f"C-{counter}", "not_found", "Issue")["ticket_id"]

    for target in ("in_progress", "waiting_on_customer", "resolved"):
        ticket_id = fresh()
        assert desk.set_status(ticket_id, target)["ok"] is True
        assert desk.get(ticket_id)["status"] == target
    for target in ("waiting_on_customer", "resolved"):
        ticket_id = fresh()
        desk.set_status(ticket_id, "in_progress")
        assert desk.set_status(ticket_id, target)["ok"] is True
    for target in ("in_progress", "resolved"):
        ticket_id = fresh()
        desk.set_status(ticket_id, "waiting_on_customer")
        assert desk.set_status(ticket_id, target)["ok"] is True
    for target in ("closed", "in_progress"):
        ticket_id = fresh()
        desk.set_status(ticket_id, "resolved")
        assert desk.set_status(ticket_id, target)["ok"] is True
    closed = fresh()
    desk.set_status(closed, "resolved")
    desk.set_status(closed, "closed")
    for target in STATUSES:
        assert desk.set_status(closed, target)["ok"] is False
        assert desk.get(closed)["status"] == "closed"
    assert desk.reply(closed, "Too late")["ok"] is False
    assert desk.get(closed)["status"] == "closed"
    resolved_reply = fresh()
    desk.set_status(resolved_reply, "resolved")
    assert desk.reply(resolved_reply, "Too late")["ok"] is False
    assert desk.get(resolved_reply)["status"] == "resolved"

    for start, target in (
        ("open", "closed"),
        ("in_progress", "open"),
        ("waiting_on_customer", "open"),
        ("resolved", "waiting_on_customer"),
    ):
        ticket_id = fresh()
        desk.set_status(ticket_id, start)
        assert desk.set_status(ticket_id, target)["ok"] is False
        assert desk.get(ticket_id)["status"] == start
    desk.close()


def test_T4_reason_priority_defaults_and_higher_wins() -> None:
    """Reason defaults apply and neither explicit nor reason priority is lowered (T4)."""
    desk = TicketDesk(":memory:")
    for index, (reason, expected) in enumerate(REASONS.items()):
        result = desk.create(f"C-{index}", reason, f"Issue {reason}")
        assert result["ok"] is True
        assert desk.get(result["ticket_id"])["priority"] == expected
    low_reason = desk.create("C-100", "not_found", "Low explicit", priority="low")
    assert desk.get(low_reason["ticket_id"])["priority"] == "normal"
    high_reason = desk.create("C-101", "safety", "Low explicit", priority="low")
    assert desk.get(high_reason["ticket_id"])["priority"] == "urgent"
    urgent = desk.create("C-102", "not_found", "Urgent explicit", priority="urgent")
    assert desk.get(urgent["ticket_id"])["priority"] == "urgent"
    review = desk.create("C-103", "refund_review", "Review")
    assert desk.get(review["ticket_id"])["priority"] == "high"
    desk.close()


def test_T5_detect_handover_phrases_and_precedence() -> None:
    """All T5 phrases match with any case/spacing; precedence is safety/legal/person (T4, T5)."""
    for phrase in (
        "HUMAN",
        "real   person",
        "talk   to   someone",
        "talk to a PERSON",
        "customer  care",
        "MANAGER",
        "agent   se   baat",
        "insaan se baat",
        "kisi  se  baat",
        "banday se baat",
    ):
        assert detect_handover(f"I want {phrase}") == "asked_for_human"
    assert detect_handover("humanitarian") is None
    assert detect_handover("fire then lawyer then human") == "safety"
    assert detect_handover("lawyer then human") == "legal"
    assert detect_handover("human") == "asked_for_human"


def test_T1_ticket_desk_persists_in_sqlite() -> None:
    """TicketDesk works with :memory: and file-backed SQLite (T1)."""
    desk = TicketDesk(":memory:")
    result = desk.create("C-101", "safety", "Fire in kitchen", category="other")
    assert result["ok"] is True
    assert result["ticket_id"] == "T-0001"
    desk.close()


def test_T2_ticket_has_all_fields() -> None:
    """A ticket has every T2 field (T2)."""
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund for QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    ticket = desk.get(result["ticket_id"])
    assert ticket is not None
    for field in (
        "ticket_id",
        "customer_id",
        "order_id",
        "category",
        "priority",
        "status",
        "reason",
        "summary",
        "chat_summary",
        "created_at",
        "updated_at",
        "staff_reply",
        "internal_note",
        "refund_sku",
        "refund_amount",
    ):
        assert field in ticket
    assert ticket["refund_sku"] == "F-102"
    assert ticket["refund_amount"] == 520
    desk.close()


def test_T3_status_transitions_allowed() -> None:
    """Allowed status changes work (T3)."""
    desk = TicketDesk(":memory:")
    result = desk.create("C-101", "not_found", "Help not found", category="other")
    ticket_id = result["ticket_id"]
    assert desk.set_status(ticket_id, "in_progress")["ok"] is True
    assert desk.set_status(ticket_id, "resolved")["ok"] is True
    assert desk.set_status(ticket_id, "closed")["ok"] is True
    # Closed is final
    assert desk.set_status(ticket_id, "open")["ok"] is False
    desk.close()


def test_T3_status_transitions_refused() -> None:
    """Disallowed status changes are refused (T3)."""
    desk = TicketDesk(":memory:")
    result = desk.create("C-101", "not_found", "Help not found", category="other")
    ticket_id = result["ticket_id"]
    # open -> closed is not allowed
    assert desk.set_status(ticket_id, "closed")["ok"] is False
    desk.close()


def test_T5_detect_handover_safety() -> None:
    """Safety words detect handover (T5, R21)."""
    assert detect_handover("There is a fire") == "safety"
    assert detect_handover("smoke coming from the kettle") == "safety"
    assert detect_handover("I got a shock") == "safety"
    assert detect_handover("aag lagi hai") == "safety"


def test_T5_detect_handover_legal() -> None:
    """Legal words detect handover (T5, R22)."""
    assert detect_handover("I will call my lawyer") == "legal"
    assert detect_handover("I'll go to court") == "legal"
    assert detect_handover("this will go viral on facebook") == "legal"


def test_T5_detect_handover_person() -> None:
    """Person phrases detect handover (T5)."""
    assert detect_handover("talk to a human") == "asked_for_human"
    assert detect_handover("I want a real person") == "asked_for_human"
    assert detect_handover("agent se baat karni hai") == "asked_for_human"
    assert detect_handover("kisi se baat karni hai") == "asked_for_human"


def test_T5_detect_handover_none() -> None:
    """No handover when no trigger words (T5)."""
    assert detect_handover("where is my order") is None
    assert detect_handover("I want a refund for my kettle") is None


def test_T7_dedupe_same_order() -> None:
    """Second handover for same customer+order returns existing ticket (T7)."""
    desk = TicketDesk(":memory:")
    first = desk.create("C-101", "not_found", "Page not found", category="other", order_id="QB-1001")
    assert first["existing"] is False
    second = desk.create("C-101", "not_found", "Still not found", category="other", order_id="QB-1001")
    assert second["existing"] is True
    assert second["ticket_id"] == first["ticket_id"]
    ticket = desk.get(first["ticket_id"])
    assert "Still not found" in ticket["internal_note"]
    desk.close()


def test_T7_dedupe_same_reason_no_order() -> None:
    """Second handover for same customer+reason (no order) returns existing (T7)."""
    desk = TicketDesk(":memory:")
    first = desk.create("C-101", "asked_for_human", "Talk to someone", category="other")
    assert first["existing"] is False
    second = desk.create("C-101", "asked_for_human", "Talk to someone else", category="other")
    assert second["existing"] is True
    assert second["ticket_id"] == first["ticket_id"]
    desk.close()


def test_T7_different_orders_separate_tickets() -> None:
    """Different orders get separate tickets (T7)."""
    desk = TicketDesk(":memory:")
    first = desk.create("C-101", "not_found", "QB-1001 not found", category="other", order_id="QB-1001")
    second = desk.create("C-101", "not_found", "QB-1002 not found", category="other", order_id="QB-1002")
    assert second["existing"] is False
    assert second["ticket_id"] != first["ticket_id"]
    desk.close()


def test_T10_for_customer_field_whitelist() -> None:
    """for_customer returns only T10 fields (T10)."""
    desk = TicketDesk(":memory:")
    desk.create("C-101", "safety", "Fire in kitchen", category="other", priority="urgent")
    desk.create("C-102", "legal", "Going to court", category="other", priority="high")
    tickets = desk.for_customer("C-101")
    assert len(tickets) == 1
    t = tickets[0]
    assert set(t.keys()) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
    desk.close()


def test_T11_open_tickets_ordering() -> None:
    """open_tickets returns urgent first, then oldest (T11)."""
    desk = TicketDesk(":memory:")
    desk.create("C-101", "not_found", "Low priority", category="other", priority="low")
    desk.create("C-102", "safety", "Fire", category="other", priority="urgent")
    desk.create("C-103", "legal", "Court case", category="other", priority="normal")
    tickets = desk.open_tickets()
    assert tickets[0]["priority"] == "urgent"
    assert tickets[1]["priority"] == "high"
    assert tickets[2]["priority"] == "normal"
    # Resolved tickets excluded
    desk.set_status(tickets[1]["ticket_id"], "resolved")
    tickets = desk.open_tickets()
    assert len(tickets) == 2
    desk.close()


def test_approve_refund_ticket_success() -> None:
    """approve_refund_ticket pays the refund and resolves (T8, R14)."""
    from copilot.store import Store

    store = Store(db_path=":memory:")
    desk = TicketDesk(db_path=":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    ticket_id = result["ticket_id"]
    outcome = approve_refund_ticket(desk, store, ticket_id)
    assert outcome["ok"] is True
    assert outcome["refund_id"] == "RF-0001"
    assert outcome["amount"] == 520
    assert desk.get(ticket_id)["status"] == "resolved"
    store.close()
    desk.close()


def test_approve_refund_ticket_ineligible() -> None:
    """approve_refund_ticket refuses when item no longer eligible (R14)."""
    from copilot.store import Store

    store = Store(db_path=":memory:")
    desk = TicketDesk(db_path=":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    ticket_id = result["ticket_id"]
    # Pay it first
    approve_refund_ticket(desk, store, ticket_id)
    # Try again - already refunded, so not eligible
    outcome = approve_refund_ticket(desk, store, ticket_id)
    assert outcome["ok"] is False
    store.close()
    desk.close()


def test_reject_refund_ticket() -> None:
    """reject_refund_ticket saves reason and resolves (T8)."""
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    ticket_id = result["ticket_id"]
    outcome = reject_refund_ticket(desk, ticket_id, "Item was used")
    assert outcome["ok"] is True
    ticket = desk.get(ticket_id)
    assert ticket["status"] == "resolved"
    assert "Rejected: Item was used" in ticket["staff_reply"]
    desk.close()


def test_detect_handover_order_safety_legal_person() -> None:
    """detect_handover checks safety, then legal, then person (T4)."""
    assert detect_handover("fire and lawyer") == "safety"
    assert detect_handover("lawyer and human") == "legal"
    assert detect_handover("human") == "asked_for_human"


def test_T6_ticket_triage_sets_category_priority_and_order(tmp_path: Path) -> None:
    """create_ticket stores triage category, owned order ID, and higher priority (T6)."""
    model = FakeChatModel(
        responses=[
            {
                "name": "create_ticket",
                "args": {"summary": "My issue", "reason": "not_found", "order_id": None},
            },
            "I created a ticket.",
        ],
        structured_responses=[
            {
                "category": "product_question",
                "priority": "high",
                "language": "english",
                "order_id": "QB-1001",
                "summary": "Issue about QB-1001",
                "needs_human": True,
            }
        ],
    )
    agent, store, desk, log_path = _agent_harness(tmp_path, model)
    result = chat_once(agent, "C-101", "triage-1", "The help page did not answer me")
    ticket = desk.get("T-0001")
    assert result["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert ticket is not None
    assert ticket["category"] == "product_question"
    assert ticket["priority"] == "high"
    assert ticket["order_id"] == "QB-1001"
    assert ticket["reason"] == "not_found"
    assert model.structured_inputs
    events = _records(log_path)
    assert any(
        record["event"] == "ticket_created" and record["ticket_id"] == "T-0001"
        for record in events
    )
    assert any(
        record["event"] == "escalated"
        and record["reason"] == "not_found"
        and record["ticket_id"] == "T-0001"
        for record in events
    )
    store.close()
    desk.close()


def test_T6_ticket_triage_failure_keeps_ticket(tmp_path: Path) -> None:
    """Triage failure still creates the ticket with reason defaults (T6)."""
    model = FakeChatModel(
        responses=[
            {
                "name": "create_ticket",
                "args": {"summary": "Broken help page", "reason": "not_found", "order_id": None},
            },
            "I created a ticket for our team.",
        ]
    )
    agent, store, desk, _log_path = _agent_harness(tmp_path, model)
    result = chat_once(agent, "C-101", "triage-fail", "The help page is broken")
    ticket = desk.get("T-0001")
    assert result["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert ticket is not None
    assert ticket["category"] == "other"
    assert ticket["priority"] == "normal"
    assert ticket["summary"] == "Broken help page"
    store.close()
    desk.close()


def test_T7_duplicate_open_ticket_keeps_higher_priority() -> None:
    """Duplicate open ticket adds a note and keeps the higher priority (T7)."""
    desk = TicketDesk(":memory:")
    first = desk.create(
        "C-101", "asked_for_human", "Need a person", category="other", priority="low"
    )
    assert desk.get(first["ticket_id"])["priority"] == "normal"
    second = desk.create(
        "C-101",
        "asked_for_human",
        "Second request",
        category="complaint",
        priority="urgent",
        order_id=None,
    )
    assert second["existing"] is True
    assert second["ticket_id"] == first["ticket_id"]
    ticket = desk.get(first["ticket_id"])
    assert ticket["priority"] == "urgent"
    assert ticket["summary"] == "Need a person"
    assert "Second request" in ticket["internal_note"]
    assert len(desk.open_tickets()) == 1
    desk.close()


def test_T7_separate_customers_and_orders_get_separate_tickets() -> None:
    """Different customers or different orders never deduplicate together (T7)."""
    desk = TicketDesk(":memory:")
    first = desk.create(
        "C-101", "not_found", "Issue one", order_id="QB-1001"
    )
    other_customer = desk.create(
        "C-102", "not_found", "Issue two", order_id="QB-1001"
    )
    other_order = desk.create(
        "C-101", "not_found", "Issue three", order_id="QB-1002"
    )
    other_reason = desk.create(
        "C-101", "asked_for_human", "Issue four", order_id=None
    )
    ids = {
        first["ticket_id"],
        other_customer["ticket_id"],
        other_order["ticket_id"],
        other_reason["ticket_id"],
    }
    assert len(ids) == 4
    assert all(item["ok"] for item in (first, other_customer, other_order, other_reason))
    desk.close()


def test_T8_small_refund_paid_immediately_and_logged(tmp_path: Path) -> None:
    """Eligible refund of Rs 1,000 or less is paid at once and logs refund_paid (T8)."""
    model = FakeChatModel(
        responses=[
            {
                "name": "request_refund",
                "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
            },
            "Your refund is paid.",
        ]
    )
    agent, store, desk, log_path = _agent_harness(tmp_path, model)
    result = chat_once(agent, "C-101", "small-refund", "Refund my damaged milk")
    assert result["ticket"] is None
    refunds = store.list_refunds()
    assert len(refunds) == 1
    assert refunds[0]["refund_id"] == "RF-0001"
    assert refunds[0]["amount"] == 520
    assert desk.open_tickets() == []
    events = _records(log_path)
    assert any(
        record["event"] == "refund_paid"
        and record["refund_id"] == "RF-0001"
        and record["amount"] == 520
        for record in events
    )
    assert not [record for record in events if record["event"] == "ticket_created"]
    store.close()
    desk.close()


def test_T8_large_eligible_refund_becomes_triage_ticket(tmp_path: Path) -> None:
    """Eligible refund over Rs 1,000 pays nothing and creates a triaged ticket (T8, T6)."""
    model = FakeChatModel(
        responses=[
            {
                "name": "request_refund",
                "args": {"order_id": "QB-1001", "sku": "G-201", "reason": "damaged"},
            },
            "This refund needs our team's review.",
        ],
        structured_responses=[
            {
                "category": "refund",
                "priority": "urgent",
                "language": "english",
                "order_id": "QB-1001",
                "summary": "Refund review for QB-1001 G-201",
                "needs_human": True,
            }
        ],
    )
    agent, store, desk, log_path = _agent_harness(tmp_path, model)
    result = chat_once(agent, "C-101", "large-refund", "Refund my damaged rice")
    assert result["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert store.list_refunds() == []
    ticket = desk.get("T-0001")
    assert ticket is not None
    assert ticket["reason"] == "refund_review"
    assert ticket["category"] == "refund"
    assert ticket["priority"] == "urgent"
    assert ticket["order_id"] == "QB-1001"
    assert ticket["refund_sku"] == "G-201"
    assert ticket["refund_amount"] == 2350
    events = _records(log_path)
    assert not [record for record in events if record["event"] == "refund_paid"]
    assert any(
        record["event"] == "refund_ticket"
        and record["ticket_id"] == "T-0001"
        and record["amount"] == 2350
        for record in events
    )
    assert any(
        record["event"] == "escalated"
        and record["reason"] == "refund_review"
        and record["ticket_id"] == "T-0001"
        for record in events
    )
    store.close()
    desk.close()


def test_T8_ineligible_refund_creates_nothing(tmp_path: Path) -> None:
    """Ineligible refund is refused and leaves no ticket, refund, or refund log (T8)."""
    model = FakeChatModel(
        responses=[
            {
                "name": "request_refund",
                "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "changed_mind"},
            },
            "That item is not eligible.",
        ]
    )
    agent, store, desk, log_path = _agent_harness(tmp_path, model)
    result = chat_once(agent, "C-101", "ineligible-refund", "I changed my mind")
    assert result["ticket"] is None
    assert store.list_refunds() == []
    assert desk.open_tickets() == []
    events = _records(log_path)
    assert not [
        record
        for record in events
        if record["event"] in {"refund_paid", "refund_ticket", "ticket_created"}
    ]
    store.close()
    desk.close()


def test_T8_approve_refund_rechecks_and_resolves() -> None:
    """Staff approve pays after a fresh rule check and resolves the ticket (T8)."""
    store = Store(db_path=":memory:")
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    outcome = approve_refund_ticket(desk, store, result["ticket_id"])
    assert outcome == {"ok": True, "refund_id": "RF-0001", "amount": 520}
    assert desk.get(result["ticket_id"])["status"] == "resolved"
    store.close()
    desk.close()


def test_T8_approve_refund_refused_when_no_longer_eligible() -> None:
    """If the item was already refunded, staff approval pays nothing and keeps it open (T8)."""
    store = Store(db_path=":memory:")
    desk = TicketDesk(":memory:")
    presale = store.issue_refund("QB-1001", "F-102", "damaged")
    assert presale["ok"] is True
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    outcome = approve_refund_ticket(desk, store, result["ticket_id"])
    assert outcome["ok"] is False
    assert "refund_id" not in outcome
    assert len(store.list_refunds()) == 1
    ticket = desk.get(result["ticket_id"])
    assert ticket["status"] == "open"
    assert "Refund approval failed" in ticket["internal_note"]
    store.close()
    desk.close()


def test_T8_reject_refund_replies_and_resolves() -> None:
    """Staff rejection stores the reason as staff reply and resolves without paying (T8)."""
    store = Store(db_path=":memory:")
    desk = TicketDesk(":memory:")
    result = desk.create(
        "C-101",
        "refund_review",
        "Refund QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    outcome = reject_refund_ticket(desk, result["ticket_id"], "Item was used")
    assert outcome["ok"] is True
    ticket = desk.get(result["ticket_id"])
    assert ticket["status"] == "resolved"
    assert ticket["staff_reply"] == "Rejected: Item was used"
    assert store.list_refunds() == []
    store.close()
    desk.close()


def test_T9_api_handover_reply_includes_ticket_suffix(tmp_path: Path) -> None:
    """API handover creates a ticket before the agent and ends reply with T9 line (T9, T4)."""
    client, desk, log_path = _api_harness(
        tmp_path, ["Connecting you with our team."]
    )
    login = client.post(
        "/api/login", json={"customer_id": "C-101", "last4": "4567"}
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    response = client.post(
        "/api/chat",
        headers=headers,
        json={"chat_id": "handover-1", "message": "I want to talk to a person"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ticket"] == {"ticket_id": "T-0001", "status": "open"}
    assert body["reply"].endswith(
        "Ticket T-0001 (open). Our team replies within 24 hours."
    )
    ticket = desk.get("T-0001")
    assert ticket is not None
    assert ticket["customer_id"] == "C-101"
    assert ticket["reason"] == "asked_for_human"
    events = _records(log_path)
    assert any(
        record["event"] == "escalated"
        and record["reason"] == "asked_for_human"
        and record["ticket_id"] == "T-0001"
        for record in events
    )


def test_T10_customer_ticket_whitelist_and_privacy() -> None:
    """for_customer exposes only T10 fields and only that customer's tickets (T10)."""
    desk = TicketDesk(":memory:")
    desk.create(
        "C-101",
        "refund_review",
        "My refund issue",
        category="refund",
        priority="high",
        order_id="QB-1001",
        chat_summary="Private chat summary",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    desk.create("C-101", "asked_for_human", "Need a person")
    desk.create("C-102", "safety", "Other customer fire")
    own = desk.for_customer("C-101")
    assert len(own) == 2
    assert all(
        set(item) == {"ticket_id", "status", "summary", "order_id", "staff_reply"}
        for item in own
    )
    assert all("Other customer" not in item["summary"] for item in own)
    assert all("Private chat summary" not in str(item) for item in own)
    assert len(desk.for_customer("C-102")) == 1
    desk.close()


def test_T11_open_tickets_urgent_first_then_oldest() -> None:
    """Open tickets sort by priority then age, excluding resolved and closed (T11)."""
    desk = TicketDesk(":memory:")
    normal_old = desk.create("C-101", "not_found", "Old normal")
    normal_new = desk.create("C-102", "asked_for_human", "New normal")
    high = desk.create("C-103", "legal", "High legal")
    urgent = desk.create("C-104", "safety", "Urgent safety")
    ids = [item["ticket_id"] for item in desk.open_tickets()]
    assert ids == [
        urgent["ticket_id"],
        high["ticket_id"],
        normal_old["ticket_id"],
        normal_new["ticket_id"],
    ]
    desk.set_status(urgent["ticket_id"], "resolved")
    desk.set_status(high["ticket_id"], "resolved")
    desk.set_status(high["ticket_id"], "closed")
    assert [item["ticket_id"] for item in desk.open_tickets()] == [
        normal_old["ticket_id"],
        normal_new["ticket_id"],
    ]
    desk.close()


def test_T11_staff_cli_reply_status_approve_and_logs(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Staff CLI lists, opens, replies, updates status, approves, rejects, and logs (T11, T12)."""
    db_path = tmp_path / "staff-desk.sqlite"
    monkeypatch.setenv("DB_PATH", str(db_path))
    store = Store(db_path=str(db_path))
    desk = TicketDesk(str(db_path))
    normal = desk.create("C-101", "asked_for_human", "Need a person")
    refund = desk.create(
        "C-101",
        "refund_review",
        "Refund review for QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    rejected = desk.create(
        "C-102",
        "refund_review",
        "Refund review for QB-1001 F-102",
        category="refund",
        priority="high",
        order_id="QB-1001",
        refund={"sku": "F-102", "amount": 520, "refund_reason": "damaged"},
    )
    store.close()
    desk.close()

    log_path = tmp_path / "staff.jsonl"
    output: list[str] = []
    cli.main(
        ["staff", "tickets"], output_fn=output.append, log_path=str(log_path)
    )
    listing = "\n".join(output)
    assert listing.index(refund["ticket_id"]) < listing.index(normal["ticket_id"])
    cli.main(
        ["staff", "ticket", refund["ticket_id"]],
        output_fn=output.append,
        log_path=str(log_path),
    )
    detail = json.loads(output[-1])
    assert detail["refund_sku"] == "F-102"
    assert detail["refund_amount"] == 520
    cli.main(
        ["staff", "reply", normal["ticket_id"], "We will call you."],
        output_fn=output.append,
        log_path=str(log_path),
    )
    cli.main(
        ["staff", "status", normal["ticket_id"], "resolved"],
        output_fn=output.append,
        log_path=str(log_path),
    )
    cli.main(
        ["staff", "approve", refund["ticket_id"]],
        output_fn=output.append,
        log_path=str(log_path),
    )
    cli.main(
        ["staff", "reject", rejected["ticket_id"], "Item was used"],
        output_fn=output.append,
        log_path=str(log_path),
    )

    reopened_store = Store(db_path=str(db_path))
    reopened_desk = TicketDesk(str(db_path))
    normal_ticket = reopened_desk.get(normal["ticket_id"])
    assert normal_ticket["status"] == "resolved"
    assert normal_ticket["staff_reply"] == "We will call you."
    approved = reopened_desk.get(refund["ticket_id"])
    assert approved["status"] == "resolved"
    reject_ticket = reopened_desk.get(rejected["ticket_id"])
    assert reject_ticket["status"] == "resolved"
    assert "Rejected: Item was used" in reject_ticket["staff_reply"]
    refunds = reopened_store.list_refunds()
    assert len(refunds) == 1
    assert refunds[0]["refund_id"] == "RF-0001"
    assert refunds[0]["amount"] == 520
    events = _records(log_path)
    assert any(
        record["event"] == "refund_paid"
        and record["ticket_id"] == refund["ticket_id"]
        and record["amount"] == 520
        for record in events
    )
    assert any(
        record["event"] == "ticket_updated"
        and record["ticket_id"] == normal["ticket_id"]
        and record["status"] == "waiting_on_customer"
        for record in events
    )
    assert any(
        record["event"] == "ticket_updated"
        and record["ticket_id"] == normal["ticket_id"]
        and record["status"] == "resolved"
        for record in events
    )
    reopened_store.close()
    reopened_desk.close()


def test_T12_ticket_lifecycle_logs_events(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Staff reply and status update write ticket_updated log events (T12)."""
    db_path = tmp_path / "log-desk.sqlite"
    monkeypatch.setenv("DB_PATH", str(db_path))
    desk = TicketDesk(str(db_path))
    desk.create("C-101", "not_found", "Help not found")
    desk.close()
    log_path = tmp_path / "lifecycle.jsonl"
    output: list[str] = []
    cli.main(
        ["staff", "reply", "T-0001", "We are checking."],
        output_fn=output.append,
        log_path=str(log_path),
    )
    cli.main(
        ["staff", "status", "T-0001", "resolved"],
        output_fn=output.append,
        log_path=str(log_path),
    )
    events = _records(log_path)
    assert any(
        record["event"] == "ticket_updated"
        and record["ticket_id"] == "T-0001"
        and record["status"] == "waiting_on_customer"
        for record in events
    )
    assert any(
        record["event"] == "ticket_updated"
        and record["ticket_id"] == "T-0001"
        and record["status"] == "resolved"
        for record in events
    )


def test_T13_customer_tools_cannot_approve_or_set_status() -> None:
    """Customers have no approve/reject/status tools (T13)."""
    assert set(CUSTOMER_TOOL_NAMES) == {
        "search_help",
        "get_my_orders",
        "get_order",
        "find_products",
        "check_refund",
        "request_refund",
        "create_ticket",
        "check_my_tickets",
    }
    assert not any(
        word in name
        for name in CUSTOMER_TOOL_NAMES
        for word in ("approve", "reject", "status", "refund_review")
    )
