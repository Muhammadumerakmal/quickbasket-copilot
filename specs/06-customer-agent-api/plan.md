# Plan + Tasks: Feature 5 (Customer Agent & Backend)

Plan:
1. `tickets.py` lands first (Feature 6 core) because the customer agent's `create_ticket` tool and the handover path need `TicketDesk`; see spec 07.
2. `Store(db_path=...)`: keep the in-memory Phase 1 behavior when `db_path` is None; when given, mirror refunds/tickets into a SQLite mirror table and load them in `__init__`, so `issue_refund`'s "already refunded" check and Phase 1 ticket listing survive restarts (X3).
3. `customer_agent.py`: 8 tools in A4 order; every tool serializes its result to JSON text; order tools filter by `runtime.context.customer_id` (get_order/check_refund/request_refund treat foreign orders as unknown, A7); `request_refund` implements T8 in code (no HITL, X2); `create_ticket` applies triage with reason-default fallback (X4) and logs `ticket_created`.
4. `chat_once` collects `sources` (search_help sources) and the ticket result from this message's tool messages only, then returns the A9 shape.
5. `api.py` `create_app(...)`: token sessions in memory; rate-limit and login-lock windows in memory per customer ID (G15/G16); `detect_handover` before the agent (T4); CORS restricted to `FRONTEND_ORIGIN`; every chat/login line logged with `customer_id`, never the token (A12).
6. Tests: login parity + lockout, 401s, rate limit, A7 parity via scripted model, T8 all three branches, G17 limit, session isolation, sources/ticket extraction, tool-error apology path.

Tasks:
- [ ] `Store(db_path=...)` SQLite persistence + reload tests
- [ ] `customer_agent.py` (8 tools, CustomerContext, build_customer_agent, chat_once)
- [ ] `api.py` customer endpoints with fakes injection
- [ ] ≥10 tests named after rules; full suite green offline
