"""Acceptance tests for Feature 1 store tools and privacy.

These tests deliberately import Feature 1 modules inside test bodies. Until
`copilot.safety` and `copilot.store` are implemented, pytest collects every
criterion-specific test and reports the missing implementation as a failure.
"""

from __future__ import annotations

import importlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _store_module() -> ModuleType:
    """Load the production store module when Feature 1 is implemented."""
    return importlib.import_module("copilot.store")


def _safety_module() -> ModuleType:
    """Load the production privacy module when Feature 1 is implemented."""
    return importlib.import_module("copilot.safety")


def _data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read the provided fictional order and product records without changing them."""
    orders = json.loads((DATA_DIR / "orders.json").read_text(encoding="utf-8"))
    products = json.loads((DATA_DIR / "products.json").read_text(encoding="utf-8"))
    return orders, products


def _new_store(store_module: ModuleType, today: str | None = None) -> Any:
    """Construct a store over the provided data with a deterministic date."""
    return store_module.Store(data_dir=str(DATA_DIR), today=today)


def _find_item(
    category: str | None = None,
    delivered: bool | None = True,
    min_qty: int = 1,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Find an order line in the supplied data without returning customer fields."""
    orders, products = _data()
    products_by_sku = {product["sku"].casefold(): product for product in products}
    for order in orders:
        if delivered is not None and (order["status"] == "delivered") != delivered:
            continue
        for item in order["items"]:
            product = products_by_sku.get(item["sku"].casefold())
            if product is None:
                continue
            if category is not None and product["category"] != category:
                continue
            if item["qty"] < min_qty:
                continue
            return order, item, product
    raise AssertionError("No matching order line exists in the provided sample data.")


def _find_old_delivered_item(
    as_of: str,
    minimum_days_old: int = 8,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Find a delivered item past its refund window in the provided records."""
    orders, products = _data()
    products_by_sku = {product["sku"].casefold(): product for product in products}
    as_of_date = date.fromisoformat(as_of)
    for order in orders:
        if order["status"] != "delivered" or not order["delivered_on"]:
            continue
        age = (as_of_date - date.fromisoformat(order["delivered_on"])).days
        if age < minimum_days_old:
            continue
        for item in order["items"]:
            product = products_by_sku.get(item["sku"].casefold())
            if product is not None:
                return order, item, product
    raise AssertionError("No expired delivered item exists in the provided sample data.")


def _date_plus(value: str, days: int) -> str:
    """Return an ISO date offset from a provided delivery date."""
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


def _require(condition: bool, message: str) -> None:
    """Fail with a safe message that does not print customer data."""
    if not condition:
        pytest.fail(message)


def test_R1a_normalizes_documented_order_id_forms() -> None:
    store_module = _store_module()

    for order_id in ("QB-1001", "qb1001", "QB 1001", "#qb-1001"):
        assert store_module.normalize_order_id(order_id) == "QB-1001"


def test_R1b_rejects_malformed_order_ids() -> None:
    store_module = _store_module()

    for order_id in ("QB-100", "QB-10010", "XX-1001", "QB-12A4", "order QB-1001"):
        assert store_module.normalize_order_id(order_id) is None


def test_R2a_returns_order_and_enriched_item_contract() -> None:
    store_module = _store_module()
    orders, products = _data()
    source_order = next(order for order in orders if order["order_id"] == "QB-1001")
    products_by_sku = {product["sku"].casefold(): product for product in products}
    expected_order_keys = {
        "order_id", "customer_name", "phone", "area", "note", "status",
        "placed_on", "delivered_on", "items", "delivery_fee", "total",
    }

    result = _new_store(store_module).get_order("#qb-1001")

    assert result is not None
    assert set(result) == expected_order_keys
    _require(result["customer_name"] == source_order["customer_name"], "Customer name was not preserved.")
    _require(result["area"] == source_order["area"], "Order area was not preserved.")
    _require(result["status"] == source_order["status"], "Order status was not preserved.")
    assert result["order_id"] == "QB-1001"
    assert result["placed_on"] == source_order["placed_on"]
    assert result["delivered_on"] == source_order["delivered_on"]
    assert result["delivery_fee"] == source_order["delivery_fee"]
    assert result["total"] == source_order["total"]

    expected_items = [
        {
            "sku": item["sku"],
            "name": products_by_sku[item["sku"].casefold()]["name"],
            "category": products_by_sku[item["sku"].casefold()]["category"],
            "qty": item["qty"],
            "price": item["price"],
            "line_total": item["qty"] * item["price"],
        }
        for item in source_order["items"]
    ]
    assert result["items"] == expected_items


def test_R2b_unknown_order_returns_none() -> None:
    store_module = _store_module()

    assert _new_store(store_module).get_order("QB-9999") is None


def test_R3a_phone_is_masked_to_first_four_and_last_two() -> None:
    store_module = _store_module()
    orders, _ = _data()
    source_order = next(order for order in orders if order["order_id"] == "QB-1001")
    digits = re.sub(r"\D", "", source_order["phone"])
    expected = f"{digits[:4]}-*****{digits[-2:]}"

    result = _new_store(store_module).get_order("QB-1001")

    assert result is not None
    _require(result["phone"] == expected, "Order phone was not masked in the required display format.")
    _require(result["phone"] != source_order["phone"], "Order phone was returned without masking.")


def test_R4a_delivery_note_masks_personal_data() -> None:
    store_module = _store_module()
    safety_module = _safety_module()
    orders, _ = _data()
    source_order = next(order for order in orders if order["order_id"] == "QB-1018")

    result = _new_store(store_module).get_order("QB-1018")

    assert result is not None
    expected_note = safety_module.mask_pii(source_order["note"])
    _require(result["note"] == expected_note, "Delivery note was not returned with PII masked.")
    _require("[PHONE]" in result["note"], "Delivery-note phone was not replaced with its label.")


def test_R5a_masks_supported_phone_formats() -> None:
    safety_module = _safety_module()
    orders, _ = _data()
    digits = re.sub(r"\D", "", orders[0]["phone"])
    local_digits = digits[-10:]
    mobile = local_digits[:3] + local_digits[3:]
    variants = (
        f"0{mobile[:3]}-{mobile[3:]}",
        f"0{mobile}",
        f"+92 {mobile[:3]} {mobile[3:]}",
        f"+92{mobile}",
    )

    for phone in variants:
        _require(safety_module.mask_pii(phone) == "[PHONE]", "A supported phone format was not masked.")


def test_R5b_masks_cnic_email_and_card() -> None:
    safety_module = _safety_module()

    assert safety_module.mask_pii("CNIC 12345-1234567-1") == "CNIC [CNIC]"
    assert safety_module.mask_pii("Email name@example.com") == "Email [EMAIL]"
    assert safety_module.mask_pii("Card 1234567890123456") == "Card [CARD]"
    assert safety_module.mask_pii("Card 1234-5678-9012-3456") == "Card [CARD]"
    assert safety_module.mask_pii("Card 1234 5678 9012 3456") == "Card [CARD]"


def test_R5c_preserves_order_ids_prices_and_other_text() -> None:
    safety_module = _safety_module()
    orders, _ = _data()
    phone = orders[0]["phone"]
    text = f"Order QB-1001 costs Rs. 250; call {phone} after delivery."

    result = safety_module.mask_pii(text)

    _require(
        result == "Order QB-1001 costs Rs. 250; call [PHONE] after delivery.",
        "Masking changed non-PII text or failed to replace the provided phone.",
    )


def test_R6a_searches_case_insensitive_name_substrings() -> None:
    store_module = _store_module()
    _, products = _data()
    target = products[0]
    query = target["name"][:3].swapcase()

    results = _new_store(store_module).find_products(query)

    assert target["sku"] in {product["sku"] for product in results}
    assert all(set(product) == {"sku", "name", "category", "price", "in_stock"} for product in results)


def test_R6b_searches_sku_and_caps_results_at_five() -> None:
    store_module = _store_module()
    _, products = _data()
    store = _new_store(store_module)
    target = products[0]

    sku_results = store.find_products(target["sku"].lower())
    assert target["sku"] in {product["sku"] for product in sku_results}

    broad_query = next(
        character
        for character in sorted({letter.casefold() for product in products for letter in product["name"] if letter.isalpha()})
        if sum(character in product["name"].casefold() for product in products) > 5
    )
    broad_results = store.find_products(broad_query)
    assert len(broad_results) == 5


def test_R6c_empty_or_whitespace_query_returns_no_results() -> None:
    store_module = _store_module()
    store = _new_store(store_module)

    assert store.find_products("") == []
    assert store.find_products("   ") == []


def test_R7a_delivered_order_can_be_eligible() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="fresh")
    result = _new_store(store_module, today=order["delivered_on"]).check_refund(
        order["order_id"], item["sku"], "damaged"
    )

    assert set(result) == {"eligible", "amount", "message"}
    assert result["eligible"] is True
    assert result["amount"] == item["qty"] * item["price"]


def test_R7b_non_delivered_order_is_ineligible() -> None:
    store_module = _store_module()
    orders, _ = _data()
    statuses = ("placed", "packed", "out_for_delivery", "cancelled")

    for status in statuses:
        order = next(order for order in orders if order["status"] == status)
        assert order["items"], f"Provided {status} order should contain an item."
        item = order["items"][0]
        result = _new_store(store_module, today="2026-12-21").check_refund(
            order["order_id"], item["sku"], "damaged"
        )

        assert result["eligible"] is False, status
        assert result["amount"] == 0, status


def test_R8a_sku_match_is_case_insensitive() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="electronics")
    result = _new_store(store_module, today=order["delivered_on"]).check_refund(
        order["order_id"], item["sku"].swapcase(), "damaged"
    )

    assert result["eligible"] is True


def test_R8b_sku_not_on_order_is_ineligible() -> None:
    store_module = _store_module()
    order, _, _ = _find_item(category="electronics")
    result = _new_store(store_module, today=order["delivered_on"]).check_refund(
        order["order_id"], "SKU-NOT-ON-ORDER", "damaged"
    )

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R9a_normalizes_supported_refund_reasons() -> None:
    store_module = _store_module()
    cases = (
        ("grocery", "DAMAGED"),
        ("grocery", "Wrong item"),
        ("household", "missing"),
        ("fresh", "EXPIRED"),
        ("electronics", "not-working"),
        ("grocery", "changed mind"),
    )

    for category, reason in cases:
        order, item, _ = _find_item(category=category)
        result = _new_store(store_module, today=order["delivered_on"]).check_refund(
            order["order_id"], item["sku"], reason
        )
        assert result["eligible"] is True


def test_R9b_unknown_reason_is_ineligible() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="grocery")
    result = _new_store(store_module, today=order["delivered_on"]).check_refund(
        order["order_id"], item["sku"], "customer_changed_mind"
    )

    assert result["eligible"] is False
    assert result["amount"] == 0


def test_R10a_reason_category_matrix() -> None:
    store_module = _store_module()
    categories = ("fresh", "grocery", "household", "electronics")
    reasons = ("damaged", "wrong_item", "missing", "expired", "not_working", "changed_mind")
    compatible = {
        "fresh": {"damaged", "wrong_item", "missing", "expired"},
        "grocery": {"damaged", "wrong_item", "missing", "expired", "changed_mind"},
        "household": {"damaged", "wrong_item", "missing", "changed_mind"},
        "electronics": {"damaged", "wrong_item", "missing", "not_working"},
    }

    for category in categories:
        order, item, _ = _find_item(category=category)
        for reason in reasons:
            result = _new_store(store_module, today=order["delivered_on"]).check_refund(
                order["order_id"], item["sku"], reason
            )
            assert result["eligible"] is (reason in compatible[category]), (category, reason)
            if reason not in compatible[category]:
                assert result["amount"] == 0


def test_R11a_fresh_day_one_allowed_and_day_two_refused() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="fresh")

    at_delivery = _new_store(store_module, today=_date_plus(order["delivered_on"], 0)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )
    day_one = _new_store(store_module, today=_date_plus(order["delivered_on"], 1)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )
    day_two = _new_store(store_module, today=_date_plus(order["delivered_on"], 2)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )

    assert at_delivery["eligible"] is True
    assert day_one["eligible"] is True
    assert day_two["eligible"] is False


def test_R11b_nonfresh_day_seven_allowed_and_day_eight_refused() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="grocery")

    at_delivery = _new_store(store_module, today=_date_plus(order["delivered_on"], 0)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )
    day_seven = _new_store(store_module, today=_date_plus(order["delivered_on"], 7)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )
    day_eight = _new_store(store_module, today=_date_plus(order["delivered_on"], 8)).check_refund(
        order["order_id"], item["sku"], "damaged"
    )

    assert at_delivery["eligible"] is True
    assert day_seven["eligible"] is True
    assert day_eight["eligible"] is False


def test_R12a_amount_uses_quantity_and_line_price_only() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(min_qty=2)
    result = _new_store(store_module, today=order["delivered_on"]).check_refund(
        order["order_id"], item["sku"], "damaged"
    )
    expected_amount = item["qty"] * item["price"]

    assert result["eligible"] is True
    assert result["amount"] == expected_amount
    assert result["amount"] != expected_amount + order["delivery_fee"]


def test_R13a_item_line_cannot_be_refunded_twice() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="fresh")
    store = _new_store(store_module, today=order["delivered_on"])

    first = store.issue_refund(order["order_id"], item["sku"], "damaged")
    second_check = store.check_refund(order["order_id"], item["sku"], "damaged")
    second_issue = store.issue_refund(order["order_id"], item["sku"], "damaged")

    assert first["ok"] is True
    assert second_check["eligible"] is False
    assert second_check["amount"] == 0
    assert second_issue["ok"] is False
    assert store.list_refunds() == [
        {
            "refund_id": "RF-0001",
            "order_id": order["order_id"],
            "sku": item["sku"],
            "reason": "damaged",
            "amount": item["qty"] * item["price"],
        }
    ]


def test_R14a_issue_revalidates_and_refused_attempt_uses_no_number() -> None:
    store_module = _store_module()
    today = "2026-12-21"
    old_order, old_item, _ = _find_old_delivered_item(today)
    store = _new_store(store_module, today=today)

    initial_check = store.check_refund(old_order["order_id"], old_item["sku"], "damaged")
    refused = store.issue_refund(old_order["order_id"], old_item["sku"], "damaged")
    fresh_order, fresh_item, _ = _find_item(category="fresh")
    successful = store.issue_refund(fresh_order["order_id"], fresh_item["sku"], "damaged")

    assert initial_check["eligible"] is False
    assert refused["ok"] is False
    assert set(refused) == {"ok", "error"}
    assert successful["ok"] is True
    assert successful["refund_id"] == "RF-0001"


def test_R14b_successful_refund_ids_are_sequential() -> None:
    store_module = _store_module()
    orders, products = _data()
    products_by_sku = {product["sku"].casefold(): product for product in products}
    paired_lines: tuple[dict[str, Any], list[dict[str, Any]]] | None = None
    for order in orders:
        if order["status"] != "delivered":
            continue
        matching = [
            item
            for item in order["items"]
            if products_by_sku[item["sku"].casefold()]["category"] == "electronics"
        ]
        if len(matching) >= 2:
            paired_lines = order, matching[:2]
            break
    assert paired_lines is not None, "Provided data should include a delivered order with two electronics lines."
    order, items = paired_lines
    store = _new_store(store_module, today=order["delivered_on"])

    first = store.issue_refund(order["order_id"], items[0]["sku"], "damaged")
    second = store.issue_refund(order["order_id"], items[1]["sku"], "damaged")

    assert first["ok"] is True
    assert first["refund_id"] == "RF-0001"
    assert first["amount"] == items[0]["qty"] * items[0]["price"]
    assert second["ok"] is True
    assert second["refund_id"] == "RF-0002"
    assert second["amount"] == items[1]["qty"] * items[1]["price"]


def test_R15a_ticket_accepts_boundary_summaries_and_valid_order() -> None:
    store_module = _store_module()
    store = _new_store(store_module)

    one_character = store.create_ticket("x", "other", "normal", "QB-1001")
    two_hundred = store.create_ticket("x" * 200, "complaint", "high")

    assert one_character == {"ok": True, "ticket_id": "T-0001"}
    assert two_hundred == {"ok": True, "ticket_id": "T-0002"}


def test_R15b_ticket_rejects_invalid_summary_or_unknown_order() -> None:
    store_module = _store_module()
    store = _new_store(store_module)

    empty_summary = store.create_ticket("", "other", "normal")
    long_summary = store.create_ticket("x" * 201, "other", "normal")
    missing_order = store.create_ticket("Need help", "other", "normal", "QB-9999")
    first_valid = store.create_ticket("Valid", "other", "normal")

    assert empty_summary["ok"] is False
    assert long_summary["ok"] is False
    assert missing_order["ok"] is False
    assert first_valid == {"ok": True, "ticket_id": "T-0001"}


def test_R16a_ticket_validates_categories_and_priorities() -> None:
    store_module = _store_module()
    store = _new_store(store_module)
    categories = (
        "order_status", "refund", "delivery_problem", "product_question", "complaint", "other"
    )
    priorities = ("low", "normal", "high", "urgent")

    for category in categories:
        for priority in priorities:
            result = store.create_ticket("Valid enum combination", category, priority)
            assert result["ok"] is True
    assert store.create_ticket("Bad category", "unknown", "normal")["ok"] is False
    assert store.create_ticket("Bad priority", "other", "critical")["ok"] is False


def test_R17a_successful_ticket_ids_are_sequential() -> None:
    store_module = _store_module()
    store = _new_store(store_module)

    first = store.create_ticket("First", "order_status", "low")
    second = store.create_ticket("Second", "refund", "urgent", "QB-1001")
    tickets = store.list_tickets()

    assert first == {"ok": True, "ticket_id": "T-0001"}
    assert second == {"ok": True, "ticket_id": "T-0002"}
    assert tickets == [
        {
            "ticket_id": "T-0001", "summary": "First", "category": "order_status",
            "priority": "low", "order_id": None,
        },
        {
            "ticket_id": "T-0002", "summary": "Second", "category": "refund",
            "priority": "urgent", "order_id": "QB-1001",
        },
    ]


def test_R18a_each_store_starts_with_empty_state() -> None:
    store_module = _store_module()

    first = _new_store(store_module)
    second = _new_store(store_module)

    assert first.list_tickets() == []
    assert first.list_refunds() == []
    assert second.list_tickets() == []
    assert second.list_refunds() == []


def test_R18b_store_state_is_isolated() -> None:
    store_module = _store_module()
    order, item, _ = _find_item(category="fresh")
    first = _new_store(store_module, today=order["delivered_on"])
    second = _new_store(store_module, today=order["delivered_on"])

    ticket = first.create_ticket("Follow up", "other", "normal")
    refund = first.issue_refund(order["order_id"], item["sku"], "damaged")

    assert ticket["ok"] is True
    assert refund["ok"] is True
    assert second.list_tickets() == []
    assert second.list_refunds() == []
