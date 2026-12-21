# Spec: Feature 6 — Tickets, Handover, Staff Desk

- Feature: 07 Tickets & Staff Desk
- Status: Planned

> Covers T1–T13 and the `copilot/tickets.py` contract in TECH-REQUIREMENTS-PHASE-2.md section 4.

## 1. Goal
Persistent tickets in SQLite with fixed statuses/transitions, rule-based handover detection, refund-review tickets, and a terminal staff desk that can list, inspect, reply, re-status, and approve/reject refund tickets.

## 2. Rules
- T1: `TicketDesk(db_path=":memory:")` persists tickets in SQLite at `DB_PATH` (default `db/quickbasket.db`); `:memory:` for tests.
- T2: ticket fields: number `T-0001`, customer ID, order ID (optional), category, priority, status, reason, summary (1–200 chars), chat summary (personal data hidden, ≤500 chars), created/updated times, staff reply, internal note; refund tickets add SKU + amount.
- T3: statuses `open, in_progress, waiting_on_customer, resolved, closed` with MOVES: open→in_progress|waiting_on_customer|resolved; in_progress→waiting_on_customer|resolved; waiting_on_customer→in_progress|resolved; resolved→closed|in_progress; closed→(nothing).
- T4: `REASONS` = {not_found: normal, asked_for_human: normal, refund_review: high, safety: urgent, legal: high, chat_flagged: high, tool_error: normal}. `detect_handover(text)` → "safety" | "legal" | "asked_for_human" | None, checked in that order; T5 person phrases (any capitals, extra spaces fine): human, real person, talk to someone, talk to a person, customer care, manager, agent se baat, insaan se baat, kisi se baat, banday se baat.
- T6: triage via `triage_message` (X4); priority = higher of REASONS[reason] and triage; triage failure keeps reason defaults.
- T7: `create(...)` dedupes open tickets per customer+order (or customer+reason without order): second handover adds an internal note, returns same number with `existing: True`.
- T8 support: refund tickets carry `{"sku", "amount", "refund_reason"}`.
- T9/T10: customer sees number, status, summary, staff reply (never internal notes, never others' tickets): `for_customer` returns exactly `ticket_id, status, summary, order_id, staff_reply`.
- T11: `open_tickets()` = not resolved/closed, urgent first, then oldest first. CLI: `staff tickets`, `staff ticket T-0001`, `staff reply T-0001 "text"` (status → waiting_on_customer), `staff status T-0001 resolved`, `staff approve T-0001` / `staff reject T-0001 "reason"`.
- T12: log events `ticket_created`, `ticket_updated`, `escalated`, `refund_paid`, `refund_ticket`.
- T13: customers can never approve refunds or change status — approval lives only in `copilot/tickets.py` functions called from the staff CLI; no customer-facing endpoint exposes it.
- Contract: `approve_refund_ticket(desk, store, ticket_id)` re-runs `store.issue_refund` (all rules again, R14); success → `{"ok": True, "refund_id", "amount"}` + ticket resolved; failure → `{"ok": False, "error"}`, nothing paid. `reject_refund_ticket(desk, ticket_id, reason)` saves the reason as staff reply and resolves.
- `get(ticket_id)` returns every T2 field; `set_status` validates against MOVES; `reply` saves text + sets waiting_on_customer; `add_note` appends to internal note.
