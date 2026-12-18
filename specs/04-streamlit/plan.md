# Plan: Streamlit Staff App

- Spec: specs/04-streamlit/spec.md

## 1. Approach
Add one Streamlit module that renders a chat page and a staff panel. The module keeps a `Store` and guarded agent in Streamlit session state, streams agent updates to show tool names, and pauses on human-in-the-loop refund interrupts. Pure helpers handle update collection, interrupt extraction, and approval payloads so they can be tested without a running server.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/04-streamlit/spec.md` | New | Defines the interface scope and acceptance criteria. |
| `specs/04-streamlit/plan.md` | New | Records architecture and test plan. |
| `specs/04-streamlit/tasks.md` | New | Orders tests before implementation. |
| `copilot/streamlit_app.py` | New | Streamlit chat, approval, and staff panel. |
| `tests/test_streamlit_app.py` | New | Tests pure UI helpers and approval payloads. |
| `pyproject.toml`, `uv.lock` | Changed | Adds Streamlit. |
| `README.md` | Changed | Documents the app, tests, guardrails, and eval scores. |
| `copilot/agent.py`, `copilot/guardrails.py`, `copilot/store.py`, `copilot/logs.py`, `evals/` | Unchanged | Business rules and evidence stay untouched. |

## 3. Data
Streamlit session state holds `store`, `agent`, `thread_id`, `messages`, and `pending_approval`. Messages are display records `{role, content}`. Pending approval stores the refund action requests. The staff panel reads `Store.list_tickets`, `Store.list_refunds`, `summarize_logs`, and recent JSONL records.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `consume_updates(updates)` | Agent update stream | Final text, interrupt, tool names | UI3; never uses streamed reply text as the final answer before checks complete. |
| `pending_requests(interrupts)` | Interrupt tuple | Refund action requests | UI4; handles missing or malformed values safely. |
| `approval_decisions(requests, decision, reason)` | Requests, decision, reason | HITL resume payload | UI4; one decision per request; reject carries the reason. |
| `recent_records(path, limit)` | Log path, count | Latest valid JSON records | UI5; skips malformed lines. |
| `render()` / `main()` | Streamlit runtime | Browser page | UI1–UI7. |

## 5. Screens
- Sidebar: new chat, thread ID, model status without secrets.
- Chat: message history, chat input, tool progress container, final assistant reply.
- Pending approval: refund details, approve/reject choice, required reason, submit.
- Staff panel: summary metrics, tickets table, refunds table, recent log records.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_UI3a_consume_updates_collects_tools_and_final_reply` | UI3-a | `tests/test_streamlit_app.py` |
| `test_UI4a_pending_requests_extracts_refund_actions` | UI4-a | `tests/test_streamlit_app.py` |
| `test_UI4b_approval_payloads_approve_and_reject_with_reason` | UI4-a, UI4-b | `tests/test_streamlit_app.py` |
| `test_UI5a_recent_records_skips_malformed_lines` | UI5-a | `tests/test_streamlit_app.py` |
| `test_UI6a_no_secret_values_are_rendered_by_helpers` | UI6-a | `tests/test_streamlit_app.py` |

## 7. Risks
- Streamlit reruns scripts often; the agent, store, and pending approval must live in session state.
- The interrupt shape must match the installed LangChain version already tested in Feature 3.
- Streamlit may have its own dependency requirements; `uv lock --check` and the full suite must stay green.
- The UI must not expose `.env` values or add a model construction outside `copilot/config.py`.