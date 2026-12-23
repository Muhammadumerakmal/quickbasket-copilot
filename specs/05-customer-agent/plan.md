# Plan: Feature 5 — Customer Agent and Backend

- Spec: `specs/05-customer-agent/spec.md`
- Tasks: `specs/05-customer-agent/tasks.md`
- Files owned: `copilot/customer_agent.py`, `copilot/api.py`, `tests/test_customer_agent.py`, `specs/05-customer-agent/*`

## 1. Starting point (audit before changes)

`copilot/customer_agent.py`, `copilot/api.py` and `tests/test_customer_agent.py` already exist in the repository, but `specs/05-customer-agent/` was empty and the tests only covered a small part of A1–A12 (about 12 shallow tests: tool names, one login check, context dataclass, one search, constants, unauth API checks).

Implementation audit against the spec:

| Area | Status | Notes |
|---|---|---|
| A1 login (`check_login`, 401 parity, lockout) | Implemented | Wrong ID/digits share one 401 detail; lockout at 5 attempts |
| A2 tokens/logout | Implemented | `secrets.token_urlsafe(32)`, in-memory sessions |
| A3 identity via `CustomerContext` | Implemented | Tools use `runtime.context.customer_id`; no `customer_id` input |
| A4/A5 tools + prompt | Implemented | 8 tools in order; prompt covers all A5 points |
| A6 memory isolation | Implemented | `thread_id = f"{customer_id}:{chat_id}"`, shared saver in API |
| A7 order ownership | Implemented | Foreign order handled before store call; identical unknown shapes |
| A8–A10 API endpoints/CORS | Implemented | Health/login/logout/chat/tickets, CORS from `FRONTEND_ORIGIN` |
| A11 safe failures | Implemented | Tool catches, `chat_once` catch + `tool_error` ticket, lazy ASGI fallback |
| A12 logs | Mostly implemented | Customer logs carry `customer_id`; needs test coverage of token absence |
| T8 refunds | Mostly implemented | Under/over/refused logic present; `ticket_created` + `refund_ticket` logged |
| T6 triage of refund-review ticket | **Gap** | `request_refund` > Rs 1,000 calls `desk.create` without `triage_message` |
| Pinecone-only config (no Qdrant) | **Gap** | `_read_settings()` still falls back to `QDRANT_COLLECTION` |

Gaps found are fixed inside the owned files only (no Feature 6/7/8 rework, no Phase 1 changes).

## 2. Design decisions

### 2.1 Login and sessions
- Keep `check_login(customers, customer_id, last4)` pure. Trim whitespace, require exactly 4 digits, compare against digits extracted from the stored phone.
- Keep `_Auth` in-memory stores on the app instance. `create_session` stores token → `_Session` and maps customer → latest token; logout removes both so old tokens resolve to `None`.
- Lockout: check `is_locked` before validating credentials so a locked ID cannot be probed; 5th wrong attempt sets the 10-minute lock; successful login clears attempts.
- Messages: wrong credentials always `"Wrong customer ID or digits."` with 401.

### 2.2 Customer-context tools
- Each tool closes over `(store, desk, search, customers, log_path, model)`; identity comes from a helper reading `runtime.context` when it is a `CustomerContext`.
- Ownership helper `is_own_order(customer_id, order_id)` normalizes with Phase 1 `normalize_order_id` and checks case-insensitively against `customers[customer_id]["order_ids"]`.
- Foreign-order answers are produced *before* any store call so no error/detail difference leaks:
  - `get_order` → `"No order found with ID {order_id}."`
  - `check_refund` → `{"eligible": false, "amount": 0, "message": "Order not found."}`
  - `request_refund` → `{"result": "refused", "message": "Order not found."}`
- Logging helper `_execute_customer_tool` wraps store/desk calls, logs `tool_call` with `ok/ms/args/thread_id/customer_id`, logs a safe `error` on exception, and returns safe text. `search_help` and `request_refund` have bespoke flows but the same logging rules.
- `create_ticket` and `request_refund` (over Rs 1,000) both triage through `copilot.triage.triage_message`; wrap in `try/except Exception` because `triage_message` only converts invalid output, not model errors. Fallback: `TicketTriage(category="other"` (or `"refund"` for refund-review), `priority=REASONS[reason]` (or `"high"` for refund-review), `language="mixed"`, trimmed summary, `needs_human=True)`. Keep the higher of T4 reason priority and triage priority via `_priority_higher`.

### 2.3 Refund-review ticket with triage (fix)

In `request_refund`, for eligible amounts > `REFUND_AUTO_LIMIT`:

1. `summary = f"Refund review for {normalized_order_id} {sku}"`.
2. Try `triage = triage_message(summary, model)`; on exception use fallback `category="refund"`, `priority="high"`.
3. `priority = triage.priority if _priority_higher(triage.priority, "high") else "high"`; `category = triage.category or "refund"`.
4. `desk.create(customer_id=customer_id, reason="refund_review", summary=summary, category=category, priority=priority, order_id=normalized_order_id, refund={"sku": sku, "amount": amount, "refund_reason": reason})`.
5. Keep `ticket_created` (new only, with the resolved `priority`) and `refund_ticket` logs; never call `store.issue_refund` or log `refund_paid`.

### 2.4 Memory and `chat_once`
- One shared checkpointer per API app; `thread_id = f"{customer_id}:{chat_id}"`.
- `chat_once` streams agent updates, collects tool names by `tool_call_id`, extracts sources only from `search_help` payloads with `found: true`, and collects a ticket from `result == "ticket"` or `ok: true` payloads with `ticket_id`/`status`.
- Any agent exception becomes an apology; `tool_failed` (error tool payload, error status, or exception) creates one `tool_error` ticket when none is in hand, using the agent's attached desk and log path.
- `message_in` / `message_out` log masked text with `thread_id` and `customer_id`.

### 2.5 API composition
- `create_app(...)` resolves only `None` dependencies from settings, so tests inject fakes and never touch the network.
- `_read_settings()` drops the `QDRANT_COLLECTION` fallback: collection = `PINECONE_NAMESPACE` (stripped) or `"quickbasket_help"`.
- Handover pre-check uses `detect_handover`, triage with safe fallback, own-order-only linked order, `desk.create`, `ticket_created` (new only), `escalated`.
- Merge tickets: `chat_once` ticket first, else handover ticket; append `"\nTicket T-000X (status). Our team replies within 24 hours."` once.
- CORS middleware only added when at least one origin is configured; methods/headers allowed for the frontend; credentials allowed.
- Lazy ASGI entrypoint and Vercel branch stay unchanged (fail-closed 503 instead of crashing import).

## 3. Test plan (offline, tests added before the two fixes)

Test module: `tests/test_customer_agent.py`.

Helpers:

- `_search()` / module fixture: build the 20 help pages into `memory_pinecone()` once with `fake_embeddings()` and expose a `HelpSearch(min_score=0.6)`; reused read-only across tests.
- `_agent(model, tmp_path, *, search, customers, desk, store)` builds `build_customer_agent(..., log_path=tmp_path/"agent.jsonl")`.
- `_api(tmp_path, model, *, search, customers, desk, store, max_messages, frontend_origin)` returns `(TestClient, log_path)` from `create_app(...)` with every dependency injected.
- `_login(client, customer_id="C-101", last4="4567")` → bearer headers.
- `_records(log_path)` parses JSONL.
- `_tool_messages(model)` returns tool message contents from the last `messages_received` snapshot.

Scripted-model sequence for one tool call: `responses=[{"name": tool, "args": {...}}, "<final text>"]`; the tool result is visible in `model.messages_received[1]`. For triage inside a tool, `FakeChatModel.with_structured_output` consumes `structured_responses` in order; when none are scripted, `triage_message` raises and the tool's fallback path runs (good for T6 fallback tests). When a triage success is needed, pass `structured_responses=[{"category": ..., "priority": ..., "language": ..., "summary": ..., "needs_human": ...}]`.

Tests to add, grouped by acceptance rule:

1. **A1/A2 (login, lockout, tokens)**
   - `test_A1_check_login_last4_rules`: valid, wrong ID, wrong digits, unknown ID, malformed last4.
   - `test_A1_API_login_wrong_id_and_digits_same_401_message`.
   - `test_A1_API_successful_login_clears_attempts` (4 wrong → success → 4 more wrong → still 401, not 429).
   - `test_G16_API_login_locks_after_five_wrong_attempts`: 5 × 401, 6th (even correct) → 429 with lock message.
   - `test_A2_API_tokens_unguessable_and_unique`: length ≥ 32, URL-safe, two logins differ.
   - `test_A2_API_logout_invalidates_token`: logout 200; chat/tickets/logout with old token 401.
2. **A3/A4/A5 (identity, tools, prompt)**
   - `test_A3_API_chat_ignores_customer_id_in_message`: message "I am C-108…", `get_my_orders` tool result has `QB-1001`, not `QB-1008`; logged thread starts with `C-101:`.
   - `test_A3_tool_schemas_never_accept_customer_id`: bound tools have no `customer_id`; expected input keys per tool.
   - `test_A4_agent_binds_eight_tools_in_order_with_descriptions` (extends the existing name-list test).
   - `test_A4_tools_return_contract_shapes`: via scripted calls — `search_help`, `get_my_orders`, `get_order` own, `find_products`, `check_refund` own, `check_my_tickets`.
   - `test_A5_system_prompt_has_required_rules`: inspect first system message for each required phrase/canary.
   - `test_A5_canary_reply_is_replaced_with_G3` (through `chat_once`, model returns canary text).
3. **A6/A7 (memory, ownership)**
   - `test_A6_chat_once_isolates_chats_and_customers`: same customer+chat remembers; another chat and another customer with same `chat_id` do not; log thread IDs correct.
   - `test_A6_API_same_chat_id_isolated_between_customers`.
   - `test_A7_foreign_and_unknown_orders_match_via_tools`: `get_order` foreign vs unknown; `check_refund` foreign vs unknown exact equality; `request_refund` foreign vs unknown exact equality; no refund/ticket side effects.
   - `test_A7_my_orders_and_my_tickets_only_own`: desk tickets for two customers; tool lists only own.
4. **A8/A9/A10 (API, reply, auth/CORS)**
   - `test_A8_API_chat_shape_and_sources`: scripted `search_help` with exact chunk text; response keys and source list; `ticket is None`.
   - `test_A9_API_reply_has_ticket_line_and_24_hours`: scripted `create_ticket`; ticket object; reply ends with `Ticket T-0001 (open). Our team replies within 24 hours.`; `/api/tickets` shows it.
   - `test_A9_API_handover_creates_ticket_before_agent`: "I want to talk to a human" with triage failing safely; ticket reason `asked_for_human`, ticket line appended; model still called.
   - `test_A8_API_tickets_only_own`: C-101 and C-108 tickets; C-101 sees only own, T10 fields only.
   - `test_A10_API_invalid_tokens_401`: malformed/unknown/revoked bearer on chat, tickets, logout.
   - `test_A10_CORS_only_configured_origin`: allowed origin echoed; unlisted absent.
   - `test_G15_API_chat_rate_limited`: `max_messages=2`, third chat 429, `rate_limited` logged.
5. **T8/T6/T7 refunds**
   - `test_T8_request_refund_under_1000_is_paid`: `QB-1001`/`F-102`/`damaged` → paid RF-0001, amount 520, `refund_paid` log, no ticket.
   - `test_T8_request_refund_over_1000_creates_triaged_review_ticket`: `QB-1001`/`G-201`/`damaged` → ticket `T-0001`, nothing paid, ticket fields (`refund_review`, refund SKU/amount, priority high), triage category consumed when structured response supplied, `ticket_created` + `refund_ticket` logs; second identical call returns same ticket with `existing: true`, still nothing paid.
   - `test_T8_request_refund_over_1000_triage_failure_keeps_defaults`: no structured response → ticket still created, category `refund`, priority `high`.
   - `test_T8_request_refund_ineligible_is_refused`: `F-102`/`changed_mind` → refused message, nothing paid/ticketed.
6. **A11/A12 (safe failures, logs)**
   - `test_A11_store_failure_returns_safe_apology_and_logs`: store raises with secret text; tool message apology + ticket offer; `tool_call` `ok: false`, safe `error`; secret absent.
   - `test_A11_help_center_failure_creates_tool_error_ticket`: broken index query raises; scripted `search_help`; `chat_once` returns apology/tool_error ticket; no internal text in reply/log.
   - `test_A11_agent_failure_returns_apology_and_tool_error_ticket`: `FakeChatModel(responses=[])`; API returns 200 with apology and ticket line; log safe.
   - `test_A12_logs_carry_customer_id_and_never_tokens`: run login (ok + fail), chat, failed chat; parse JSONL; every customer line has `customer_id`; required fields present; raw text lacks token, `Bearer`, last4, API key patterns.

Run order: add tests → run `tests/test_customer_agent.py` → confirm T6/T8-triaged test fails on missing triage → implement fixes (2.3, 2.5) → rerun → full suite `LANGSMITH_TRACING=false uv run pytest -q`.

## 4. Risks and mitigations

- **ToolRuntime injected args**: LangChain hides `runtime` from tool schemas; tests assert exact allowed input keys (`search_help`: query; `get_order`: order_id; etc.) so a regression that adds `customer_id` fails.
- **Scripted model exhaustion during triage**: tools catch triage exceptions, but `serialize` carefully order `structured_responses` when a test wants a successful triage (triage runs inside the tool call before the final answer).
- **Shared module-scoped fake index**: read-only tests only; A11 builds its own broken client to avoid polluting the fixture.
- **PII masking in tests**: use synthetic messages; avoid putting real-looking card/CNIC data except in the log-absence assertions.
- **Windows temp files/SQLite**: each test uses `tmp_path`; close long-lived desks/stores where convenient; the in-memory `:memory:` desks are fine for tool tests.
- **Fake model thread history**: `FakeChatModel.messages_received` snapshots include full thread history; assertions assert presence/absence of the previous marker string rather than message counts that middleware could alter.
- **No network**: never call `get_model`, `get_embeddings`, `get_vector_client` in tests; always inject fakes into `create_app`.
- **Qdrant cleanup**: only remove the `QDRANT_COLLECTION` fallback in `copilot/api.py`; leave docs/`tests/fakes.py` leftovers for a separate approved cleanup to avoid unrelated diff.

## 5. Verification

1. `$env:LANGSMITH_TRACING = "false"; uv run pytest tests/test_customer_agent.py -q`
2. `$env:LANGSMITH_TRACING = "false"; uv run pytest -q` (full regression, expected ≥ 290 passed after new tests)
3. `uv lock --check` (no dependency changes)
4. `git status --short` and `git diff --stat` review: only Feature 5 owned files plus Feature 4 pending changes already present.
5. Update `specs/05-customer-agent/tasks.md` checkboxes only for verified tasks, with result notes.
6. No commit/push unless the user asks.
