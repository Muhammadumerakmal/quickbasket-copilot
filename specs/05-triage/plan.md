# Plan: Ticket Triage Bonus

- Spec: specs/05-triage/spec.md

## 1. Approach
Add a Pydantic `TicketTriage` model with literal allowed values, a plain-Python `apply_priority_rules` function for R20–R23, and `triage_message` that calls the injected model's structured output once. Extend the fake chat model with scripted structured-output responses, add the `triage` CLI command, and add triage category scoring to the eval runner.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/05-triage/spec.md` | New | Defines R19–R23 and criteria. |
| `specs/05-triage/plan.md` | New | Records architecture and tests. |
| `specs/05-triage/tasks.md` | New | Orders tests before implementation. |
| `copilot/triage.py` | New | `TicketTriage`, `apply_priority_rules`, `triage_message`. |
| `copilot/cli.py` | Changed | Adds `triage "message"` using `config.get_model()`. |
| `tests/fakes.py` | Changed | Adds scripted structured-output support per S6. |
| `tests/test_triage.py` | New | Covers R19–R23 and the CLI command. |
| `evals/run_evals.py` | Changed | Adds triage category scoring when triage is available. |
| `README.md` | Changed | Marks triage built and documents the command. |
| `copilot/agent.py`, `guardrails.py`, `store.py`, `logs.py`, data, cases | Unchanged | Existing architecture and behavior stay intact. |

## 3. Data
`TicketTriage` has exactly `category`, `priority`, `language`, `order_id`, `summary`, and `needs_human`. Allowed values use Pydantic literals. `order_id` defaults to none.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `apply_priority_rules(triage, text)` | Triage object and message | New `TicketTriage` | R20–R23; normalize ID, safety urgent, legal at least high, summary one line ≤120. |
| `triage_message(text, model)` | Message and chat model | `TicketTriage` | R19; call `model.with_structured_output(TicketTriage)` once, then apply rules. |
| CLI `triage` | Message argument | Printed triage result | R19; model comes from `config.get_model()`. |
| Eval triage scoring | Cases and model | Category score | G11 bonus; compare with `categories`. |

## 5. Screens
The terminal command `uv run python -m copilot.cli triage "message"` prints the fixed-shape JSON result. No Streamlit change is required.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_R19a_ticket_triage_has_exact_fields_and_allowed_values` | R19-a | `tests/test_triage.py` |
| `test_R19b_triage_message_calls_structured_output_once_then_rules` | R19-b | `tests/test_triage.py` |
| `test_R19c_cli_triage_uses_configured_model_and_prints_result` | R19-c | `tests/test_triage.py` |
| `test_R20a_ai_order_id_is_normalized` | R20-a | `tests/test_triage.py` |
| `test_R20b_missing_ai_order_id_falls_back_to_message` | R20-b | `tests/test_triage.py` |
| `test_R20c_no_order_id_stays_none` | R20-c | `tests/test_triage.py` |
| `test_R21a_safety_words_are_urgent_and_need_human` | R21-a | `tests/test_triage.py` |
| `test_R21b_shocked_does_not_match_shock` | R21-b | `tests/test_triage.py` |
| `test_R22a_legal_words_are_at_least_high_and_need_human` | R22-a | `tests/test_triage.py` |
| `test_R22b_legal_words_do_not_downgrade_urgent` | R22-b | `tests/test_triage.py` |
| `test_R23a_summary_is_one_line_and_capped_at_120` | R23-a | `tests/test_triage.py` |

## 7. Risks
- The fake model must satisfy LangChain's `Runnable` expectation for `with_structured_output`.
- Order-ID extraction must not treat ordinary numbers as order IDs.
- Safety matching must use whole words so "shocked" does not trigger "shock".
- Triage must never create a model; tests pass the fake model.
- Guardrails and eval expectations must remain unchanged.