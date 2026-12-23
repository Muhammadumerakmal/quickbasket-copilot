# Spec: Tickets, Handover and Staff Desk

- Feature: 6 Tickets, Handover and Staff Desk
- Status: Done

> This spec covers T1–T13 of Feature 6 and X3–X4 from `CLIENT-BRIEF-PHASE-2.md` and `TECH-REQUIREMENTS-PHASE-2.md`. Other features remain unchanged.

## 1. Goal
Give the customer assistant a persistent staff ticket desk: create and deduplicate tickets when a customer needs a person, refuse or route refunds above Rs 1,000 for staff approval, let customers see only their own ticket replies, and let staff manage tickets from the terminal.

## 2. User stories
- As a customer, I want to ask for a person and get a ticket number I can follow up with, so that my problem is not lost.
- As a customer, I want to see only my own tickets and staff replies, so that my data and other customers' data stay private.
- As support staff, I want tickets stored in SQLite and listed urgent first, so that I can reply, move status, and approve or reject eligible refund tickets.
- As a manager, I want every ticket triaged and every refund re-checked before payment, so that urgent issues are visible and nothing is paid twice.

## 3. Rules
- T1: Tickets and refunds are saved in a SQLite database file named in settings (`DB_PATH`, default `db/quickbasket.db`). A `TicketDesk` with a file path keeps tickets and its `T-0001` sequence after reopening.
- T2: A ticket has: number (`T-0001`), customer ID, optional order ID, category (R16), priority (R16), status, reason (T4), summary (1–200 characters), short chat summary with personal data masked (≤500 characters), created and updated times, staff reply, internal note, and for refund tickets the SKU and amount.
- T3: Allowed status changes:

  | From | Can change to |
  |---|---|
  | `open` | `in_progress`, `waiting_on_customer`, `resolved` |
  | `in_progress` | `waiting_on_customer`, `resolved` |
  | `waiting_on_customer` | `in_progress`, `resolved` |
  | `resolved` | `closed`, `in_progress` |
  | `closed` | nothing (final) |

- T4: A ticket is created with the reason and default priority in the table below:

  | Reason | When | Priority |
  |---|---|---|
  | `not_found` | The help center says "not found" and the customer still needs an answer | normal |
  | `asked_for_human` | The customer asks for a person (T5) | normal |
  | `refund_review` | A refund over Rs 1,000 passes every rule (T8) | high |
  | `safety` | The message has a safety word (R21) | urgent |
  | `legal` | The message has a legal or public complaint word (R22) | high |
  | `chat_flagged` | 3 blocked messages in one chat (G4) | high |
  | `tool_error` | A tool or the help center broke (A11) | normal |

- T5: Asking for a person means the message contains any of (any capitals, extra spaces are fine): `human`, `real person`, `talk to someone`, `talk to a person`, `customer care`, `manager`, `agent se baat`, `insaan se baat`, `kisi se baat`, `banday se baat`. Safety is checked before legal, and legal before asked-for-human.
- T6: Every new ticket is triaged (R19–R23). Category, priority, and order ID (when owned by the customer) come from triage; the higher priority of T4 and triage is kept. If triage fails, the ticket is still created with the reason defaults (`category="other"`), never lost.
- T7: A customer has at most one open ticket per order (or per reason when there is no order). A second handover about the same thing adds an internal note to that open ticket, returns the same ticket number with `existing: True`, and keeps the higher priority.
- T8 (request_refund): Every refund rule (R7–R13) is checked on the customer's own order. Not eligible: refused with the reason, nothing created. Eligible and ≤ Rs 1,000: paid at once with a refund number. Eligible and > Rs 1,000: nothing paid; a `refund_review` ticket is created for staff.
- T8 (staff approval): `approve_refund_ticket` runs `store.issue_refund` (all rules again). Only on success is the ticket resolved with `refund_id` and `amount`; otherwise nothing is paid and the error is returned. `reject_refund_ticket` saves the reason as staff reply and resolves the ticket.
- T9: When a ticket is created or found during chat, the reply ends with its number, status, and `Our team replies within 24 hours.`
- T10: Customers can see only their own tickets with `ticket_id`, `status`, `summary`, `order_id`, and `staff_reply`. Never internal notes, chat summary, refund internals, or other customers' tickets.
- T11: Staff terminal can list open tickets (urgent first, then oldest first), open one ticket with all details, reply (status becomes `waiting_on_customer`), change status (T3 only), and approve or reject a refund ticket.
- T12: Log events: `ticket_created`, `ticket_updated`, `escalated` (with `reason` and `ticket_id`), `refund_paid`, `refund_ticket`.
- T13: Customers have no tool or endpoint to approve refunds or change ticket status.

## 4. Acceptance criteria
- T1-a: Given a `TicketDesk(file_path)` and a `Store(file_path)` on a temp SQLite file, when a ticket and refund are created and the objects are reopened, then both still exist and the next ticket number continues (`T-0002`).
- T2-a: Given a created ticket, when `get` is called, then it has number, customer ID, order ID, category, priority, status, reason, summary, masked chat summary (≤500), created/updated times, staff reply, internal note, and refund SKU/amount when refund is provided.
- T2-b: Given chat summary containing a phone number/email/CNIC/card, when the ticket is stored, then the chat summary is masked and never contains the raw value.
- T3-a: Given every status and target in the T3 table, when `set_status` runs, then allowed moves succeed and disallowed moves return `{"ok": False, "error"}` without changing status; `closed` is final.
- T4-a: Given each `REASONS` entry, when a ticket is created without a priority, then `REASONS[reason]` is used and `detect_handover` returns the documented reason for safety, legal, and person-asking messages.
- T4-b: Given reason priority and an explicit or triage priority, when the ticket is created, then the higher priority wins and priority is never lowered.
- T5-a: Given each T5 phrase in mixed case with extra spaces, when `detect_handover` runs, then it returns `asked_for_human`; phrases inside unrelated words do not match.
- T6-a: Given a fake model with a scripted `TicketTriage`, when a ticket is created, then category, triaged order ID (only if owned), and higher priority are stored.
- T6-b: Given triage raises/returns no scripted object, when a ticket is created, then creation still succeeds with reason defaults.
- T7-a: Given an open ticket for the same customer and order/reason, when a duplicate is created, then no second ticket exists, the internal note grows, the same ticket number is returned with `existing: True`, and the higher priority is kept.
- T7-b: Given a ticket for another customer or a different order, when a ticket is created, then it is a separate ticket.
- T8-a: Given an eligible refund of Rs 1,000 or less, when `request_refund` runs, then it is paid immediately and logs `refund_paid`.
- T8-b: Given an eligible refund over Rs 1,000, when `request_refund` runs, then nothing is paid, a triaged `refund_review` ticket is created, and `refund_ticket`, `ticket_created`, and `escalated` are logged.
- T8-c: Given an ineligible refund, when `request_refund` runs, then nothing is created or paid.
- T8-d: Given a refund-review ticket, when staff approve and the order/item is still eligible, then a refund is paid, the ticket is resolved, and the result has `refund_id` and `amount`.
- T8-e: Given a refund-review ticket whose order/item is no longer eligible (or already refunded), when staff approve, then no new refund is paid, the ticket is not resolved, and `{"ok": False, "error"}` is returned.
- T8-f: Given a refund-review ticket, when staff reject with a reason, then the staff reply contains the reason and the ticket is resolved with no payment.
- T9-a: Given an API handover chat, when the assistant replies, then the reply ends with the ticket number, its status, and `Our team replies within 24 hours.`
- T10-a: Given two customers with tickets, when `for_customer` and `GET /api/tickets` run, then only that customer's tickets and only the five public fields are returned.
- T11-a: Given open tickets with mixed priorities and ages, when `open_tickets` runs, then urgent comes before high/normal/low and older comes before newer within a priority, with closed/resolved excluded and a deterministic tie-breaker.
- T12-a: Given staff reply and status changes, when CLI runs, then `ticket_updated` is logged; staff approve logs `refund_paid`.
- T13-a: Given `CUSTOMER_TOOL_NAMES`, when inspected, then there is no staff approval or ticket-status tool, and customers cannot approve refunds through chat.

## 5. Edge cases
- Unknown ticket ID returns `{"ok": False, "error"}` for mutations and `None` for `get`.
- Unknown status or disallowed move leaves the ticket unchanged.
- Summary empty, too long, or chat summary too long: create returns an error or safely truncates as specified; summary 1–200 is enforced.
- Invalid category or priority is rejected without creating a ticket.
- Duplicate ticket creation updates internal note and priority but not status or staff reply.
- Refund ticket approval after another refund already paid for the same order/SKU is refused.
- Ticket timestamps use microsecond ISO strings so an immediate reply changes `updated_at`.

## 6. Not included
- Staff web page, streaming replies, online deployment, real payments, WhatsApp/SMS/email.
- Changing Phase 1 store/refund rules, guardrail thresholds, or feature 7 web chat markup.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | T1–T13 and TECH-REQUIREMENTS Feature 6 define the contract. |

## 8. Change log
- v1 (2026-12-23): Feature 6 specification created from CLIENT-BRIEF-PHASE-2 T1–T13 and TECH-REQUIREMENTS-PHASE-2.
- v2 (2026-12-23): Contract gaps closed for category/priority validation, duplicate priority merge, microsecond timestamps, deterministic open order, triage/escalation logs for created and refund-review tickets, triage-linked owned orders, and reply refusal on resolved/closed tickets. Ticket suite expanded to 39 tests; full suite 334 passed.
