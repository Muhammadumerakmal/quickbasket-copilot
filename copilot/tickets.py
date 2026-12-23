"""Persistent tickets, handover detection, and refund-review approval (T1-T13).

Tickets live in a SQLite database file named in the settings (`db/quickbasket.db`
by default, `:memory:` for tests). One `tickets` table holds every T2 field and
sequential `T-%04d` numbers from a counter row, so `:memory:` and file DBs both
count correctly after reloads (X3).

Handover detection uses whole-word, whitespace-tolerant phrase matching for the
T5 person phrases plus R21 safety / R22 legal word lists, checked safety → legal →
asked_for_human.

Approval and rejection live only in module functions taking `(desk, store, ...)`,
so customers have no path to them (T13).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii
from copilot.triage import TicketTriage, triage_message

REASONS: dict[str, str] = {
    "not_found": "normal",
    "asked_for_human": "normal",
    "refund_review": "high",
    "safety": "urgent",
    "legal": "high",
    "chat_flagged": "high",
    "tool_error": "normal",
}

STATUSES: tuple[str, ...] = (
    "open",
    "in_progress",
    "waiting_on_customer",
    "resolved",
    "closed",
)

CATEGORIES: frozenset[str] = frozenset(
    {
        "order_status",
        "refund",
        "delivery_problem",
        "product_question",
        "complaint",
        "other",
    }
)

PRIORITIES: tuple[str, ...] = ("low", "normal", "high", "urgent")

MOVES: dict[str, frozenset[str]] = {
    "open": {"in_progress", "waiting_on_customer", "resolved"},
    "in_progress": {"waiting_on_customer", "resolved"},
    "waiting_on_customer": {"in_progress", "resolved"},
    "resolved": {"closed", "in_progress"},
    "closed": frozenset(),
}

_PERSON_PHRASES = (
    "human",
    "real person",
    "talk to someone",
    "talk to a person",
    "customer care",
    "manager",
    "agent se baat",
    "insaan se baat",
    "kisi se baat",
    "banday se baat",
)


def _word_pattern(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in phrase.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


_PERSON_PATTERNS = tuple(_word_pattern(p) for p in _PERSON_PHRASES)


def detect_handover(text: str) -> str | None:
    """Return "safety", "legal", "asked_for_human", or None (T4, T5, R21, R22)."""
    from copilot.triage import _SAFETY_PATTERNS, _LEGAL_PATTERNS

    if _contains_any(text, _SAFETY_PATTERNS):
        return "safety"
    if _contains_any(text, _LEGAL_PATTERNS):
        return "legal"
    if _contains_any(text, _PERSON_PATTERNS):
        return "asked_for_human"
    return None


def _contains_any(text: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    return any(pattern.search(text) is not None for pattern in patterns)


def _priority_order(priority: str) -> int:
    return {"low": 0, "normal": 1, "high": 2, "urgent": 3}[priority]


def _higher_priority(a: str, b: str) -> str:
    return a if _priority_order(a) >= _priority_order(b) else b


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


_T2_FIELDS = (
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
)


class TicketDesk:
    """Persistent ticket desk saved in SQLite (T1)."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        if db_path != ":memory:" and not str(db_path).startswith("file:"):
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS counters (
                    name TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    customer_id TEXT NOT NULL,
                    order_id TEXT,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    chat_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    staff_reply TEXT NOT NULL DEFAULT '',
                    internal_note TEXT NOT NULL DEFAULT '',
                    refund_sku TEXT,
                    refund_amount INTEGER,
                    refund_reason TEXT
                );
                """
            )
            columns = {
                row["name"]
                for row in self._conn.execute("PRAGMA table_info(tickets)").fetchall()
            }
            if "refund_reason" not in columns:
                self._conn.execute("ALTER TABLE tickets ADD COLUMN refund_reason TEXT")
            row = self._conn.execute(
                "SELECT value FROM counters WHERE name = 'ticket_seq'"
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO counters (name, value) VALUES ('ticket_seq', 0)"
                )

    def _next_ticket_id(self) -> str:
        with self._conn:
            self._conn.execute(
                "UPDATE counters SET value = value + 1 WHERE name = 'ticket_seq'"
            )
            row = self._conn.execute(
                "SELECT value FROM counters WHERE name = 'ticket_seq'"
            ).fetchone()
            return f"T-{int(row['value']):04d}"

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {field: row[field] for field in _T2_FIELDS}

    def create(
        self,
        customer_id: str,
        reason: str,
        summary: str,
        category: str = "other",
        priority: str | None = None,
        order_id: str | None = None,
        chat_summary: str = "",
        refund: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create or dedupe a ticket (T6, T7).

        Priority is the higher of REASONS[reason] and the one given. T7 dedupes
        open tickets for the same customer+order (or same reason without an
        order): a repeat handover adds a note and returns the same number with
        `existing: True`.
        """
        if reason not in REASONS:
            return {"ok": False, "error": "Ticket reason is not supported."}

        if not isinstance(summary, str) or not 1 <= len(summary) <= 200:
            return {"ok": False, "error": "Ticket summary must contain 1 to 200 characters."}

        if category not in CATEGORIES:
            return {"ok": False, "error": "Ticket category is not supported."}

        if priority is not None and priority not in PRIORITIES:
            return {"ok": False, "error": "Ticket priority is not supported."}

        reason_priority = REASONS[reason]
        final_priority = (
            _higher_priority(reason_priority, priority)
            if priority is not None
            else reason_priority
        )
        safe_chat_summary = mask_pii(chat_summary)[:500]

        existing = self._find_open_ticket(customer_id, reason, order_id)
        if existing is not None:
            now = _now()
            note_text = mask_pii(summary)
            priority_after = _higher_priority(existing["priority"], final_priority)
            self._conn.execute(
                "UPDATE tickets SET internal_note = internal_note || ? || ?, "
                "priority = ?, updated_at = ? WHERE ticket_id = ?",
                (
                    "\n",
                    f"[{now}] {note_text}",
                    priority_after,
                    now,
                    existing["ticket_id"],
                ),
            )
            self._conn.commit()
            return {
                "ok": True,
                "ticket_id": existing["ticket_id"],
                "status": existing["status"],
                "existing": True,
            }

        ticket_id = self._next_ticket_id()
        now = _now()
        refund_sku = refund.get("sku") if refund else None
        refund_amount = refund.get("amount") if refund else None
        refund_reason = refund.get("refund_reason") if refund else None
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO tickets
                (ticket_id, customer_id, order_id, category, priority, status,
                 reason, summary, chat_summary, created_at, updated_at,
                 staff_reply, internal_note, refund_sku, refund_amount, refund_reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket_id,
                    customer_id,
                    order_id,
                    category,
                    final_priority,
                    "open",
                    reason,
                    summary,
                    safe_chat_summary,
                    now,
                    now,
                    "",
                    "",
                    refund_sku,
                    refund_amount,
                    refund_reason,
                ),
            )
        return {"ok": True, "ticket_id": ticket_id, "status": "open", "existing": False}

    def _find_open_ticket(
        self, customer_id: str, reason: str, order_id: str | None
    ) -> dict[str, Any] | None:
        if order_id is not None:
            row = self._conn.execute(
                """
                SELECT * FROM tickets
                WHERE customer_id = ? AND order_id = ? AND status NOT IN ('resolved', 'closed')
                ORDER BY created_at ASC LIMIT 1
                """,
                (customer_id, order_id),
            ).fetchone()
        else:
            row = self._conn.execute(
                """
                SELECT * FROM tickets
                WHERE customer_id = ? AND order_id IS NULL AND reason = ?
                AND status NOT IN ('resolved', 'closed')
                ORDER BY created_at ASC LIMIT 1
                """,
                (customer_id, reason),
            ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def get(self, ticket_id: str) -> dict[str, Any] | None:
        """Return every T2 field as a dict, or None."""
        row = self._conn.execute(
            "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        return self._row_to_dict(row) if row is not None else None

    def for_customer(self, customer_id: str) -> list[dict[str, Any]]:
        """List the customer's own tickets with the T10 field whitelist."""
        rows = self._conn.execute(
            """
            SELECT ticket_id, status, summary, order_id, staff_reply
            FROM tickets WHERE customer_id = ?
            ORDER BY created_at DESC
            """,
            (customer_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def open_tickets(self) -> list[dict[str, Any]]:
        """Tickets not resolved or closed, urgent first, then oldest first (T11)."""
        rows = self._conn.execute(
            """
            SELECT * FROM tickets
            WHERE status NOT IN ('resolved', 'closed')
            ORDER BY
                CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1
                              WHEN 'normal' THEN 2 WHEN 'low' THEN 3 END,
                created_at ASC,
                ticket_id ASC
            """
        ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def set_status(self, ticket_id: str, status: str) -> dict[str, Any]:
        """Change a ticket's status when T3 allows it."""
        ticket = self.get(ticket_id)
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if status not in STATUSES:
            return {"ok": False, "error": "Status is not supported."}
        if status == ticket["status"]:
            return {"ok": False, "error": "Ticket already has that status."}
        if status not in MOVES[ticket["status"]]:
            return {"ok": False, "error": "Status change is not allowed."}
        now = _now()
        with self._conn:
            self._conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE ticket_id = ?",
                (status, now, ticket_id),
            )
        return {"ok": True}

    def reply(self, ticket_id: str, text: str) -> dict[str, Any]:
        """Save the staff reply; status becomes waiting_on_customer (T3, T11)."""
        ticket = self.get(ticket_id)
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        if ticket["status"] in {"resolved", "closed"}:
            return {
                "ok": False,
                "error": "Resolved or closed tickets cannot receive a staff reply.",
            }
        now = _now()
        with self._conn:
            self._conn.execute(
                "UPDATE tickets SET staff_reply = ?, status = 'waiting_on_customer', "
                "updated_at = ? WHERE ticket_id = ?",
                (text, now, ticket_id),
            )
        return {"ok": True}

    def add_note(self, ticket_id: str, text: str) -> dict[str, Any]:
        """Append to the internal note."""
        ticket = self.get(ticket_id)
        if ticket is None:
            return {"ok": False, "error": "Ticket not found."}
        now = _now()
        note = (
            f"[{now}] {text}"
            if not ticket["internal_note"]
            else f"{ticket['internal_note']}\n[{now}] {text}"
        )
        with self._conn:
            self._conn.execute(
                "UPDATE tickets SET internal_note = ?, updated_at = ? WHERE ticket_id = ?",
                (note, now, ticket_id),
            )
        return {"ok": True}

    def close(self) -> None:
        self._conn.close()


def _triage_or_default(text: str, model: Any, reason: str) -> TicketTriage:
    """Triaging that never loses a ticket: triage failure keeps reason defaults."""
    try:
        return triage_message(text, model)
    except Exception:
        priority = REASONS[reason]
        return TicketTriage(
            category="other",
            priority=priority,
            language="mixed",
            order_id=None,
            summary=" ".join(text.split())[:120],
            needs_human=True,
        )


def approve_refund_ticket(
    desk: TicketDesk,
    store: Any,
    ticket_id: str,
    model: Any | None = None,
) -> dict[str, Any]:
    """Re-run store.issue_refund (all rules again, R14) and resolve the ticket."""
    del model
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "Ticket not found."}
    if ticket["reason"] != "refund_review":
        return {"ok": False, "error": "This ticket is not a refund review."}
    if ticket["status"] in {"resolved", "closed"}:
        return {"ok": False, "error": "This refund ticket has already been decided."}

    order_id = ticket.get("order_id")
    sku = ticket.get("refund_sku")
    reason = ticket.get("refund_reason") or "damaged"
    if not order_id or not sku:
        return {"ok": False, "error": "Refund ticket is missing order or item."}

    result = store.issue_refund(order_id, sku, reason)
    if result.get("ok"):
        desk.set_status(ticket_id, "resolved")
        return {
            "ok": True,
            "refund_id": result["refund_id"],
            "amount": result["amount"],
        }
    desk.add_note(ticket_id, f"Refund approval failed: {result.get('error', 'Refund refused.')}")
    return {"ok": False, "error": result.get("error", "Refund refused.")}


def reject_refund_ticket(
    desk: TicketDesk,
    ticket_id: str,
    reason: str,
) -> dict[str, Any]:
    """Save the staff reply with the reason and resolve the ticket."""
    ticket = desk.get(ticket_id)
    if ticket is None:
        return {"ok": False, "error": "Ticket not found."}
    if ticket["reason"] != "refund_review":
        return {"ok": False, "error": "This ticket is not a refund review."}
    if ticket["status"] in {"resolved", "closed"}:
        return {"ok": False, "error": "This ticket has already been decided."}
    clean_reason = " ".join(reason.split())
    if not clean_reason:
        return {"ok": False, "error": "A rejection reason is required."}
    desk.reply(ticket_id, f"Rejected: {clean_reason}")
    desk.set_status(ticket_id, "resolved")
    return {"ok": True}
