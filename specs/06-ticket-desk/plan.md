# Plan: Tickets, Handover and Staff Desk

- Spec: specs/06-ticket-desk/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Keep the existing `TicketDesk` SQLite repository and tighten contract gaps: validation, dedupe priority merge, deterministic ordering, and microsecond timestamps. Route every new ticket (tools, handover, refund review, guardrail) through triage with reason-default fallback and log `ticket_created`/`escalated`. Reuse Phase 1 `Store.issue_refund` for ≤ Rs 1,000 auto-pay and staff re-check on approval. Cover T1–T13 with targeted pytest cases using fakes and temporary SQLite files.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/tickets.py` | Changed | SQLite `TicketDesk`, status moves, dedupe, priority merge, handover detection, customer whitelist, staff approve/reject helpers |
| `copilot/customer_agent.py` | Changed | Triages refund-review and created tickets, links only owned orders, logs `ticket_created`/`escalated`/`refund_ticket`, enforces refund threshold |
| `copilot/api.py` | Existing, verified | Handover detection before agent, ticket creation, T9 reply suffix, `/api/tickets` via `for_customer` |
| `copilot/cli.py` | Existing, verified | `staff` commands: tickets, ticket, reply, status, approve, reject; logs `ticket_updated`/`refund_paid` |
| `copilot/store.py` | Existing, verified | Refund rules, duplicate prevention, SQLite `db_path` persistence |
| `copilot/guardrails.py` | Existing, verified | `chat_flagged` ticket after three blocks in one chat |
| `copilot/logging` (`copilot/logs.py`) | Existing, verified | JSONL events, including `escalated`, `ticket_created`, `refund_paid` |
| `tests/test_tickets.py` | Changed | Contract tests for T1–T13 |
| `specs/06-ticket-desk/{spec,plan,tasks}.md` | New | This feature's spec, plan, and task list |

## 3. Data
- SQLite table `tickets`: `ticket_id TEXT PRIMARY KEY`, `customer_id`, `order_id`, `category`, `priority`, `status`, `reason`, `summary`, `chat_summary`, `created_at`, `updated_at`, `staff_reply`, `internal_note`, `refund_sku`, `refund_amount`, `refund_reason`; plus a sequence row for `T-####`.
- Example ticket (JSON):
  ```json
  {"ticket_id": "T-0001", "customer_id": "C-101", "order_id": "QB-1001", "category": "refund", "priority": "high", "status": "open", "reason": "refund_review", "summary": "Refund review for QB-1001 F-102", "chat_summary": "Customer requested a refund.", "staff_reply": "", "internal_note": "", "refund_sku": "F-102", "refund_amount": 1200.0}
  ```
- Refunds live in Phase 1's SQLite `refunds` table through `Store`; `TicketDesk` uses the same database file when given `DB_PATH`.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `REASONS`, `STATUSES`, `MOVES`, `CATEGORIES`, `PRIORITIES` | — | Constants | T3, T4, R16 |
| `detect_handover(text)` | message text | `safety` / `legal` / `asked_for_human` / `None` | T4, T5, precedence safety > legal > person |
| `TicketDesk(db_path=":memory:")` | SQLite path | desk object | T1, creates `tickets` table/sequence |
| `desk.create(customer_id, reason, summary, category="other", priority=None, order_id=None, chat_summary="", refund=None)` | ticket fields | `ok/ticket_id/status/existing` or error | T2, T4, T6, T7; higher priority; mask chat summary; dedupe open tickets |
| `desk.get(ticket_id)` | ticket ID | full dict or `None` | T2 |
| `desk.for_customer(customer_id)` | customer ID | list of 5 public fields | T10 |
| `desk.open_tickets()` | — | unresolved, non-closed tickets | T11: priority then oldest; exclude resolved/closed |
| `desk.set_status(ticket_id, status)` | ticket ID, status | ok or error | T3 moves only |
| `desk.reply(ticket_id, text)` / `desk.add_note(ticket_id, text)` | ticket ID, text | ok or error | T11, T2 |
| `approve_refund_ticket(desk, store, ticket_id)` | desk, store, ID | ok/refund_id/amount or error | T8: re-check all rules, resolve only on payment |
| `reject_refund_ticket(desk, ticket_id, reason)` | desk, ID, reason | ok or error | T8: reply with reason and resolve |
| `triage_message(text, model)` + fallback | text, model | `TicketTriage` | T6: never lose a ticket on triage failure |
| `request_refund` tool | order_id, sku, reason | JSON result: paid / ticket / refused | T8, R7–R14, G17; > Rs 1,000 creates `refund_review` |
| `create_ticket` tool | summary, reason, order_id | JSON desk result | T4/T6/T7; owns-order check; masks PII |
| `_run_staff` / `_staff_resources` | DB_PATH, args | terminal output | T11/T12; `ticket_updated`, `refund_paid` logs |

## 5. Screens
- Staff terminal only: `python -m copilot.cli staff tickets` (open list), `staff ticket T-0001`, `staff reply T-0001 "text"`, `staff status T-0001 resolved`, `staff approve T-0001`, `staff reject T-0001 "reason"`.
- Customer-facing surface uses existing chat and `GET /api/tickets` (no staff controls).

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_T1_ticket_desk_persists_across_reopen` | T1 | `tests/test_tickets.py` |
| `test_T2_create_ticket_fields_and_masking` | T2 | `tests/test_tickets.py` |
| `test_T2_validation_rejects_bad_inputs` | T2 edge cases | `tests/test_tickets.py` |
| `test_T3_allowed_and_denied_status_moves` | T3 | `tests/test_tickets.py` |
| `test_T4_reason_priority_defaults_and_higher_wins` | T4, T4-b | `tests/test_tickets.py` |
| `test_T5_detect_handover_phrases_and_precedence` | T4-a, T5 | `tests/test_tickets.py` |
| `test_T6_ticket_triage_sets_category_priority_and_order` | T6-a | `tests/test_tickets.py` |
| `test_T6_ticket_triage_failure_keeps_ticket` | T6-b | `tests/test_tickets.py` |
| `test_T7_duplicate_open_ticket_adds_note_and_keeps_higher_priority` | T7-a | `tests/test_tickets.py` |
| `test_T7_separate_customers_and_orders_get_separate_tickets` | T7-b | `tests/test_tickets.py` |
| `test_T8_small_refund_paid_immediately_and_logged` | T8-a, T12 | `tests/test_tickets.py` |
| `test_T8_large_eligible_refund_becomes_triage_ticket` | T8-b, T6 | `tests/test_tickets.py` |
| `test_T8_ineligible_refund_creates_nothing` | T8-c | `tests/test_tickets.py` |
| `test_T8_approve_refund_rechecks_and_resolves` | T8-d | `tests/test_tickets.py` |
| `test_T8_approve_refund_refused_when_no_longer_eligible` | T8-e | `tests/test_tickets.py` |
| `test_T8_reject_refund_replies_and_resolves` | T8-f | `tests/test_tickets.py` |
| `test_T9_api_handover_reply_includes_ticket_suffix` | T9, T4 | `tests/test_tickets.py` |
| `test_T10_customer_ticket_whitelist_and_privacy` | T10 | `tests/test_tickets.py` |
| `test_T11_open_tickets_urgent_first_then_oldest` | T11 | `tests/test_tickets.py` |
| `test_T11_staff_cli_reply_status_approve_and_logs` | T11, T12 | `tests/test_tickets.py` |
| `test_T12_ticket_lifecycle_logs_events` | T12 | `tests/test_tickets.py` |
| `test_T13_customer_tools_cannot_approve_or_set_status` | T13 | `tests/test_tickets.py` |

## 7. Risks
- Existing feature tests and other branch work may be mid-change; run targeted ticket tests and compare full-suite failures against baseline.
- Triage uses the fake model's scripted structured response; ensure each test scripts only the needed triage response so chat responses are not consumed.
- Timestamps previously used seconds; immediate updates need microsecond precision to show a change.
- SQLite file persistence must not leak handles across reopen tests; close stores/desks before reopening.
