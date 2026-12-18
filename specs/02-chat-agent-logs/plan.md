# Plan: Feature 2 — Support Chat Agent and Logs

- Spec: specs/02-chat-agent-logs/spec.md

> This plan implements R24–R29 and L1–L8 only. It leaves guardrail and approval middleware hooks for Feature 3 without implementing those workflows.

## 1. Approach
Build the agent with LangChain 1.x `create_agent`, five typed tools that call the injected store, and a policy prompt assembled from `data/policies.md`. Use a per-agent in-memory LangGraph checkpointer and `thread_id` configuration for isolated conversation history. Log chat and tool events through one JSONL helper that masks via `copilot.safety.mask_pii`; provide summary and recent-line CLI commands. Use injected models and stores in all tests.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/02-chat-agent-logs/spec.md` | New | Defines R24–R29/L1–L8 and Given/When/Then criteria. |
| `specs/02-chat-agent-logs/plan.md` | New | Records architecture, contracts, and test plan. |
| `specs/02-chat-agent-logs/tasks.md` | New | Orders tests before their implementation tasks. |
| `copilot/agent.py` | New | Defines `TOOL_NAMES` and `build_agent(model, store, checkpointer=None, log_path=...)`. |
| `copilot/logs.py` | New | Implements JSONL `log_event` and exact `summarize_logs` result. |
| `copilot/cli.py` | New | Implements chat, log summary, and recent log commands. |
| `tests/test_agent.py` | New | Covers tools, prompt, model injection, memory, and safe tool errors. |
| `tests/test_logs.py` | New | Covers JSONL, schema, masking, truncation, counters, and log CLI. |
| `tests/test_setup.py` | Unchanged | Setup regression checks. |
| `tests/test_store.py` | Unchanged | Feature 1 regression checks. |
| `copilot/config.py`, `copilot/store.py`, `copilot/safety.py` | Unchanged | Existing model factory, plain-Python store, and PII masker. |
| `data/policies.md`, all data files, dependencies | Unchanged | Read policy text only; data and dependency set remain unchanged. |

## 3. Data
One JSON object per line. Chat events include `thread_id`; tool events include `tool`, masked `args`, `ok`, and `ms`; decision events include `tool`, `decision`, and `reason`. The summary returns exactly `messages_in`, `messages_out`, `tool_calls`, `tool_errors`, `blocked`, `refunds_approved`, `refunds_rejected`, and `errors`.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `build_agent(model, store, checkpointer=None, log_path="logs/copilot.jsonl")` | Injected chat model, store, optional LangGraph saver, log path | LangChain agent | R24–R26, R28; create_agent with exactly five tools and a per-agent default `InMemorySaver`. |
| `log_event(path, event, level="INFO", **fields)` | Path, event name, level, extra event fields | Logged dict | L1–L6; one masked JSONL append. |
| `summarize_logs(path)` | Path | Exact summary dict | L7; missing or malformed lines handled safely. |
| `main()` | CLI args/stdin | Terminal output and agent/log actions | R27–R29, L8; model from `get_model`, store from `Store`. |

## 5. Screens
Terminal prompt accepts customer text, `new`, or `exit`; tool starts are printed as progress and the final answer is printed only after a completed agent turn. `logs` prints the summary and `logs --last N` prints recent JSON objects.

## 6. Test plan
Tests are written and confirmed red before production files are implemented.

| Test name | Checks criterion | Test file |
|---|---|---|
| `test_R24a_agent_has_exactly_five_described_tools` | R24a | `tests/test_agent.py` |
| `test_R24b_each_tool_calls_its_matching_store_method` | R24b | `tests/test_agent.py` |
| `test_R24c_agent_uses_injected_model` | R24c | `tests/test_agent.py` |
| `test_R25a_system_instructions_include_policy_and_behavior` | R25a | `tests/test_agent.py` |
| `test_R25b_agent_uses_tool_results_for_store_facts` | R25b | `tests/test_agent.py` |
| `test_R26a_same_thread_remembers_prior_turns` | R26a | `tests/test_agent.py` |
| `test_R26b_threads_do_not_share_history` | R26b | `tests/test_agent.py` |
| `test_R26c_new_command_starts_fresh_chat` | R26c | `tests/test_agent.py` |
| `test_R27a_tool_activity_is_printed_before_reply` | R27a | `tests/test_agent.py` |
| `test_R27b_exit_command_stops_chat` | R27b | `tests/test_agent.py` |
| `test_R27c_new_command_and_final_reply` | R27c | `tests/test_agent.py` |
| `test_R28a_tool_failure_is_logged_and_chat_continues` | R28a | `tests/test_agent.py` |
| `test_R28b_tool_failure_gets_apology_and_ticket_offer` | R28b | `tests/test_agent.py` |
| `test_R29a_cli_uses_existing_environment_model_factory` | R29a | `tests/test_agent.py` |
| `test_L1a_log_event_appends_one_jsonl_record` | L1a | `tests/test_logs.py` |
| `test_L2a_chat_events_have_required_fields` | L2a | `tests/test_logs.py` |
| `test_L3a_required_event_names_and_levels_are_supported` | L3a | `tests/test_logs.py` |
| `test_L4a_masks_pii_in_nested_fields` | L4a | `tests/test_logs.py` |
| `test_L4b_message_and_blocked_text_are_truncated` | L4b | `tests/test_logs.py` |
| `test_L5a_tool_event_records_timing_arguments_and_result` | L5a | `tests/test_logs.py` |
| `test_L6a_approval_decisions_keep_required_details` | L6a | `tests/test_logs.py` |
| `test_L7a_summary_counts_exact_event_categories` | L7a | `tests/test_logs.py` |
| `test_L7b_missing_log_returns_zero_counts` | L7a | `tests/test_logs.py` |
| `test_L8a_cli_displays_summary_and_recent_lines` | L8a | `tests/test_logs.py` |

## 7. Risks
- LangChain tool argument injection and streaming APIs must be verified against the installed 1.x release; tests use real local `create_agent` behavior with only the fake model.
- Thread identifiers must be included in every agent invocation so checkpointer state remains isolated.
- Log masking must recursively handle strings in nested containers and never write `.env` values.
- Feature 3 will add safety/approval middleware; this implementation must keep the agent construction and checkpointer extension points available.
