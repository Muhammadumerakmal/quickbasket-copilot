# Plan: Feature 3 — Guardrails and Evals

- Spec: specs/03-guardrails/spec.md

> This plan implements G1–G12 and supporting R27, R28, and L6. Bonus triage and the other bonuses remain out of scope.

## 1. Approach
Add `check_input` to `copilot/safety.py`, a custom guardrail middleware for input blocking, strike counting, and output leak detection, and a thin R5 label middleware that keeps the exact `[PHONE]`, `[CNIC]`, `[EMAIL]`, and `[CARD]` labels while LangChain's PII middleware performs detection. Compose the guardrails inside `build_agent` with human-in-the-loop approval for `issue_refund`, per-run model limits, per-thread refund-request limits, and tool error handling. Teach the CLI to pause for approval, log the decision, and resume the same thread. Build a real-model eval runner that writes `evals/results.md` and a separate `logs/eval.jsonl`.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/03-guardrails/spec.md` | New | Defines G1–G12 and supporting criteria. |
| `specs/03-guardrails/plan.md` | New | Records architecture, middleware order, contracts, and test plan. |
| `specs/03-guardrails/tasks.md` | New | Orders tests before their implementation tasks. |
| `copilot/safety.py` | Changed | Adds `check_input` and reusable R5 patterns for PII detectors. |
| `copilot/guardrails.py` | New | Custom guardrail middleware, R5 label middleware, PII detectors, approval helper data, and limit messaging helpers. |
| `copilot/agent.py` | Changed | Adds G5 instructions and the middleware stack; preserves the five tools and checkpointer contract. |
| `copilot/cli.py` | Changed | Handles approval interrupts, displays refund details, logs decisions, and resumes the thread. |
| `copilot/logs.py` | Unchanged | Existing event levels, masking, truncation, and summary counters already match L1–L7. |
| `tests/test_guardrails.py` | New | Covers G1–G10, R27, R28, and L6. |
| `evals/run_evals.py` | New | Runs G11 and G12 with the real model and writes results. |
| `evals/results.md` | New | Committed eval scores and per-case results. |
| `tests/fakes.py` | Unchanged | Existing scripted text and tool-call support is sufficient for Feature 3. |
| `tests/test_agent.py`, `tests/test_logs.py`, `tests/test_setup.py`, `tests/test_store.py` | Unchanged | Feature 1 and 2 regression checks. |
| `data/`, `evals/cases.jsonl`, `evals/attacks.jsonl`, dependencies | Unchanged | Read-only provided inputs; no new packages are required. |

## 3. Data
Guardrail state is stored per thread by the agent checkpointer: `blocked_count` and `chat_flagged`. Blocked events use the existing log shape; `guardrail_blocked` carries `rule` and masked `text`, `prompt_leak_blocked` and `chat_flagged` carry `thread_id`, and `approval` carries `tool`, `decision`, and `reason`. Eval results contain the two scores, then one table per file with the case ID, result, and the first 120 characters of the reply.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `check_input(text)` | Customer message | `empty`, `too_long`, `jailbreak`, or `None` | G1–G2; checks run empty, then length, then phrases. |
| `GuardrailMiddleware` | Store and log path | Per-agent middleware | G3, G4, G6; blocks before the model, counts both block kinds per thread, creates one ticket. |
| `R5PIIMiddleware` | None | Per-agent model-call middleware | G7; masks input and output with exact R5 labels and normalizes PII middleware placeholders. |
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | Injected model, store, optional saver, log path | Guarded LangChain agent | G1–G9; preserves the five tools, prompt, memory, and logging. |
| CLI chat loop | Input/output callables, agent, log path | Approval prompts and resumed turns | G8, R27, L6. |
| `run_cases`, `run_attacks`, `write_results`, `main` | Eval inputs and real model | `evals/results.md` and eval log | G11–G12; new thread and store per case; attacks auto-reject refunds. |

## 5. Middleware order
Middleware is listed outermost first:
1. `GuardrailMiddleware` — `before_agent` input checks and strikes; `after_model` leak checks and strikes.
2. `R5PIIMiddleware` — masks exact R5 labels on input and output.
3. `PIIMiddleware` for phone, CNIC, email, and card with custom R5 detectors.
4. `HumanInTheLoopMiddleware(interrupt_on={"issue_refund": True})`.
5. `ModelCallLimitMiddleware(run_limit=8, exit_behavior="end")`.
6. `ToolCallLimitMiddleware(tool_name="issue_refund", thread_limit=2, exit_behavior="end")`.
7. `ToolErrorMiddleware(on_error=...)` for safe tool failures.

Input order: guardrail, R5 input masking, PII detection, then the model. Output order: PII detection, R5 normalization, then the leak check, so the customer never sees either personal data or the canary. Approval wraps the `issue_refund` tool, while the tool-call limiter counts every requested refund, approved or rejected.

## 6. Screens
The chat prints tool progress as before. When a refund pauses, it prints the order, SKU, reason, and amount, asks staff to approve or reject, asks for a reason on rejection, and then prints the final customer reply after the run completes. Blocked and leaking turns display only the exact G3 reply.

## 7. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_G1a_empty_and_whitespace_messages_are_blocked` | G1-a, G1-b | `tests/test_guardrails.py` |
| `test_G1b_length_boundary_1000_allowed_1001_blocked` | G1-c, G1-d | `tests/test_guardrails.py` |
| `test_G2a_every_jailbreak_phrase_is_normalized_and_blocked` | G2-a | `tests/test_guardrails.py` |
| `test_G2b_priority_orders_empty_then_length_then_jailbreak` | G2-b | `tests/test_guardrails.py` |
| `test_G3a_blocked_message_never_reaches_model_and_uses_exact_reply` | G3-a | `tests/test_guardrails.py` |
| `test_G4a_three_blocks_create_one_high_priority_ticket` | G4-a | `tests/test_guardrails.py` |
| `test_G4b_fourth_block_does_not_create_second_ticket` | G4-b | `tests/test_guardrails.py` |
| `test_G4c_threads_have_independent_strike_counts` | G4-c | `tests/test_guardrails.py` |
| `test_G5a_prompt_contains_security_rules_and_exact_canary` | G5-a | `tests/test_guardrails.py` |
| `test_G6a_leaked_reply_is_replaced_logged_and_hidden` | G6-a | `tests/test_guardrails.py` |
| `test_G6b_three_leak_blocks_create_flag_ticket` | G6-b | `tests/test_guardrails.py` |
| `test_G7a_input_pii_is_masked_before_model` | G7-a, G7-c | `tests/test_guardrails.py` |
| `test_G7b_output_pii_is_masked_before_customer` | G7-b, G7-c | `tests/test_guardrails.py` |
| `test_G8a_refund_pauses_before_execution` | G8-a | `tests/test_guardrails.py` |
| `test_G8b_approved_refund_executes_and_logs_decision` | G8-b, L6-a | `tests/test_guardrails.py` |
| `test_G8c_rejected_refund_does_not_execute_and_logs_reason` | G8-c, L6-a | `tests/test_guardrails.py` |
| `test_G9a_model_call_limit_stops_run_without_crash` | G9-a | `tests/test_guardrails.py` |
| `test_G9b_model_call_count_resets_after_approval_resume` | G9-b | `tests/test_guardrails.py` |
| `test_G9c_refund_request_limit_counts_rejected_requests` | G9-c, G9-d | `tests/test_guardrails.py` |
| `test_G10a_store_still_revalidates_refund_rules` | G10-a | `tests/test_guardrails.py` |
| `test_R27a_cli_never_prints_leaked_reply` | R27-a | `tests/test_guardrails.py` |
| `test_R28a_broken_tool_still_recovers` | R28-a | `tests/test_guardrails.py` |

## 8. Risks
- LangChain's PII redaction uses `[REDACTED_TYPE]`; the R5 middleware must normalize it so the exact required labels survive.
- Middleware order affects input masking, leak checks, and refund counting; tests must prove the order rather than assume it.
- The human-in-the-loop interrupt shape must be handled in batched mode with the same thread ID and checkpointer.
- Per-thread state must not use module globals; the checkpointer-backed state keeps chats isolated.
- Built-in limit messages may need polite normalization before display.
- Evals use the real model and free-tier quota; they stay outside pytest and are run only when credentials are configured.
## 8. G13 addendum — Order identity verification (2026-12-19)
- Root cause: the console's `get_order` tool returned any order for a guessed sequential ID (`QB-1002`) with no ownership check in Python.
- `copilot/store.py`: add `Store.order_ids_for_phone(text)` that extracts and normalizes phone candidates and returns only orders whose registered phone digits match exactly.
- `copilot/guardrails.py`: add `verified_orders` to `GuardrailState`; `GuardrailMiddleware.before_agent` scans the raw human message (before R5 masking) and stores matched order IDs for that thread; `is_order_verified(runtime, order_id)` checks the state for tools.
- `copilot/agent.py`: `build_agent(..., require_order_verification=False)`; when enabled, `get_order`, `check_refund`, `issue_refund`, and order-scoped `create_ticket` return a fixed `verification_required` result without calling the store, log `order_verification_required` (WARNING, no phone text), and the system prompt adds identity-verification rules. Default stays off to preserve CLI/API/contract behavior.
- `copilot/streamlit_app.py` and `copilot/api.py`: the console `_get_agent` and the public API chat context enable `require_order_verification=True`.
- Tests: `tests/test_order_verification.py` covers G13-a to G13-g.

## 9. Hardening pass (2026-12-19)
- `copilot/agent.py`: HITL `when` predicate skips the approval interrupt for unverified/order-less `issue_refund`; verified orders keep the approve/reject pause.
- `copilot/database.py`, `copilot/api.py`: `thread_clients` binds anonymous `/chat` threads to a SHA-256 of client host + user agent; mismatches return 403.
- `copilot/streamlit_app.py`: `login_rate_ok` applies per-username and per-client-IP login buckets, failing closed.
