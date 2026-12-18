"""Persistent Store tests for real ticket and refund records."""

from __future__ import annotations

from pathlib import Path

from copilot.database import Database
from copilot.persistent_store import PersistentStore


def _database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.sqlite")
    database.initialize()
    return database


def test_persistent_store_allocates_global_ticket_ids(tmp_path: Path) -> None:
    database = _database(tmp_path)
    first = PersistentStore(database, session_id="thread-a", actor="alice", today="2026-12-21")
    second = PersistentStore(database, session_id="thread-b", actor="bob", today="2026-12-21")

    first_result = first.create_ticket("First ticket", "other", "normal")
    second_result = second.create_ticket("Second ticket", "complaint", "high")

    assert first_result == {"ok": True, "ticket_id": "T-0001"}
    assert second_result == {"ok": True, "ticket_id": "T-0002"}
    records = database.list_tickets()
    assert {row["ticket_id"] for row in records} == {"T-0001", "T-0002"}
    assert all(row["status"] == "open" for row in records)
    assert {row["session_id"] for row in records} == {"thread-a", "thread-b"}


def test_persistent_store_refunds_are_persisted_and_not_duplicated(tmp_path: Path) -> None:
    database = _database(tmp_path)
    first = PersistentStore(database, session_id="thread-a", actor="alice", today="2026-12-21")
    second = PersistentStore(database, session_id="thread-b", actor="bob", today="2026-12-21")

    result = first.issue_refund("QB-1001", "F-102", "damaged")
    assert result == {"ok": True, "refund_id": "RF-0001", "amount": 520}

    records = database.list_refunds()
    assert len(records) == 1
    assert records[0]["actor"] == "alice"
    assert records[0]["session_id"] == "thread-a"

    check = second.check_refund("QB-1001", "F-102", "damaged")
    assert check["eligible"] is False
    duplicate = second.issue_refund("QB-1001", "F-102", "damaged")
    assert duplicate["ok"] is False
    assert len(database.list_refunds()) == 1


def test_persistent_store_keeps_existing_store_validation(tmp_path: Path) -> None:
    database = _database(tmp_path)
    store = PersistentStore(database, session_id="thread-a", actor="alice", today="2026-12-21")

    refused = store.issue_refund("QB-1004", "H-301", "damaged")
    assert refused["ok"] is False
    assert database.list_refunds() == []

    bad_ticket = store.create_ticket("x" * 201, "other", "normal")
    assert bad_ticket["ok"] is False
    assert database.list_tickets() == []


def test_persistent_store_masks_ticket_personal_data(tmp_path: Path) -> None:
    database = _database(tmp_path)
    store = PersistentStore(database, session_id="thread-a", actor="alice", today="2026-12-21")

    result = store.create_ticket("Call 0300-1234567", "other", "normal")

    assert result["ok"] is True
    assert database.list_tickets()[0]["summary"] == "Call [PHONE]"