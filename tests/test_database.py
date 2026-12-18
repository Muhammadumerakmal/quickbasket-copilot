"""Persistence, session isolation, audit, and rate-limit tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from copilot.database import Database


def _db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.sqlite")
    database.initialize()
    return database


def _ticket(database: Database, **overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "session_id": "thread-1",
        "summary": "Broken kettle",
        "category": "complaint",
        "priority": "high",
        "order_id": "QB-1003",
        "status": "open",
        "created_at": "2026-12-18T10:00:00+00:00",
    }
    record["ticket_id"] = overrides.get("ticket_id") or database.next_id("T")
    record.update(overrides)
    database.insert_ticket(record)
    return record


def test_database_next_ids_are_sequential(tmp_path: Path) -> None:
    database = _db(tmp_path)

    assert [database.next_id("T") for _ in range(3)] == ["T-0001", "T-0002", "T-0003"]
    assert [database.next_id("RF") for _ in range(2)] == ["RF-0001", "RF-0002"]


def test_database_sessions_and_thread_isolation(tmp_path: Path) -> None:
    database = _db(tmp_path)

    first = database.bind_session("token-a", "alice")
    second = database.bind_session("token-b", "bob")

    assert first["thread_id"] != second["thread_id"]
    assert database.session_owner("token-a") == "alice"
    assert database.current_thread("token-a") == first["thread_id"]
    with pytest.raises(ValueError):
        database.bind_session("token-a", "bob")

    new_thread = "new-thread"
    database.set_current_thread("token-a", new_thread)
    assert database.current_thread("token-a") == new_thread
    database.delete_session("token-a")
    assert database.session_owner("token-a") is None


def test_database_thread_owners_refuse_takeover(tmp_path: Path) -> None:
    database = _db(tmp_path)

    database.bind_thread_owner("thread-1", "alice")
    assert database.thread_owner("thread-1") == "alice"
    database.bind_thread_owner("thread-1", "alice")
    with pytest.raises(ValueError):
        database.bind_thread_owner("thread-1", "bob")
    assert database.thread_owner("thread-2") is None
    with pytest.raises(ValueError):
        database.bind_thread_owner("thread-2", "  ")


def test_database_tickets_filters_and_status(tmp_path: Path) -> None:
    database = _db(tmp_path)
    _ticket(database, ticket_id=database.next_id("T"), summary="Broken kettle", priority="high")
    _ticket(
        database,
        ticket_id=database.next_id("T"),
        summary="Late delivery",
        category="delivery_problem",
        priority="normal",
        order_id="QB-1017",
    )

    assert len(database.list_tickets()) == 2
    assert [row["summary"] for row in database.list_tickets(search="kettle")] == ["Broken kettle"]
    assert len(database.list_tickets(category="delivery_problem")) == 1
    assert len(database.list_tickets(priority="high")) == 1
    assert len(database.list_tickets(status="open")) == 2

    assert database.update_ticket_status("T-0001", "resolved") is True
    assert database.update_ticket_status("T-9999", "resolved") is False
    assert database.get_ticket("T-0001")["status"] == "resolved"
    assert len(database.list_tickets(status="resolved")) == 1


def test_database_refunds_persist_and_reject_duplicates(tmp_path: Path) -> None:
    database = _db(tmp_path)
    record = {
        "refund_id": database.next_id("RF"),
        "session_id": "thread-1",
        "order_id": "QB-1001",
        "sku": "F-102",
        "reason": "damaged",
        "amount": 520,
        "decision": "approve",
        "actor": "alice",
        "created_at": "2026-12-18T10:00:00+00:00",
    }
    database.insert_refund(record)

    with pytest.raises(sqlite3.IntegrityError):
        database.insert_refund({**record, "refund_id": database.next_id("RF")})

    assert database.list_refunds(search="QB-1001")[0]["amount"] == 520
    assert database.stats()["approved_refunds"] == 1
    assert database.stats()["refund_amount"] == 520


def test_database_messages_and_pending_approvals_are_session_scoped(tmp_path: Path) -> None:
    database = _db(tmp_path)
    database.insert_message("thread-a", "user", "Hello")
    database.insert_message("thread-a", "assistant", "Hi")
    database.insert_message("thread-b", "user", "Other chat")

    assert [row["content"] for row in database.list_messages("thread-a")] == ["Hello", "Hi"]
    assert len(database.list_messages("thread-b")) == 1

    requests = [{"name": "issue_refund", "args": {"order_id": "QB-1001"}}]
    database.set_pending("thread-a", "thread-a", requests)
    assert database.get_pending("thread-a")["requests"] == requests
    assert database.get_pending("thread-b") is None
    database.clear_pending("thread-a")
    assert database.get_pending("thread-a") is None


def test_database_audit_and_stats(tmp_path: Path) -> None:
    database = _db(tmp_path)
    database.record_audit("alice", "refund_approve", "thread-1", {"reason": "ok"})
    database.record_audit("alice", "ticket_status", "T-0001", {"status": "resolved"})

    audit = database.list_audit()
    assert [row["action"] for row in audit] == ["ticket_status", "refund_approve"]
    assert audit[0]["actor"] == "alice"

    _ticket(database, priority="urgent", status="open")
    database.insert_message("thread-1", "user", "Hello")
    stats = database.stats()
    assert stats["total_tickets"] == 1
    assert stats["open_tickets"] == 1
    assert stats["urgent_tickets"] == 1
    assert stats["chat_messages"] == 1
    assert stats["audit_events"] == 2


def test_database_rate_limit_uses_rolling_window(tmp_path: Path) -> None:
    database = _db(tmp_path)

    assert database.allow_rate("chat", limit=2, window_seconds=60, now=1000.0) is True
    assert database.allow_rate("chat", limit=2, window_seconds=60, now=1001.0) is True
    assert database.allow_rate("chat", limit=2, window_seconds=60, now=1002.0) is False
    assert database.allow_rate("chat", limit=2, window_seconds=60, now=1061.0) is True


def test_database_reopens_with_persisted_data(tmp_path: Path) -> None:
    path = tmp_path / "app.sqlite"
    first = Database(path)
    first.initialize()
    _ticket(first, ticket_id=first.next_id("T"))
    first.close()

    second = Database(path)
    second.initialize()
    assert len(second.list_tickets()) == 1
    assert second.next_id("T") == "T-0002"


def test_database_masks_personal_data_before_storage(tmp_path: Path) -> None:
    database = _db(tmp_path)
    _ticket(
        database,
        summary="Call 0300-1234567, CNIC 12345-1234567-1",
    )
    database.insert_message(
        "thread-1",
        "user",
        "Email name@example.com or card 4111 1111 1111 1111",
    )
    database.set_pending(
        "thread-1",
        "thread-1",
        [
            {
                "name": "issue_refund",
                "args": {"reason": "Call 0300-1234567"},
            }
        ],
    )
    database.record_audit(
        "alice",
        "refund_approve",
        "thread-1",
        {
            "reason": "Customer 0300-1234567",
            "api_key": "should-never-be-stored",
        },
    )

    summary = database.list_tickets()[0]["summary"]
    assert "[PHONE]" in summary
    assert "[CNIC]" in summary
    assert "0300-1234567" not in summary

    message = database.list_messages("thread-1")[0]["content"]
    assert "[EMAIL]" in message
    assert "[CARD]" in message

    pending = database.get_pending("thread-1")
    assert pending is not None
    assert pending["requests"][0]["args"]["reason"] == "Call [PHONE]"

    details = database.list_audit()[0]["details"]
    assert details["reason"] == "Customer [PHONE]"
    assert details["api_key"] == "[REDACTED]"