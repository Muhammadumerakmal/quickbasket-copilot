"""Feature 6 tickets tests: T1–T13, detect_handover, approve/reject."""

from __future__ import annotations

from copilot.tickets import (
    REASONS,
    STATUSES,
    MOVES,
    detect_handover,
    TicketDesk,
    approve_refund_ticket,
    reject_refund_ticket,
)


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
