# Plan: Feature 1 — Store Tools & Privacy

- Spec: specs/01-store-tools/spec.md

> This plan covers only R1–R18. It adds plain Python store functions and tests; it does not add AI, tools, or dependencies.

## 1. Approach
Load the provided orders and products from the `data_dir` passed to each `Store`. Build a per-instance product index to enrich each order item with product name and category, while taking SKU, quantity, and price from the order line. Put text PII replacement in the contract function `copilot.safety.mask_pii`; use it for delivery notes, and mask the order phone in the shorter first-four/last-two display form. Implement product search, refund validation/issuance, and ticket validation in plain Python, keeping refunds and tickets on the store instance. Write each test group before its implementation and use an injected `today` for refund boundaries.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/01-store-tools/spec.md` | New | Defines Feature 1 scope, R1–R18, acceptance criteria, and exclusions. |
| `specs/01-store-tools/plan.md` | New | Describes the implementation and test approach. |
| `specs/01-store-tools/tasks.md` | New | Tracks test-first implementation steps. |
| `copilot/safety.py` | New | Implements the exact `mask_pii(text)` contract for R5. |
| `copilot/store.py` | New | Implements `normalize_order_id`, `Store`, order/product lookup, refund checks/issuance, and tickets per TECH-REQUIREMENTS.md section 4. |
| `tests/test_store.py` | New | Tests the Feature 1 acceptance criteria using pytest and the provided data. |
| `data/orders.json` | Unchanged | Read-only order source. |
| `data/products.json` | Unchanged | Read-only product source and SKU lookup for order item names/categories. |
| `pyproject.toml`, `uv.lock` | Unchanged | Feature 1 requires no dependency changes. |
| Setup files/tests | Unchanged | Existing S1–S7 setup remains intact. |

No existing file is expected to change. No `logs/` files or external integration are part of Feature 1.

## 3. Data
Read `data/orders.json` and `data/products.json`; do not write to either. Order objects already provide the contract's top-level order fields. Each order item provides `sku`, `qty`, and `price`; match `sku` against products for `name` and `category`, and compute `line_total = qty * price`. Product records provide `sku`, `name`, `category`, `price`, and `in_stock`. Keep loaded records, tickets, and refunds as instance state; do not share mutable data between `Store` objects.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `mask_pii(text)` in `copilot/safety.py` | Text | Text with supported personal data replaced by required labels | R4–R5; preserve unmatched text. |
| `normalize_order_id(text)` in `copilot/store.py` | Text | Canonical `QB-####` or `None` | R1. |
| `Store(data_dir="data", today=None)` | Data directory and optional ISO date | Independent store instance | R18; defaults date through `store_today()`. |
| `Store.get_order(order_id)` | Order ID | `None`, or dict with `order_id`, `customer_name`, `phone`, `area`, `note`, `status`, `placed_on`, `delivered_on`, `items`, `delivery_fee`, `total`; each item has `sku`, `name`, `category`, `qty`, `price`, `line_total` | R1–R4. |
| `Store.find_products(query)` | Search text | List of at most five dicts with `sku`, `name`, `category`, `price`, `in_stock` | R6. |
| `Store.check_refund(order_id, sku, reason)` | Order, SKU, reason | `{"eligible": bool, "amount": int, "message": str}`; ineligible amount is `0` | R7–R13. |
| `Store.issue_refund(order_id, sku, reason)` | Order, SKU, reason | `{"ok": True, "refund_id": "RF-0001", "amount": int}` or `{"ok": False, "error": str}` | R14; revalidate and increment only on success. |
| `Store.create_ticket(summary, category, priority, order_id=None)` | Ticket values | `{"ok": True, "ticket_id": "T-0001"}` or `{"ok": False, "error": str}` | R15–R17. |
| `Store.list_tickets()` | None | List of dicts with `ticket_id`, `summary`, `category`, `priority`, `order_id` | R17–R18. |
| `Store.list_refunds()` | None | List of dicts with `refund_id`, `order_id`, `sku`, `reason`, `amount` | R14, R18. |

The response dictionaries and item/order keys must match TECH-REQUIREMENTS.md section 4 exactly. Do not add model or agent code.

## 5. Screens
None. Feature 1 exposes Python store operations only.

## 6. Test plan
All cases go in `tests/test_store.py`. Use the provided data, pass a fixed `today` where dates matter, and do not alter or copy customer records into tracked fixtures. The refund matrix test is parameterized over every category/reason pair.

| Test name | Checks criterion |
|---|---|
| `test_R1a_normalizes_documented_order_id_forms` | R1 accepted forms |
| `test_R1b_rejects_malformed_order_ids` | R1 invalid forms |
| `test_R2a_returns_order_and_enriched_item_contract` | R2 keys, product name/category join, line total |
| `test_R2b_unknown_order_returns_none` | R2 unknown ID |
| `test_R3_phone_is_masked_to_first_four_and_last_two` | R3 |
| `test_R4_delivery_note_masks_personal_data` | R4 |
| `test_R5a_masks_supported_phone_formats` | R5 phone formats |
| `test_R5b_masks_cnic_email_and_card` | R5 CNIC/email/card labels |
| `test_R5c_preserves_order_ids_prices_and_other_text` | R5 preservation |
| `test_R6a_searches_case_insensitive_name_substrings` | R6 name search |
| `test_R6b_searches_sku_and_caps_results_at_five` | R6 SKU and limit |
| `test_R6c_empty_or_whitespace_query_returns_no_results` | R6 empty query |
| `test_R7a_non_delivered_order_is_ineligible` | R7 |
| `test_R8a_sku_match_is_case_insensitive` | R8 accepted SKU |
| `test_R8b_sku_not_on_order_is_ineligible` | R8 missing SKU |
| `test_R9a_normalizes_supported_refund_reasons` | R9 accepted variants |
| `test_R9b_unknown_reason_is_ineligible` | R9 invalid reason |
| `test_R10_reason_category_matrix` | R10 all 24 category/reason pairs |
| `test_R11a_fresh_day_one_allowed_and_day_two_refused` | R11 fresh boundary |
| `test_R11b_nonfresh_day_seven_allowed_and_day_eight_refused` | R11 other-category boundary |
| `test_R12_amount_uses_quantity_and_line_price_only` | R12 excludes delivery fee |
| `test_R13_item_line_cannot_be_refunded_twice` | R13 |
| `test_R14_issue_revalidates_and_refused_attempt_uses_no_number` | R14 recheck/sequence |
| `test_R14_successful_refund_ids_are_sequential` | R14 numbering/return shape |
| `test_R15_ticket_validates_summary_length_and_optional_order` | R15 |
| `test_R16_ticket_validates_categories_and_priorities` | R16 |
| `test_R17_successful_ticket_ids_are_sequential` | R17 numbering/return shape |
| `test_R18_each_store_starts_with_isolated_empty_state` | R18 |

The 28 named tests meet the minimum of 18 store tests in TECH-REQUIREMENTS.md. Parameterized cases expand the actual rule coverage without adding dependencies.

## 7. Risks
- Order item JSON omits product name/category, so SKU matching must be case-insensitive and use the provided product records to enrich the contract result.
- Refund rule interactions can hide one another; tests must use delivered orders and set `today` to isolate each eligibility boundary.
- Phone display masking and note PII labels are different contracts; test both separately to prevent returning an unmasked phone or formatting a note number incorrectly.
- Product data contains the four required categories, and delivered orders include each category; tests can exercise the R10 matrix without editing data.
