"""SQLite repository for persistent QuickBasket support records."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from copilot.logs import mask_data


OPEN_TICKET_STATUSES = ("open", "in_progress")
TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")


def _now() -> str:
    """Return an ISO UTC timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _like(value: str) -> str:
    """Escape a user search value for a SQL LIKE expression."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    return f"%{escaped}%"


class Database:
    """Thread-safe SQLite repository for staff, support, and audit data."""

    def __init__(self, path: str | Path) -> None:
        """Open the database and configure the connection."""
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(self.path), check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA busy_timeout = 5000")

    def initialize(self) -> None:
        """Create every table and counter if they are absent."""
        with self._lock, self._connection:
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    current_thread TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS thread_owners (
                    thread_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS thread_clients (
                    thread_id TEXT PRIMARY KEY,
                    client_key TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tickets (
                    ticket_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    order_id TEXT,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS refunds (
                    refund_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    amount INTEGER NOT NULL,
                    decision TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(order_id, sku)
                );

                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_approvals (
                    session_id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL,
                    requests TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    details TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rate_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bucket TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_rate_events_bucket
                    ON rate_events(bucket, created_at);

                CREATE TABLE IF NOT EXISTS counters (
                    name TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                );

                INSERT OR IGNORE INTO counters(name, value) VALUES ('T', 0);
                INSERT OR IGNORE INTO counters(name, value) VALUES ('RF', 0);
                """
            )

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._connection.close()

    def next_id(self, prefix: str) -> str:
        """Atomically allocate a `T-####` or `RF-####` identifier."""
        name = prefix.strip().upper()
        if name not in {"T", "RF"}:
            raise ValueError("Unknown identifier prefix.")
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT value FROM counters WHERE name = ?", (name,)
            ).fetchone()
            value = int(row["value"]) + 1 if row is not None else 1
            self._connection.execute(
                "INSERT INTO counters(name, value) VALUES (?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                (name, value),
            )
        return f"{name}-{value:04d}"

    def bind_session(self, token: str, username: str) -> dict[str, Any]:
        """Bind an opaque token to a user and return its session record."""
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT token, username, current_thread, created_at "
                "FROM sessions WHERE token = ?",
                (token,),
            ).fetchone()
            if row is not None:
                if row["username"] != username:
                    raise ValueError("Session token belongs to another user.")
                return self._session_dict(row)

            thread_id = str(uuid4())
            created_at = _now()
            self._connection.execute(
                "INSERT INTO sessions(token, username, current_thread, created_at) "
                "VALUES (?, ?, ?, ?)",
                (token, username, thread_id, created_at),
            )
            return {
                "token": token,
                "username": username,
                "thread_id": thread_id,
                "created_at": created_at,
            }

    @staticmethod
    def _session_dict(row: sqlite3.Row) -> dict[str, Any]:
        """Convert a session row to the public shape."""
        return {
            "token": row["token"],
            "username": row["username"],
            "thread_id": row["current_thread"],
            "created_at": row["created_at"],
        }

    def get_session(self, token: str) -> dict[str, Any] | None:
        """Return a session record for a token, if present."""
        with self._lock:
            row = self._connection.execute(
                "SELECT token, username, current_thread, created_at "
                "FROM sessions WHERE token = ?",
                (token,),
            ).fetchone()
        return self._session_dict(row) if row is not None else None

    def session_owner(self, token: str) -> str | None:
        """Return the username bound to a session token."""
        session = self.get_session(token)
        return str(session["username"]) if session is not None else None

    def current_thread(self, token: str) -> str | None:
        """Return the active thread for a session token."""
        session = self.get_session(token)
        return str(session["thread_id"]) if session is not None else None

    def set_current_thread(self, token: str, thread_id: str) -> bool:
        """Change the active thread for a session."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE sessions SET current_thread = ? WHERE token = ?",
                (thread_id, token),
            )
        return cursor.rowcount > 0

    def delete_session(self, token: str) -> None:
        """Remove a session token."""
        with self._lock, self._connection:
            self._connection.execute("DELETE FROM sessions WHERE token = ?", (token,))

    def bind_thread_owner(self, thread_id: str, username: str) -> None:
        """Bind a chat thread to one authenticated user, refusing takeover."""
        normalized = username.strip()
        if not normalized:
            raise ValueError("An authenticated owner is required.")
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT username FROM thread_owners WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is not None:
                if row["username"] != normalized:
                    raise ValueError("This thread belongs to another staff session.")
                return
            self._connection.execute(
                "INSERT INTO thread_owners(thread_id, username, created_at) VALUES (?, ?, ?)",
                (thread_id, normalized, _now()),
            )

    def thread_owner(self, thread_id: str) -> str | None:
        """Return the staff owner of a chat thread, if one is bound."""
        with self._lock:
            row = self._connection.execute(
                "SELECT username FROM thread_owners WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        return str(row["username"]) if row is not None else None

    def bind_thread_client(self, thread_id: str, client_key: str) -> None:
        """Bind a public chat thread to one anonymous client fingerprint."""
        normalized = client_key.strip()
        if not normalized:
            raise ValueError("A client fingerprint is required.")
        with self._lock, self._connection:
            row = self._connection.execute(
                "SELECT client_key FROM thread_clients WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is not None:
                if row["client_key"] != normalized:
                    raise ValueError("This thread belongs to another chat session.")
                return
            self._connection.execute(
                "INSERT INTO thread_clients(thread_id, client_key, created_at) "
                "VALUES (?, ?, ?)",
                (thread_id, normalized, _now()),
            )

    def insert_ticket(self, record: dict[str, Any]) -> None:
        """Persist one ticket record."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO tickets("
                "ticket_id, session_id, summary, category, priority, order_id, status, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record["ticket_id"],
                    record["session_id"],
                    mask_data(record["summary"]),
                    record["category"],
                    record["priority"],
                    record.get("order_id"),
                    record.get("status", "open"),
                    record.get("created_at", _now()),
                ),
            )

    def update_ticket_status(self, ticket_id: str, status: str) -> bool:
        """Update a ticket's status and report whether it existed."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "UPDATE tickets SET status = ? WHERE ticket_id = ?",
                (status, ticket_id),
            )
        return cursor.rowcount > 0

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        """Return one persisted ticket."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def list_tickets(
        self,
        *,
        session_id: str | None = None,
        search: str = "",
        category: str | None = None,
        priority: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List tickets with optional session, text, and field filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if search.strip():
            clauses.append("(summary LIKE ? ESCAPE '\\' OR COALESCE(order_id, '') LIKE ? ESCAPE '\\')")
            params.extend([_like(search.strip()), _like(search.strip())])
        if category:
            clauses.append("category = ?")
            params.append(category)
        if priority:
            clauses.append("priority = ?")
            params.append(priority)
        if status:
            clauses.append("status = ?")
            params.append(status)

        query = "SELECT * FROM tickets"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, ticket_id DESC"
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def insert_refund(self, record: dict[str, Any]) -> None:
        """Persist one refund record; duplicate item lines raise IntegrityError."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO refunds("
                "refund_id, session_id, order_id, sku, reason, amount, decision, actor, created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record["refund_id"],
                    record["session_id"],
                    record["order_id"],
                    record["sku"],
                    mask_data(record["reason"]),
                    record["amount"],
                    record["decision"],
                    record["actor"],
                    record.get("created_at", _now()),
                ),
            )

    def list_refunds(
        self,
        *,
        session_id: str | None = None,
        search: str = "",
        decision: str | None = None,
    ) -> list[dict[str, Any]]:
        """List refund records with optional filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        if search.strip():
            clauses.append(
                "(order_id LIKE ? ESCAPE '\\' OR sku LIKE ? ESCAPE '\\' "
                "OR reason LIKE ? ESCAPE '\\')"
            )
            params.extend(
                [_like(search.strip()), _like(search.strip()), _like(search.strip())]
            )
        if decision:
            clauses.append("decision = ?")
            params.append(decision)

        query = "SELECT * FROM refunds"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at DESC, refund_id DESC"
        with self._lock:
            rows = self._connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def get_refund(self, refund_id: str) -> dict[str, Any] | None:
        """Return one persisted refund record."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM refunds WHERE refund_id = ?", (refund_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def insert_message(self, session_id: str, role: str, content: str) -> None:
        """Persist one chat message."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO chat_messages(session_id, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, role, mask_data(content), _now()),
            )

    def list_messages(self, session_id: str) -> list[dict[str, Any]]:
        """Return a session's messages in chronological order."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_pending(
        self,
        session_id: str,
        thread_id: str,
        requests: list[dict[str, Any]],
    ) -> None:
        """Persist a pending refund approval for a session."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO pending_approvals(session_id, thread_id, requests, created_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET "
                "thread_id = excluded.thread_id, requests = excluded.requests, "
                "created_at = excluded.created_at",
                (
                    session_id,
                    thread_id,
                    json.dumps(mask_data(requests), ensure_ascii=False),
                    _now(),
                ),
            )

    def get_pending(self, session_id: str) -> dict[str, Any] | None:
        """Return a session's pending approval, if any."""
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM pending_approvals WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        record = dict(row)
        try:
            record["requests"] = json.loads(record["requests"])
        except (json.JSONDecodeError, TypeError):
            record["requests"] = []
        return record

    def clear_pending(self, session_id: str) -> None:
        """Remove a session's pending approval."""
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM pending_approvals WHERE session_id = ?", (session_id,)
            )

    def record_audit(
        self,
        actor: str,
        action: str,
        target: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Persist one staff audit record."""
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO audit(created_at, actor, action, target, details) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    _now(),
                    actor,
                    action,
                    target,
                    json.dumps(mask_data(details or {}), ensure_ascii=False),
                ),
            )

    def list_audit(self, limit: int = 200) -> list[dict[str, Any]]:
        """Return the newest audit records."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        records: list[dict[str, Any]] = []
        for row in rows:
            record = dict(row)
            try:
                record["details"] = json.loads(record["details"])
            except (json.JSONDecodeError, TypeError):
                record["details"] = {}
            records.append(record)
        return records

    def allow_rate(
        self,
        bucket: str,
        limit: int,
        window_seconds: float,
        now: float | None = None,
    ) -> bool:
        """Apply a rolling-window rate limit and fail closed on bad input."""
        if limit <= 0 or window_seconds <= 0:
            return False
        current = time.time() if now is None else float(now)
        cutoff = current - window_seconds
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM rate_events WHERE bucket = ? AND created_at < ?",
                (bucket, cutoff),
            )
            row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM rate_events WHERE bucket = ?",
                (bucket,),
            ).fetchone()
            if int(row["count"]) >= limit:
                return False
            self._connection.execute(
                "INSERT INTO rate_events(bucket, created_at) VALUES (?, ?)",
                (bucket, current),
            )
        return True

    def stats(self) -> dict[str, int]:
        """Return real support statistics from persisted records."""
        with self._lock:
            def scalar(query: str, params: tuple[Any, ...] = ()) -> int:
                row = self._connection.execute(query, params).fetchone()
                return int(row[0] or 0)

            status_placeholders = ",".join("?" for _ in OPEN_TICKET_STATUSES)
            return {
                "total_tickets": scalar("SELECT COUNT(*) FROM tickets"),
                "open_tickets": scalar(
                    f"SELECT COUNT(*) FROM tickets WHERE status IN ({status_placeholders})",
                    OPEN_TICKET_STATUSES,
                ),
                "urgent_tickets": scalar(
                    f"SELECT COUNT(*) FROM tickets "
                    f"WHERE priority = 'urgent' AND status IN ({status_placeholders})",
                    OPEN_TICKET_STATUSES,
                ),
                "total_refunds": scalar("SELECT COUNT(*) FROM refunds"),
                "approved_refunds": scalar(
                    "SELECT COUNT(*) FROM refunds WHERE decision = 'approve'"
                ),
                "rejected_refunds": scalar(
                    "SELECT COUNT(*) FROM audit WHERE action = 'refund_reject'"
                ),
                "refund_amount": scalar(
                    "SELECT COALESCE(SUM(amount), 0) FROM refunds WHERE decision = 'approve'"
                ),
                "chat_messages": scalar("SELECT COUNT(*) FROM chat_messages"),
                "audit_events": scalar("SELECT COUNT(*) FROM audit"),
                "pending_approvals": scalar("SELECT COUNT(*) FROM pending_approvals"),
            }