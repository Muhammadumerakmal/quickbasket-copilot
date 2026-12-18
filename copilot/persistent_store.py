"""Store variant backed by the SQLite repository for the web application."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from copilot.database import Database
from copilot.store import Store


def _now() -> str:
    """Return an ISO UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PersistentStore(Store):
    """Keep Store business rules while persisting tickets and refunds."""

    def __init__(
        self,
        database: Database,
        session_id: str,
        actor: str = "staff",
        data_dir: str = "data",
        today: str | None = None,
    ) -> None:
        """Load existing business records and bind this store to a session."""
        super().__init__(data_dir=data_dir, today=today)
        self.database = database
        self.session_id = session_id
        self.actor = actor
        self._tickets = database.list_tickets()
        self._refunds = database.list_refunds()

    def check_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        """Refresh persisted refunds before applying the Store rules."""
        self._refunds = self.database.list_refunds()
        return super().check_refund(order_id, sku, reason)

    def issue_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        """Issue a validated refund and persist the transaction atomically."""
        result = super().issue_refund(order_id, sku, reason)
        if not result.get("ok"):
            return result

        record = self._refunds.pop()
        record.update(
            {
                "refund_id": self.database.next_id("RF"),
                "session_id": self.session_id,
                "decision": "approve",
                "actor": self.actor,
                "created_at": _now(),
            }
        )
        try:
            self.database.insert_refund(record)
        except sqlite3.IntegrityError:
            self._refunds = self.database.list_refunds()
            return {"ok": False, "error": "This item line has already been refunded."}
        except Exception:
            self._refunds = self.database.list_refunds()
            return {"ok": False, "error": "Refund storage failed safely."}

        self._refunds.append(record)
        result["refund_id"] = record["refund_id"]
        return result

    def create_ticket(
        self,
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a validated ticket and persist it with a global ID."""
        result = super().create_ticket(summary, category, priority, order_id)
        if not result.get("ok"):
            return result

        record = self._tickets.pop()
        record.update(
            {
                "ticket_id": self.database.next_id("T"),
                "session_id": self.session_id,
                "status": "open",
                "created_at": _now(),
            }
        )
        try:
            self.database.insert_ticket(record)
        except Exception:
            self._tickets = self.database.list_tickets()
            return {"ok": False, "error": "Ticket storage failed safely."}

        self._tickets.append(record)
        result["ticket_id"] = record["ticket_id"]
        return result

    def list_tickets(self) -> list[dict[str, Any]]:
        """Return the real persisted ticket records."""
        return self.database.list_tickets()

    def list_refunds(self) -> list[dict[str, Any]]:
        """Return the real persisted refund records."""
        return self.database.list_refunds()