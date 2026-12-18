"""Server-side staff authorization, audit, and dashboard services."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from copilot.database import TICKET_STATUSES, Database
from copilot.logs import log_event, summarize_logs


class ActionError(ValueError):
    """Raised when a staff action fails authorization or validation."""


def _require_actor(actor: str) -> str:
    """Return a normalized actor or refuse the action."""
    normalized = actor.strip()
    if not normalized:
        raise ActionError("Authenticated staff are required for this action.")
    return normalized


def validate_refund_decision(
    *,
    actor: str,
    decision: str,
    reason: str,
    requests: list[dict[str, Any]],
    session_owner: str | None = None,
) -> str:
    """Validate an approval/rejection before the agent is resumed."""
    normalized_actor = _require_actor(actor)
    if session_owner is not None and session_owner != normalized_actor:
        raise ActionError("This refund belongs to another staff session.")
    if decision not in {"approve", "reject"}:
        raise ActionError("Decision must be approve or reject.")
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ActionError("A reason is required for the refund decision.")
    if not requests or not isinstance(requests, list):
        raise ActionError("No pending refund request to decide.")
    for request in requests:
        if not isinstance(request, dict):
            raise ActionError("Malformed refund request.")
        if request.get("name") != "issue_refund":
            raise ActionError("Malformed refund request.")
        if not isinstance(request.get("args"), dict):
            raise ActionError("Malformed refund request.")
    return normalized_reason


def record_refund_decision(
    *,
    database: Database,
    actor: str,
    session_id: str,
    requests: list[dict[str, Any]],
    decision: str,
    reason: str,
    log_path: str | Path,
    session_owner: str | None = None,
) -> int:
    """Validate, log, and audit a refund decision."""
    normalized_actor = _require_actor(actor)
    normalized_reason = validate_refund_decision(
        actor=normalized_actor,
        decision=decision,
        reason=reason,
        requests=requests,
        session_owner=session_owner,
    )
    for _ in requests:
        log_event(
            log_path,
            "approval",
            thread_id=session_id,
            tool="issue_refund",
            decision=decision,
            reason=normalized_reason,
            actor=normalized_actor,
        )
    database.record_audit(
        normalized_actor,
        f"refund_{decision}",
        session_id,
        {"reason": normalized_reason, "requests": requests},
    )
    return len(requests)


def record_staff_event(
    *,
    database: Database,
    actor: str,
    action: str,
    target: str = "session",
    log_path: str | Path,
    details: dict[str, Any] | None = None,
) -> None:
    """Record a sensitive staff action in the audit trail and JSONL log."""
    normalized_actor = _require_actor(actor)
    database.record_audit(normalized_actor, action, target, details)
    log_event(
        log_path,
        "staff_action",
        thread_id=target,
        actor=normalized_actor,
        action=action,
        target=target,
    )


def update_ticket_status(
    *,
    database: Database,
    actor: str,
    ticket_id: str,
    status: str,
    log_path: str | Path,
) -> bool:
    """Validate and persist a ticket status change with an audit trail."""
    normalized_actor = _require_actor(actor)
    if status not in TICKET_STATUSES:
        raise ActionError("Ticket status is not supported.")
    if not database.update_ticket_status(ticket_id, status):
        raise ActionError("Ticket not found.")
    database.record_audit(
        normalized_actor,
        "ticket_status",
        ticket_id,
        {"status": status},
    )
    log_event(
        log_path,
        "staff_action",
        thread_id=ticket_id,
        actor=normalized_actor,
        action="ticket_status",
        target=ticket_id,
        status=status,
    )
    return True


def dashboard_snapshot(database: Database, log_path: str | Path) -> dict[str, Any]:
    """Return database statistics combined with real log counters."""
    snapshot: dict[str, Any] = dict(database.stats())
    snapshot["logs"] = summarize_logs(log_path)
    return snapshot