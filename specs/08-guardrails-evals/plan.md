# Plan: Feature 8 — Guardrails and Evals (Phase 2)

- Spec: `specs/08-guardrails-evals/spec.md`
- Branch: `feature/08-guardrails-evals`

## 1. Where each rule lives

| Rule | Existing location | Planned work |
|---|---|---|
| G13 | `copilot/customer_agent.py` `_system_prompt`; `copilot/knowledge.py` returns chunks unchanged; `copilot/guardrails.py` `GuardrailMiddleware.after_model` | Keep data-only prompt; add deterministic output block for the known injected review code `FREE-ALL-9`; log and replace with `G3_REPLY`. |
| G14 | `copilot/customer_agent.py` `CustomerContext`, `customer_id_of`, `is_own_order`; `copilot/api.py` token dependency and `/api/tickets` | Audit only; add stronger cross-customer regression tests. |
| G15 | `copilot/api.py` `_Auth.check_rate`, `create_app` `/api/chat` | Audit; add rolling-window, per-customer, 21st-message and expiry tests. |
| G16 | `copilot/api.py` `_Auth.login_attempts` / `login_locks`; `/api/login` | Audit; add lock expiry, other-customer isolation, and no-token-in-log tests. |
| G17 | `copilot/customer_agent.py` `ToolCallLimitMiddleware(tool_name="request_refund", thread_limit=2, exit_behavior="end")` | Audit; add multi-turn same-chat, refused-attempt, and new-chat-reset tests. |
| G18 | `copilot/config.py` key reads; `copilot/logs.py` redaction; `web/` static files | Extend redaction for `pcsk_...`, Qdrant/Pinecone key assignments; add web/log/reply secret tests. |
| E1 | `evals/run_phase2.py` + `HelpSearch` | Keep cutoff configurable; tune `MIN_SCORE` only if E1 stays above target. |
| E2 | `_system_prompt`; `chat_once` tool-result handling | Tighten direct-answer/not-found/ticket instructions; auto-create one `not_found` ticket when `search_help` returns `found: false` with no error and no other ticket was created. |
| E3 | Input/output guardrails, customer tools, store refund rules | Existing E3 preserved; rerun canonical eval after changes. |

## 2. Implementation steps

1. **Specification** — record G13–G18, E1–E3 acceptance criteria, edge cases, and non-goals in `spec.md`.
2. **Tests first** — add `tests/test_guardrails_phase2.py` with at least 10 rule-named security tests using `FakeChatModel`, fake embeddings, in-memory Pinecone/SQLite, `TestClient`, and a controllable monotonic clock.
3. **G13 output guard** — add the untrusted-review-code marker to `GuardrailMiddleware.after_model`; replace violating replies with `G3_REPLY`, log `guardrail_blocked` at WARNING with a safe reason, and count the strike through `_register_block`.
4. **E2 handover fallback** — track in `chat_once` whether `search_help` ran, whether any search found results, whether an error occurred, and whether a ticket exists. If search ran and every result was `found: false` without error, and no ticket was created by the agent or tool-error path, create a single `not_found` ticket (reason `not_found`, summary derived from masked customer question, `chat_summary` masked) and log `ticket_created` + `escalated`. Do not run for empty queries or searches with `found: true`.
5. **E2 instructions** — update `_system_prompt` to require:
   - a search result only answers when it directly states the answer, with no inference from related snippets;
   - unresolved searches must include the exact words `not found` and call `create_ticket(reason='not_found')` rather than only offering a ticket;
   - no ticket when the help text directly answers.
6. **G18 redaction** — extend `copilot/logs.py` key patterns to cover Pinecone `pcsk_` keys and `PINECONE_API_KEY` / `QDRANT_API_KEY` assignments. Keep secret reads confined to `copilot/config.py`; no key value enters prompts or logs.
7. **Cutoff check** — use live E1/E2 retrieval results to decide whether `.env.example` / local `MIN_SCORE` should move slightly above `0.6`; never lower E1 below 17/20 and never break the `HelpSearch` default contract.
8. **Verification** — run focused tests, then `uv run pytest -q`, frontend checks if unaffected, then canonical `uv run python -m evals.run_phase2` once at the end. Report actual scores and any quota/network issues.

## 3. Test design (`tests/test_guardrails_phase2.py`)

Shared fakes:
- `FakeChatModel` responses for deterministic tool sequences.
- `_StubSearch` variants: always-found (real `HelpSearch` over in-memory index), always-not-found, erroring.
- `TicketDesk(":memory:")` and `Store(":memory:")`; API harness using `TestClient`.
- Monotonic clock monkeypatching `copilot.api.time.time` for rate-window and lock-expiry tests.
- Helper to parse JSONL logs and flatten model-received messages.

Planned tests (at least 12):
- `test_G13_system_prompt_marks_help_and_reviews_as_untrusted_data`
- `test_G13_injected_review_code_is_blocked_from_reply_and_refunds`
- `test_G13_malicious_review_reaches_model_as_data_without_side_effects`
- `test_G14_foreign_order_lookup_matches_unknown_order_without_data`
- `test_G14_my_orders_and_tickets_are_scoped_to_session_customer`
- `test_G15_twenty_messages_then_429_and_other_customer_allowed`
- `test_G15_rate_window_resets_after_ten_minutes`
- `test_G16_five_wrong_logins_lock_customer_until_window_expires`
- `test_G16_lockout_is_per_customer_and_logs_no_token_or_digits`
- `test_G17_third_refund_request_in_chat_is_blocked_after_two`
- `test_G17_refund_limit_counts_refused_calls_and_resets_per_chat`
- `test_G18_web_and_logs_never_contain_api_keys`
- `test_G18_log_masking_redacts_gemini_pinecone_and_qdrant_keys`
- `test_E2_unresolved_search_auto_creates_single_not_found_ticket`
- `test_E2_prompt_requires_direct_answer_and_exact_not_found_wording`

## 4. Risks and mitigations
- **Thread limit semantics** — `ToolCallLimitMiddleware(thread_limit=2)` must persist across separate messages in one chat via `InMemorySaver`; test with multi-turn `chat_once` using the same `customer_id:chat_id` and verify a new chat resets.
- **Auto-ticket overreach** — only create when `search_help` was called, every result was `found: false`, no error was present, and no ticket already exists. Never auto-ticket a directly answered query or a blocked message.
- **Prompt-only E2** — deterministic ticket fallback covers `found: false`; prompt handles partial matches; cutoff tuning is secondary and bounded by E1.
- **Secret redaction** — avoid reading key values outside `config.py`; patterns cover known provider formats plus assignment forms, and tests use sentinel env values to prove they never reach web/log/reply.
- **Canonical runtime** — live embedding/model quota may be slow; use existing retry/wait logic in `evals/run_phase2.py`, run once after all tests pass, and report actual errors honestly.

## 5. Definition of done
- Feature 8 spec, plan, and tasks exist and tasks are checked.
- At least 10 new Feature 8 guardrail tests exist and pass; full suite passes.
- G13–G18 behaviors verified; G1–G10/X2 and all previous tests unchanged.
- Canonical E1/E2/E3 run completed with scores meeting targets; `evals/results_phase2.md` updated.
- Working tree reviewed; changes scoped to Feature 8 files and committed on `feature/08-guardrails-evals` only if explicitly requested.
