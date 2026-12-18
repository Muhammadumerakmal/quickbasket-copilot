"""Server-side staff action and dashboard tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copilot.database import Database
from copilot.staff_service import (
    ActionError,
    dashboard_snapshot,
    record_refund_decision,
    record_staff_event,
    update_ticket_status,
    validate_refund_decision,
)


REQUESTS = [
    {
        "name": "issue_refund",
        "args": {"order_id": "QB-1001", "sku": "F-102", "reason": "damaged"},
    }
]


def _database(tmp_path: Path) -> Database:
    database = Database(tmp_path / "app.sqlite")
    database.initialize()
    return database


def _events(path: Path, event: str) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and json.loads(line).get("event") == event
    ]


def test_staff_service_rejects_unauthenticated_or_invalid_approval() -> None:
    with pytest.raises(ActionError):
        validate_refund_decision(actor="", decision="approve", reason="ok", requests=REQUESTS)
    with pytest.raises(ActionError):
        validate_refund_decision(actor="alice", decision="maybe", reason="ok", requests=REQUESTS)
    with pytest.raises(ActionError):
        validate_refund_decision(actor="alice", decision="approve", reason="  ", requests=REQUESTS)
    with pytest.raises(ActionError):
        validate_refund_decision(actor="alice", decision="approve", reason="ok", requests=[])
    with pytest.raises(ActionError):
        validate_refund_decision(session_owner="bob", actor="alice", decision="approve", reason="ok", requests=REQUESTS)


def test_staff_service_records_refund_decisions_and_audit(tmp_path: Path) -> None:
    database = _database(tmp_path)
    log_path = tmp_path / "audit.jsonl"

    count = record_refund_decision(
        database=database,
        actor="alice",
        session_id="thread-1",
        requests=REQUESTS,
        decision="reject",
        reason="Outside policy",
        log_path=log_path,
    )

    assert count == 1
    approvals = _events(log_path, "approval")
    assert len(approvals) == 1
    assert approvals[0]["actor"] == "alice"
    assert approvals[0]["decision"] == "reject"
    assert approvals[0]["reason"] == "Outside policy"

    audit = database.list_audit()
    assert len(audit) == 1
    assert audit[0]["action"] == "refund_reject"
    assert audit[0]["actor"] == "alice"
    assert database.stats()["rejected_refunds"] == 1
    assert database.stats()["approved_refunds"] == 0


def test_staff_service_ticket_status_validation_and_audit(tmp_path: Path) -> None:
    database = _database(tmp_path)
    log_path = tmp_path / "audit.jsonl"
    ticket = database.next_id("T")
    database.insert_ticket(
        {
            "ticket_id": ticket,
            "session_id": "thread-1",
            "summary": "Help",
            "category": "other",
            "priority": "normal",
            "order_id": None,
            "status": "open",
            "created_at": "2026-12-18T10:00:00+00:00",
        }
    )

    assert update_ticket_status(
        database=database,
        actor="alice",
        ticket_id=ticket,
        status="resolved",
        log_path=log_path,
    ) is True
    assert database.get_ticket(ticket)["status"] == "resolved"
    assert database.list_audit()[0]["action"] == "ticket_status"
    assert len(_events(log_path, "staff_action")) == 1

    with pytest.raises(ActionError):
        update_ticket_status(
            database=database,
            actor="alice",
            ticket_id=ticket,
            status="lost",
            log_path=log_path,
        )
    with pytest.raises(ActionError):
        update_ticket_status(
            database=database,
            actor="",
            ticket_id=ticket,
            status="closed",
            log_path=log_path,
        )
    with pytest.raises(ActionError):
        update_ticket_status(
            database=database,
            actor="alice",
            ticket_id="T-9999",
            status="closed",
            log_path=log_path,
        )


def test_staff_service_audit_masks_personal_data(tmp_path: Path) -> None:
    database = _database(tmp_path)
    log_path = tmp_path / "audit.jsonl"

    record_refund_decision(
        database=database,
        actor="alice",
        session_id="thread-1",
        requests=REQUESTS,
        decision="reject",
        reason="Call 0300-1234567 before rejecting",
        log_path=log_path,
    )

    details = database.list_audit()[0]["details"]
    assert details["reason"] == "Call [PHONE] before rejecting"
    serialized = log_path.read_text(encoding="utf-8")
    assert "0300-1234567" not in serialized


def test_staff_service_dashboard_snapshot_matches_database(tmp_path: Path) -> None:
    database = _database(tmp_path)
    log_path = tmp_path / "audit.jsonl"
    database.insert_message("thread-1", "user", "Hello")
    database.record_audit("alice", "login", "session", {})
    record_staff_event(
        database=database,
        actor="alice",
        action="logout",
        target="session",
        log_path=log_path,
    )

    snapshot = dashboard_snapshot(database, log_path)

    assert snapshot["chat_messages"] == 1
    assert snapshot["audit_events"] == 2
    assert snapshot["total_tickets"] == 0
    assert snapshot["total_refunds"] == 0
    assert snapshot["logs"]["messages_in"] == 0
    assert _events(log_path, "staff_action")[0]["action"] == "logout"