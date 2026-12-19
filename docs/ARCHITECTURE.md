# Architecture

## High-level flow

```text
Customer/staff input
  -> transport (CLI / Streamlit / FastAPI)
  -> guardrail middleware (empty, length, jailbreak, three strikes)
  -> PII masking middleware (input)
  -> create_agent loop (5 tools)
       -> get_order / find_products / check_refund (read-only)
       -> issue_refund -> HumanInTheLoopMiddleware (staff approval) -> store rules
       -> create_ticket -> store validation
  -> output guardrails (canary leak check, PII masking, limit messages)
  -> privacy-safe JSON Lines log + masked persistence + safe response
```

## Modules
| Module | Responsibility |
|---|---|
| `copilot/config.py` | Environment-backed model creation (`get_model`), store date, optional tracing setup. |
| `copilot/safety.py` | R5 PII patterns, `mask_pii`, and G1/G2 `check_input`. |
| `copilot/store.py` | Plain-Python R1–R18 order, product, refund, and ticket rules. |
| `copilot/logs.py` | JSON Lines `log_event`, recursive `mask_data`, `summarize_logs`. |
| `copilot/guardrails.py` | LangChain middleware for input blocks, three strikes, canary checks, PII, polite limit replies, and safe tool errors. |
| `copilot/agent.py` | `build_agent` with five tools, hardened system prompt, HITL approval, model/tool limits, and logging. |
| `copilot/triage.py` | `TicketTriage`, `apply_priority_rules` (R20–R23), `triage_message`. |
| `copilot/auth.py` | PBKDF2-SHA256 staff password hashing and environment-backed authentication. |
| `copilot/database.py` | Thread-safe SQLite repository for sessions, thread owners, tickets, refunds, messages, pending approvals, audit, rate limits, and counters. |
| `copilot/persistent_store.py` | `Store` subclass that persists tickets/refunds, allocates global IDs, and prevents duplicate refunds across sessions. |
| `copilot/staff_service.py` | Server-side approval validation, audit recording, ticket status updates, dashboard snapshot. |
| `copilot/streamlit_app.py` | Authenticated support console (chat, dashboard, tickets, refunds, audit). |
| `copilot/api.py` | FastAPI app factory, schemas, auth dependency, rate limits, routes (including audited refund decisions), safe errors. |
| `copilot/tracing.py` | Optional environment-driven LangSmith configuration and safe trace metadata. |
| `copilot/cli.py` | Terminal chat, triage, and log commands. |

## Agent middleware order
`build_agent` applies:
1. `GuardrailMiddleware` — `before_agent` blocks unsafe input and, on web surfaces, marks orders verified when the raw message contains their registered phone; `after_model` replaces canary leaks and counts strikes. Order-scoped tools refuse unverified orders with `verification_required` and log `order_verification_required`.
2. `R5PIIMiddleware` — masks all four PII types before model calls and in replies.
3. Built-in `PIIMiddleware` instances — defence in depth for the same R5 patterns.
4. `HumanInTheLoopMiddleware` — interrupts before `issue_refund`; on verification-enabled surfaces the `when` predicate skips the interrupt for unverified or order-less requests (the tool then returns `verification_required`).
5. `ModelCallLimitMiddleware` — at most 8 model calls per run; a resumed run counts from zero.
6. `ToolCallLimitMiddleware` — at most 2 `issue_refund` requests per thread.
7. `LimitMessageMiddleware` — replaces built-in limit text with a polite QuickBasket reply.
8. `ToolErrorMiddleware` — returns a safe apology and ticket offer instead of crashing.

## Persistence schema (SQLite)
| Table | Key fields |
|---|---|
| `sessions` | `token`, `username`, `current_thread`, `created_at` |
| `thread_owners` | `thread_id`, `username`, `created_at` |
| `thread_clients` | `thread_id`, `client_key`, `created_at` |
| `tickets` | `ticket_id`, `session_id`, `summary`, `category`, `priority`, `order_id`, `status`, `created_at` |
| `refunds` | `refund_id`, `session_id`, `order_id`, `sku`, `reason`, `amount`, `decision`, `actor`, `created_at`; unique `(order_id, sku)` |
| `chat_messages` | `id`, `session_id`, `role`, `content`, `created_at` |
| `pending_approvals` | `session_id`, `thread_id`, `requests`, `created_at` |
| `audit` | `id`, `created_at`, `actor`, `action`, `target`, `details` |
| `rate_events` | `id`, `bucket`, `created_at` |
| `counters` | `name`, `value` (`T`, `RF`) |

LangGraph's `SqliteSaver` stores checkpoints in the same database file. All stored text passes through `mask_data` before insertion.

## Session and authorization model
- **Streamlit:** PBKDF2 login -> opaque session token in the URL (`sid`) -> session row binds token to user and thread -> thread owner enforced on approvals and reads -> logout deletes the session.
- **FastAPI:** `POST /auth/login` returns an opaque bearer token -> staff endpoints require a valid token -> thread ownership prevents cross-session approvals/reads -> refund decisions validate actor, decision, reason, and pending requests before resuming. The public `/chat` route still requires the registered order phone before any order-scoped tool returns data, and binds each anonymous thread to a hash of the first caller's host + user agent (`thread_clients`) so another caller cannot reuse the thread ID and inherit verified orders.
- **CLI:** local operator session with a random thread ID per chat; refund decisions are typed interactively and logged.

## Error handling
- Tool exceptions are caught around each tool call, logged as `tool_call ok=false` plus an `error` event, and replaced with a safe apology.
- Agent/transport exceptions are logged with a safe marker; the API returns generic 5xx messages and never a traceback.
- Malformed interrupts/pending approvals are ignored/refused and never authorize money.
- Invalid triage structured output becomes a fixed-shape `other`/`needs_human` result rather than crashing.
