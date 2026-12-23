# Tasks: Feature 5 — Customer Agent and Backend

- Spec: `specs/05-customer-agent/spec.md`
- Plan: `specs/05-customer-agent/plan.md`

> Each task is small enough to finish and verify on its own. Tasks are in implementation order (tests first, then implementation gaps, then regression).
> The branch already contains a customer agent and API. Treat this as a fresh checklist: verify each acceptance criterion with offline tests before ticking a box, and change only what fails the spec.
> Every test is offline: `FakeChatModel`, `fake_embeddings()`, `memory_pinecone()`, SQLite in `tmp_path`, `TicketDesk`, and `TestClient(create_app(...))`. No test needs a key, `.env` or network.

## 1. Task order and dependencies

| ID | Task | Depends on |
|---|---|---|
| CA-T01 | Tests: login, lockout, session tokens, logout (A1, A2, G16) | — |
| CA-T02 | Tests: session identity, 8 tools + shapes, A5 prompt (A3, A4, A5) | CA-T01 |
| CA-T03 | Tests: chat/customer memory isolation, foreign-order parity (A6, A7) | CA-T02 |
| CA-T04 | Tests: API endpoints, reply/ticket line, auth, CORS, rate limit (A8, A9, A10, G15) | CA-T03 |
| CA-T05 | Tests: refund flows, triage, duplicate handover (T6, T7, T8) | CA-T03 |
| CA-T06 | Tests: safe failures and customer logs (A11, A12) | CA-T04 |
| CA-T07 | Fix: triage refund-review tickets over Rs 1,000 (T6, T8) | CA-T05 |
| CA-T08 | Fix: Pinecone-only namespace setting in API (no Qdrant fallback) | CA-T04 |
| CA-T09 | Full regression, lock check, diff review, task update (A1–A12) | CA-T01…CA-T08 |

Order: add all tests first (CA-T01 → CA-T06), run the module to confirm the known T8-triage gap fails, then apply the two narrow fixes (CA-T07, CA-T08), then run the full suite and update tasks (CA-T09).

---

## 2. Tasks

### CA-T01 Tests: login, lockout, session tokens, logout (A1, A2, G16)

- [x] **Task**
- **Depends on:** none
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** A1-a–e, A2-a–c
- **Done when:** tests cover `check_login` valid/wrong/unknown/malformed last4, identical 401 detail for wrong ID and wrong digits, 429 lock after 5 wrong attempts (and attempt clearing on success), token length/uniqueness, logout invalidation (401 on chat/tickets/logout with old token), all with fakes and `tmp_path`.
- **Result:** Verified with `test_A1_login_parity_wrong_id_and_wrong_digits_same`, `test_A1_API_wrong_id_and_wrong_digits_same_401_body`, `test_A1_API_successful_login_clears_wrong_attempts`, `test_G16_API_login_locks_after_five_wrong_attempts`, `test_A2_API_tokens_unguessable_and_unique`, `test_A2_API_logout_invalidates_token`, `test_API_login_*`, `test_API_logout_requires_auth`. All pass offline.

### CA-T02 Tests: session identity, 8 tools + shapes, A5 prompt (A3, A4, A5)

- [x] **Task**
- **Depends on:** CA-T01
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** A3-a–c, A4-a–c, A5-a–b
- **Done when:** tests prove no tool schema accepts `customer_id`, the agent binds exactly the 8 contract tools in order with descriptions, a chat claiming "I am C-108" under a C-101 token returns only C-101's orders, each tool returns its contract shape against injected fakes, the system prompt contains every A5 rule plus canary, and a canary reply is replaced with `G3_REPLY`.
- **Result:** Verified with `test_A3_customer_context_has_customer_id`, `test_A3_API_chat_identity_comes_from_session_not_message`, `test_A3_and_A4_agent_binds_eight_tools_without_customer_id_param`, `test_A4_customer_tool_names_exactly_eight`, `test_A4_tools_return_contract_shapes`, `test_A5_system_prompt_contains_required_rules`, `test_A5_canary_reply_is_replaced_with_G3`. Bound tool inputs match contract (`search_help`/`get_order`/etc.), no `customer_id` parameter; tool-message JSON helper tolerates PII middleware redaction of 16-digit float scores (`1.[CARD]`).

### CA-T03 Tests: chat/customer memory isolation, foreign-order parity (A6, A7)

- [x] **Task**
- **Depends on:** CA-T02
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** A6-a–e, A7-a–d
- **Done when:** tests prove same customer+chat remembers, different chat and different customer with same chat ID share nothing (via `chat_once` and API), logs carry `thread_id = "C-101:chat-1"` with `customer_id`, foreign order and unknown order give identical unknown answers for `get_order`/`check_refund`/`request_refund` with no side effects, and `get_my_orders`/`check_my_tickets` list only own records.
- **Result:** Verified with `test_A6_chat_once_isolates_chats_and_customers`, `test_A6_API_same_chat_id_isolated_between_customers`, `test_A7_foreign_order_matches_unknown_order_via_tools`, `test_A7_my_orders_and_my_tickets_only_own`, `test_ticket_desk_for_customer_excludes_internal_note`. Foreign/unknown orders return the same unknown payloads; no refunds or tickets created.

### CA-T04 Tests: API endpoints, reply/ticket line, auth, CORS, rate limit (A8, A9, A10, G15)

- [x] **Task**
- **Depends on:** CA-T03
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** A8-a–d, A9-a–c, A10-a–c, G15 cross-check
- **Done when:** tests cover health, chat response shape with `sources` from a scripted `search_help` call, `/api/tickets` own-only T10 fields, `create_ticket` reply ending with `Ticket T-0001 (open). Our team replies within 24 hours.`, handover pre-agent ticket + safe triage fallback, malformed/unknown/revoked token 401s, CORS allowed vs unlisted origin, and 429 after `max_messages`.
- **Result:** Verified with `test_A8_API_chat_shape_and_sources`, `test_A8_API_tickets_only_own_and_only_t10_fields`, `test_A9_API_create_ticket_reply_has_ticket_line`, `test_A9_API_handover_creates_ticket_before_agent`, `test_A10_API_invalid_tokens_are_401`, `test_A10_CORS_allows_only_configured_origin`, `test_G15_API_chat_rate_limited`, plus health/401 baseline tests.

### CA-T05 Tests: refund flows, triage, duplicate handover (T6, T7, T8)

- [x] **Task**
- **Depends on:** CA-T03
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** T8-a–c, T6-a, T7-a
- **Done when:** tests cover eligible ≤ Rs 1,000 paid once with `refund_paid` and no ticket, eligible > Rs 1,000 becoming an open `refund_review` ticket with no payment and `ticket_created`/`refund_ticket` logs, triage success using the structured category while keeping `high` priority, triage failure keeping defaults (`refund`/`high`) without losing the ticket, ineligible reason refused with nothing paid/ticketed, and a repeat request returning the same ticket (`existing`) without paying twice.
- **Result:** Verified with `test_T8_request_refund_under_1000_is_paid`, `test_T8_request_refund_over_1000_creates_triaged_review_ticket`, `test_T8_request_refund_over_1000_triage_failure_keeps_defaults`, `test_T8_and_T7_second_refund_request_returns_existing_ticket`, `test_T8_request_refund_ineligible_is_refused`, `test_t8_refund_under_1000_paid`, `test_ticket_desk_create_with_refund`. The triaged-review test failed before CA-T07 (`priority` stayed `high`) and passes after it.

### CA-T06 Tests: safe failures and customer logs (A11, A12)

- [x] **Task**
- **Depends on:** CA-T04
- **Files:** `tests/test_customer_agent.py`
- **Acceptance criteria:** A11-a–d, A12-a–d
- **Done when:** tests cover a raising store tool returning safe apology + optional ticket, broken help-center query creating a `tool_error` ticket via `chat_once`, model exhaustion returning an apology + `tool_error` ticket through the API with 200, safe `error` logs without exception text, and JSONL log assertions that login/chat/tool/ticket/refund lines include `customer_id`, Phase 1 fields, and never include the token, `Bearer`, last4 or key patterns.
- **Result:** Verified with `test_A11_store_failure_returns_safe_apology_and_logs`, `test_A11_help_center_failure_creates_tool_error_ticket`, `test_A11_agent_failure_returns_apology_and_tool_error_ticket`, `test_A12_logs_carry_customer_id_and_never_tokens`. Logs use the Phase 1 `time`/`level`/`event` keys; exceptions and tokens never appear.

### CA-T07 Fix: triage refund-review tickets over Rs 1,000 (T6, T8)

- [x] **Task**
- **Depends on:** CA-T05
- **Files:** `copilot/customer_agent.py`
- **Acceptance criteria:** T6-a, T8-b
- **Done when:** `request_refund` over Rs 1,000 calls `triage_message` on the review summary, falls back to `category="refund"` / `priority="high"` on any triage error, keeps the higher of `high` and the triage priority, still pays nothing, and the CA-T05 triage tests pass.
- **Result:** `request_refund` now builds `review_summary`, starts `review_category = "refund"` and `review_priority = REASONS["refund_review"]`, calls `triage_message(review_summary, model)` inside a safe `try/except`, keeps the higher triage priority, passes them to `desk.create`, logs the resolved priority in `ticket_created`, and logs `escalated` with `customer_id`. Paid nothing in all review tests; triage success (`urgent`) and triage fallback (`refund`/`high`) both pass.

### CA-T08 Fix: Pinecone-only namespace setting in API (no Qdrant fallback)

- [x] **Task**
- **Depends on:** CA-T04
- **Files:** `copilot/api.py`
- **Acceptance criteria:** A8-d, Phase 2 Pinecone rule
- **Done when:** `_read_settings()` resolves the help namespace from `PINECONE_NAMESPACE` (stripped) or `quickbasket_help`, no `QDRANT_COLLECTION` fallback remains in `copilot/api.py`, and API tests still pass.
- **Result:** `_read_settings()` now uses `os.getenv("PINECONE_NAMESPACE", "").strip() or "quickbasket_help"`; `Select-String` finds no `QDRANT` reference in `copilot/api.py`; API tests pass.

### CA-T09 Full regression, lock check, diff review, task update (A1–A12)

- [x] **Task**
- **Depends on:** CA-T01…CA-T08
- **Files:** `specs/05-customer-agent/tasks.md` (results only)
- **Acceptance criteria:** all of A1–A12, T8/T6 cross-checks
- **Done when:** `LANGSMITH_TRACING=false uv run pytest tests/test_customer_agent.py -q` and `LANGSMITH_TRACING=false uv run pytest -q` pass, `uv lock --check` passes, `git status --short` contains only intended files, and every checked task above has a result note.
- **Result:** `uv run pytest tests/test_customer_agent.py -q` → 43 passed (31.58s); `uv run pytest -q` → 311 passed (72.67s, includes the 43 Feature 5 tests plus tests added to the tree meanwhile for other features); `uv lock --check` → "Resolved 101 packages", exit 0. Reviewed `git status --short`: Feature 5 changes are `specs/05-customer-agent/*`, `tests/test_customer_agent.py`, `copilot/api.py` and `copilot/customer_agent.py`; other modified/untracked files present in the working tree belong to parallel Feature 4/6/7 work and were left untouched. No commit/push performed.
