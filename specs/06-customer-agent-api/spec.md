# Spec: Feature 5 — Customer Agent and Backend

- Feature: 06 Customer Agent & Backend
- Status: Planned

> Covers A1–A12, X2/X3/X5, T8, T13, G14/G15/G16/G17 contract names from TECH-REQUIREMENTS-PHASE-2.md sections 4–5.

## 1. Goal
Customers log in with customer ID + last 4 phone digits and chat with an assistant that answers help questions from the RAG knowledge base, reads only their own orders, pays refunds ≤ Rs 1,000 automatically, and hands over anything else as tickets.

## 2. Rules
- A1: `load_customers(path="data/customers.json")` → `{customer_id: dict}`; `check_login(customers, customer_id, last4)` true only for existing ID with matching last 4 digits; wrong ID and wrong digits give the same 401 message.
- A2: login returns an unguessable `secrets.token_urlsafe` session token; every other endpoint requires `Authorization: Bearer <token>` (401 otherwise).
- A3: customer ID always from the session/`CustomerContext`, never from the message or AI.
- A4: exactly 8 tools: `search_help`, `get_my_orders`, `get_order`, `find_products`, `check_refund`, `request_refund`, `create_ticket`, `check_my_tickets` (`CUSTOMER_TOOL_NAMES`).
- A5: instructions — help answers only from `search_help` results with source naming; "not found" → say so + offer ticket, never guess; order facts only from tools; reply in customer's language; QuickBasket topics only; never other customers.
- A6: memory per `thread_id = "customer_id:chat_id"` with `context_schema=CustomerContext`; one customer can never continue another's chat (thread ID embeds the session customer).
- A7: another customer's order answers exactly like an unknown order.
- A8/A9: endpoints `GET /api/health`, `POST /api/login`, `POST /api/logout`, `POST /api/chat`, `GET /api/tickets`; chat reply carries `reply`, `sources`, `ticket` (`{"ticket_id", "status"}` or null).
- A10: invalid token → 401; CORS allows only `FRONTEND_ORIGIN`.
- A11: tool/help-center failure → apology + ticket offer (`tool_error` ticket), backend never crashes.
- A12: logs per Phase 1 format plus `customer_id`; session tokens never logged.
- T8: `request_refund` runs rules R7–R13 on the customer's own order; ≤ Rs 1,000 paid at once (`{"result": "paid", ...}`), over Rs 1,000 → `refund_review` ticket (`{"result": "ticket", ...}`), not eligible → refused, nothing created.
- X3/P-contract: `Store(data_dir="data", today=None, db_path=None)` — with `db_path`, refunds and tickets persist in SQLite and reload into a new `Store`; item line still refundable once across restarts (R13).
- G14: tools read `runtime.context.customer_id` only; `chat_once(agent, customer_id, chat_id, message)` runs thread `"customer_id:chat_id"` with `CustomerContext(customer_id)` and returns reply/sources/ticket from this message's tool results.
- G15: max `MAX_MESSAGES_PER_10_MIN` messages per customer per 10 minutes → 429 polite message (`rate_limited` log).
- G16: 5 wrong logins for one ID in 10 minutes locks that ID for 10 minutes → 429.
- G17: `ToolCallLimitMiddleware(tool_name="request_refund", thread_limit=2)`.
- T4/T9: before the agent runs, `detect_handover(message)` checks safety/legal/asked_for_human and opens a ticket; when a ticket exists for the message the reply ends with its number, status, and "Our team replies within 24 hours."
- X4: every new ticket triaged with `triage_message`; triage failure keeps the reason's defaults (ticket never lost).
- T7: one open ticket per customer+order (or per reason without order); repeat handover adds a note, same number, `existing: True`.
