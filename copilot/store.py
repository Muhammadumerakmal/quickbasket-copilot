"""Plain-Python order and product access for QuickBasket."""

import json
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from copilot.config import store_today
from copilot.safety import mask_pii


_PHONE_CANDIDATE_PATTERN = re.compile(
    r"(?<!\d)(?:"
    r"\+?92[\s-]?3\d{2}[\s-]?\d{3}[\s-]?\d{4}|"
    r"0?3\d{2}[\s-]?\d{3}[\s-]?\d{4}"
    r")(?!\d)"
)


def normalize_order_id(text: str) -> str | None:
    """Normalize a supported order ID to `QB-####`, or return `None`."""
    match = re.fullmatch(
        r"\s*#?\s*QB(?:\s*-\s*|\s+)?(\d{4})\s*",
        text,
        flags=re.IGNORECASE,
    )
    if match is None:
        return None
    return f"QB-{match.group(1)}"


class Store:
    """Read provided store data and expose order/product lookups."""

    def __init__(
        self,
        data_dir: str | Path = "data",
        today: str | None = None,
        db_path: str | None = None,
    ) -> None:
        """Load the order and product records from `data_dir` for this instance.

        When `db_path` is given, refunds and tickets are mirrored in that
        SQLite file and reloaded by a new `Store` with the same file (X3, R13).
        """
        data_path = Path(data_dir)
        with (data_path / "orders.json").open(encoding="utf-8") as orders_file:
            orders: list[dict[str, Any]] = json.load(orders_file)
        with (data_path / "products.json").open(encoding="utf-8") as products_file:
            products: list[dict[str, Any]] = json.load(products_file)

        self._orders = {
            order["order_id"].casefold(): order
            for order in orders
        }
        self._products = products
        self._products_by_sku = {
            product["sku"].casefold(): product
            for product in products
        }
        self.today = today if today is not None else store_today()
        self._refunds: list[dict[str, Any]] = []
        self._tickets: list[dict[str, Any]] = []
        self.db_path: str | None = db_path
        self._conn: sqlite3.Connection | None = None
        if db_path is not None:
            self._init_db()
            self._load_persisted()

    def _init_db(self) -> None:
        """Create the refund and ticket mirror tables in the SQLite file."""
        assert self.db_path is not None
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS refunds (
                    refund_id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    amount INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS store_tickets (
                    ticket_id TEXT PRIMARY KEY,
                    summary TEXT NOT NULL,
                    category TEXT NOT NULL,
                    priority TEXT NOT NULL,
                    order_id TEXT
                );
                """
            )

    def _load_persisted(self) -> None:
        """Reload persisted refunds and tickets so rules survive restarts (X3)."""
        assert self._conn is not None
        for row in self._conn.execute(
            "SELECT refund_id, order_id, sku, reason, amount FROM refunds"
        ):
            self._refunds.append(
                {
                    "refund_id": row["refund_id"],
                    "order_id": row["order_id"],
                    "sku": row["sku"],
                    "reason": row["reason"],
                    "amount": row["amount"],
                }
            )
        for row in self._conn.execute(
            "SELECT ticket_id, summary, category, priority, order_id FROM store_tickets"
        ):
            self._tickets.append(
                {
                    "ticket_id": row["ticket_id"],
                    "summary": row["summary"],
                    "category": row["category"],
                    "priority": row["priority"],
                    "order_id": row["order_id"],
                }
            )

    def _persist_refund(self, refund: dict[str, Any]) -> None:
        if self._conn is None:
            return
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO refunds (refund_id, order_id, sku, reason, amount) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    refund["refund_id"],
                    refund["order_id"],
                    refund["sku"],
                    refund["reason"],
                    refund["amount"],
                ),
            )

    def _persist_ticket(self, ticket: dict[str, Any]) -> None:
        if self._conn is None:
            return
        with self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO store_tickets (ticket_id, summary, category, priority, order_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    ticket["ticket_id"],
                    ticket["summary"],
                    ticket["category"],
                    ticket["priority"],
                    ticket["order_id"],
                ),
            )

    def close(self) -> None:
        """Close the SQLite connection when one was opened."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @staticmethod
    def _mask_phone(phone: str) -> str:
        """Show only the first four and last two phone digits."""
        digits = re.sub(r"\D", "", phone)
        if len(digits) < 7:
            return "[PHONE]"
        return f"{digits[:4]}-*****{digits[-2:]}"

    @staticmethod
    def _normalize_phone_digits(value: str) -> str:
        """Normalize a phone value to the local `03XXXXXXXXX` digit form."""
        digits = re.sub(r"\D", "", value)
        if len(digits) == 12 and digits.startswith("92"):
            return f"0{digits[2:]}"
        if len(digits) == 10 and digits.startswith("3"):
            return f"0{digits}"
        return digits

    def order_ids_for_phone(self, text: str) -> list[str]:
        """Return order IDs whose full registered phone number appears in `text`."""
        candidates = {
            self._normalize_phone_digits(match.group())
            for match in _PHONE_CANDIDATE_PATTERN.finditer(text)
        }
        candidates.discard("")
        if not candidates:
            return []
        return [
            order["order_id"]
            for order in self._orders.values()
            if self._normalize_phone_digits(order["phone"]) in candidates
        ]

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        """Return the contract order shape, with phone and note personal data masked."""
        normalized_id = normalize_order_id(order_id)
        if normalized_id is None:
            return None

        order = self._orders.get(normalized_id.casefold())
        if order is None:
            return None

        items: list[dict[str, Any]] = []
        for order_item in order["items"]:
            product = self._products_by_sku.get(order_item["sku"].casefold())
            if product is None:
                continue
            quantity = order_item["qty"]
            price = order_item["price"]
            items.append(
                {
                    "sku": order_item["sku"],
                    "name": product["name"],
                    "category": product["category"],
                    "qty": quantity,
                    "price": price,
                    "line_total": quantity * price,
                }
            )

        return {
            "order_id": order["order_id"],
            "customer_name": order["customer_name"],
            "phone": self._mask_phone(order["phone"]),
            "area": order["area"],
            "note": mask_pii(order["note"]),
            "status": order["status"],
            "placed_on": order["placed_on"],
            "delivered_on": order["delivered_on"],
            "items": items,
            "delivery_fee": order["delivery_fee"],
            "total": order["total"],
        }

    def find_products(self, query: str) -> list[dict[str, Any]]:
        """Find up to five products by a case-insensitive name or SKU substring."""
        normalized_query = query.strip().casefold()
        if not normalized_query:
            return []

        results: list[dict[str, Any]] = []
        for product in self._products:
            if (
                normalized_query in product["name"].casefold()
                or normalized_query in product["sku"].casefold()
            ):
                results.append(
                    {
                        "sku": product["sku"],
                        "name": product["name"],
                        "category": product["category"],
                        "price": product["price"],
                        "in_stock": product["in_stock"],
                    }
                )
                if len(results) == 5:
                    break
        return results

    def check_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        """Check refund eligibility and amount for one item line."""
        normalized_id = normalize_order_id(order_id)
        order = self._orders.get(normalized_id.casefold()) if normalized_id else None
        if order is None:
            return {"eligible": False, "amount": 0, "message": "Order not found."}
        if order["status"] != "delivered":
            return {"eligible": False, "amount": 0, "message": "Order has not been delivered."}

        normalized_sku = sku.strip().casefold()
        order_item = next(
            (item for item in order["items"] if item["sku"].casefold() == normalized_sku),
            None,
        )
        if order_item is None:
            return {"eligible": False, "amount": 0, "message": "Item is not on this order."}

        product = self._products_by_sku.get(normalized_sku)
        if product is None:
            return {"eligible": False, "amount": 0, "message": "Item is not eligible for a refund."}

        normalized_reason = re.sub(r"[\s-]+", "_", reason.strip().casefold())
        compatible_reasons = {
            "fresh": {"damaged", "wrong_item", "missing", "expired"},
            "grocery": {"damaged", "wrong_item", "missing", "expired", "changed_mind"},
            "household": {"damaged", "wrong_item", "missing", "changed_mind"},
            "electronics": {"damaged", "wrong_item", "missing", "not_working"},
        }
        if normalized_reason not in {"damaged", "wrong_item", "missing", "expired", "not_working", "changed_mind"}:
            return {"eligible": False, "amount": 0, "message": "Refund reason is not supported."}
        if normalized_reason not in compatible_reasons.get(product["category"], set()):
            return {"eligible": False, "amount": 0, "message": "Reason is not eligible for this product category."}

        delivered_on = order["delivered_on"]
        if not delivered_on:
            return {"eligible": False, "amount": 0, "message": "Delivery date is unavailable."}
        age_days = (date.fromisoformat(self.today) - date.fromisoformat(delivered_on)).days
        limit_days = 1 if product["category"] == "fresh" else 7
        if age_days < 0 or age_days > limit_days:
            return {"eligible": False, "amount": 0, "message": "Refund request is outside the allowed time."}

        if any(
            refund["order_id"].casefold() == order["order_id"].casefold()
            and refund["sku"].casefold() == order_item["sku"].casefold()
            for refund in self._refunds
        ):
            return {"eligible": False, "amount": 0, "message": "This item line has already been refunded."}

        amount = order_item["qty"] * order_item["price"]
        return {"eligible": True, "amount": amount, "message": "Refund is eligible."}

    def issue_refund(self, order_id: str, sku: str, reason: str) -> dict[str, Any]:
        """Recheck refund rules and issue a sequential refund for an eligible line."""
        eligibility = self.check_refund(order_id, sku, reason)
        if not eligibility["eligible"]:
            return {"ok": False, "error": eligibility["message"]}

        normalized_id = normalize_order_id(order_id)
        assert normalized_id is not None
        order = self._orders[normalized_id.casefold()]
        order_item = next(
            item for item in order["items"] if item["sku"].casefold() == sku.strip().casefold()
        )
        refund_id = f"RF-{len(self._refunds) + 1:04d}"
        normalized_reason = re.sub(r"[\s-]+", "_", reason.strip().casefold())
        self._refunds.append(
            {
                "refund_id": refund_id,
                "order_id": order["order_id"],
                "sku": order_item["sku"],
                "reason": normalized_reason,
                "amount": eligibility["amount"],
            }
        )
        self._persist_refund(
            {
                "refund_id": refund_id,
                "order_id": order["order_id"],
                "sku": order_item["sku"],
                "reason": normalized_reason,
                "amount": eligibility["amount"],
            }
        )
        return {"ok": True, "refund_id": refund_id, "amount": eligibility["amount"]}

    def list_refunds(self) -> list[dict[str, Any]]:
        """Return this store instance's issued refunds."""
        return [refund.copy() for refund in self._refunds]

    def create_ticket(
        self,
        summary: str,
        category: str,
        priority: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a validated support ticket, optionally linked to an order."""
        if not 1 <= len(summary) <= 200:
            return {"ok": False, "error": "Ticket summary must contain 1 to 200 characters."}

        allowed_categories = {
            "order_status",
            "refund",
            "delivery_problem",
            "product_question",
            "complaint",
            "other",
        }
        if category not in allowed_categories:
            return {"ok": False, "error": "Ticket category is not supported."}

        allowed_priorities = {"low", "normal", "high", "urgent"}
        if priority not in allowed_priorities:
            return {"ok": False, "error": "Ticket priority is not supported."}

        normalized_order_id: str | None = None
        if order_id is not None:
            normalized_order_id = normalize_order_id(order_id)
            if normalized_order_id is None or normalized_order_id.casefold() not in self._orders:
                return {"ok": False, "error": "Order not found."}

        ticket_id = f"T-{len(self._tickets) + 1:04d}"
        ticket = {
            "ticket_id": ticket_id,
            "summary": summary,
            "category": category,
            "priority": priority,
            "order_id": normalized_order_id,
        }
        self._tickets.append(ticket)
        self._persist_ticket(ticket)
        return {"ok": True, "ticket_id": ticket_id}

    def list_tickets(self) -> list[dict[str, Any]]:
        """Return this store instance's support tickets."""
        return [ticket.copy() for ticket in self._tickets]
