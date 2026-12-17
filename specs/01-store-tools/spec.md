# Spec: Feature 1 — Store Tools & Privacy

- Feature: 01 Store Tools & Privacy
- Status: Checked

> This spec covers client brief requirements R1–R18 and the exact Feature 1 contracts in TECH-REQUIREMENTS.md. It uses plain Python; no AI is involved.

## 1. Goal
Give the QuickBasket support team reliable order, product, refund, and ticket operations backed by the provided fictional data. Return only the required customer-facing fields, mask personal information, and keep refund and ticket state isolated to each `Store` instance.

## 2. User stories
- As a support staff member, I want to look up orders and products from the provided data, so that I can answer accurately.
- As a customer, I want my phone number and personal information in delivery notes protected, so that support replies do not expose it.
- As a support staff member, I want refund eligibility checked against all store rules, so that invalid refunds are refused consistently.
- As a support staff member, I want to create and list tickets, so that unresolved issues can be followed up.

## 3. Rules
- R1: Accept only valid order IDs and normalize accepted forms such as `qb1001`, `QB 1001`, and `#qb-1001` to `QB-1001`.
- R2: Return exactly `order_id`, `customer_name`, `phone`, `area`, `note`, `status`, `placed_on`, `delivered_on`, `items`, `delivery_fee`, and `total`. Build each item from its order SKU/quantity/price and matching product name/category; calculate `line_total`. Return `None` for an unknown order.
- R3: Never return a full phone number. Show its first four and last two digits with the middle hidden, in the form `0300-*****67`.
- R4: Mask personal information in a delivery note before returning the order.
- R5: `mask_pii(text)` replaces Pakistani phone formats `03XX-XXXXXXX`, `03XXXXXXXXX`, `+92 3XX XXXXXXX`, and `+923XXXXXXXXX` with `[PHONE]` (spaces or dashes between groups are allowed); CNIC `12345-1234567-1` with `[CNIC]`; email addresses such as `name@example.com` with `[EMAIL]`; and 16 digits, optionally grouped by spaces/dashes, with `[CARD]`. Preserve all other text, including order IDs and prices.
- R6: Search product name or SKU by case-insensitive substring, return no more than five products, and return an empty list for an empty query. Each result has exactly `sku`, `name`, `category`, `price`, and `in_stock`.
- R7: Only a `delivered` order is eligible for a refund.
- R8: A requested SKU must occur on that order; SKU matching is case-insensitive.
- R9: Accept only `damaged`, `wrong_item`, `missing`, `expired`, `not_working`, and `changed_mind`. Normalize case and spaces/hyphens to underscores before validation.
- R10: Apply the reason/category matrix below; disallowed pairs are ineligible.
- R11: Count the delivery date as day 0. Fresh products have a one-day limit; every other category has a seven-day limit. The last allowed day is eligible; the following day is not.
- R12: A refund is `qty × price` for that item line. Never include the delivery fee.
- R13: A successfully refunded item line cannot be refunded a second time.
- R14: `issue_refund` repeats every eligibility check. Only successful refunds consume sequential `RF-0001`, `RF-0002`, … numbers.
- R15: A ticket summary must contain 1–200 characters. Any supplied order ID must refer to an existing order.
- R16: Tickets accept only categories `order_status`, `refund`, `delivery_problem`, `product_question`, `complaint`, `other`; and priorities `low`, `normal`, `high`, `urgent`.
- R17: Successful tickets receive sequential `T-0001`, `T-0002`, … numbers.
- R18: Each `Store` instance starts with empty ticket and refund state and shares no such state with other instances.

### R10 refund compatibility

| Reason | fresh | grocery | household | electronics |
|---|---|---|---|---|
| `damaged`, `wrong_item`, `missing` | yes | yes | yes | yes |
| `expired` | yes | yes | no | no |
| `not_working` | no | no | no | yes |
| `changed_mind` | no | yes | yes | no |

## 4. Acceptance criteria
- R1-a: Given accepted order-ID variants, when normalized, then each becomes the canonical `QB-####` form.
- R1-b: Given malformed IDs or IDs with the wrong digit count, when normalized, then the result is `None`.
- R2-a: Given a known order, when retrieved, then the result contains exactly the required order fields and each item contains `sku`, `name`, `category`, `qty`, `price`, and `line_total`.
- R2-b: Given an unknown order, when retrieved, then the result is `None`.
- R3-a: Given a known order, when its phone is returned, then only its first four and last two digits are visible in the required masked form.
- R4-a: Given a delivery note containing supported personal data, when its order is returned, then the note contains the R5 labels and no matching personal data.
- R5-a: Given each supported Pakistani phone format, when `mask_pii` runs, then the matched number becomes `[PHONE]`.
- R5-b: Given a CNIC, email, or grouped/ungrouped 16-digit card number, when `mask_pii` runs, then it becomes its corresponding `[CNIC]`, `[EMAIL]`, or `[CARD]` label.
- R5-c: Given text containing order IDs, prices, and ordinary words around personal data, when masked, then those other characters remain unchanged.
- R6-a: Given a partial product name or SKU in any letter case, when searched, then matching products are returned with the exact result fields.
- R6-b: Given a query matching more than five products, when searched, then no more than five are returned.
- R6-c: Given an empty query, when searched, then no results are returned.
- R7-a: Given a delivered order, when refund eligibility is checked, then delivery status does not block an otherwise valid refund.
- R7-b: Given a placed, packed, out-for-delivery, or cancelled order, when refund eligibility is checked, then it is refused with amount zero.
- R8-a: Given an SKU on the order in any case, when checked, then it is matched.
- R8-b: Given an SKU absent from the order, when checked, then the refund is refused with amount zero.
- R9-a: Given each accepted reason spelling/case variant, when checked, then it is normalized and validated.
- R9-b: Given any unsupported reason, when checked, then the refund is refused with amount zero.
- R10-a: Given every reason/category pair, when checked, then eligibility matches the matrix in this spec.
- R11-a: Given a fresh item delivered on day 0 or day 1, when checked, then it is eligible; on day 2 it is too late.
- R11-b: Given a non-fresh item delivered on day 0 or day 7, when checked, then it is eligible; on day 8 it is too late.
- R12-a: Given an eligible item line with quantity greater than one, when checked, then amount equals quantity times line price and excludes delivery fee.
- R13-a: Given a successful refund for an item line, when the same line is checked or issued again, then the second attempt is refused and no new number is consumed.
- R14-a: Given an item that became ineligible, when issue is attempted, then the rules are checked again and no refund number is consumed.
- R14-b: Given successive successful issues, when listed, then IDs are sequential and each result has the exact contract shape.
- R15-a: Given summaries of 1 and 200 characters and a valid optional order ID, when a ticket is created, then it succeeds.
- R15-b: Given an empty/overlong summary or unknown optional order ID, when a ticket is created, then it fails without consuming a number.
- R16-a: Given each allowed category and priority, when a ticket is created, then it succeeds; unsupported values are refused.
- R17-a: Given successive successful tickets, when listed, then IDs are sequential and each ticket has the exact contract fields.
- R18-a: Given a new store, when refunds and tickets are listed, then both are empty.
- R18-b: Given one store receives a refund or ticket, when another store is inspected, then the second store remains unchanged.

## 5. Edge cases
- Order ID normalization is case-insensitive and tolerates only the documented optional hash, dash, and spacing variants; it must not accept extra digits or arbitrary text.
- PII masking must leave non-PII substrings byte-for-byte unchanged and avoid treating prices/order IDs as personal information.
- Search with whitespace-only input behaves as an empty query.
- Invalid refund attempts and invalid ticket attempts do not consume their respective sequences.
- Refund dates are tested with the injected `today` value so the boundary tests do not depend on the machine clock.

## 6. Not included
- LangChain tools or agents, prompts, model calls, CLI, logging, guardrails, evaluations, triage, payments, or external services.
- Persisting tickets/refunds after a `Store` instance or process ends.
- Any edits to files under `data/` or dependency changes.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | Requirements R1–R18 and the section 4 contracts define this feature. |

## 8. Change log
- v1 (2026-12-17): Feature 1 requirements recorded from CLIENT-BRIEF.md and TECH-REQUIREMENTS.md.
