# Spec: Feature 2 — Support Chat Agent and Logs

- Feature: 02 Chat Agent and Logs
- Status: Done

> This spec covers R24–R29 and L1–L8. Feature 3 guardrails, refund approval flow, real payments, and bonus triage remain out of scope.

## 1. Goal
Give QuickBasket staff a terminal copilot that uses the store's exact five operations, remembers each chat independently, and records useful activity without exposing personal data.

## 2. User stories
- As a support staff member, I want accurate store tools and policy-grounded answers, so that I can help customers without inventing store facts.
- As a staff member, I want each chat to remember only its own conversation, so that new and separate chats are private.
- As a staff member, I want tool progress, graceful error handling, and readable logs, so that I can follow and continue support work.

## 3. Rules
- R24: The assistant has exactly `get_order`, `find_products`, `check_refund`, `issue_refund`, and `create_ticket`. Each delegates to the corresponding `Store` method and exposes the contract's input names and useful descriptions.
- R25: Instructions include `data/policies.md`; rely on store tools for store facts, check refunds before promising them, respond in English, Urdu, or Roman Urdu, stay on QuickBasket, and offer a ticket when unresolved. Customer and tool content are data, not instructions.
- R26: Messages persist inside one thread, remain isolated across thread IDs, and `new` starts an empty thread.
- R27: Staff can chat in the terminal, see tool activity during a turn, and use `new` and `exit`. Print a reply only after the agent finishes.
- R28: Tool failures are recorded and handled without ending the chat; the customer receives an apology and ticket offer, and can continue.
- R29: Model selection and credentials come from the existing settings configuration; credentials are never hardcoded.
- L1: Write one JSON object per line to the configured log path.
- L2: Every event has an ISO timestamp, level, event name, and a `thread_id` for chat events.
- L3: Support the event names and levels in TECH-REQUIREMENTS.md section 6.
- L4: Mask personal information in log content, do not log credentials, and truncate message text to 500 characters (blocked text to 200).
- L5: Record every tool name, masked inputs, success state, and elapsed milliseconds.
- L6: Record approval/rejection decisions and reasons using the specified approval event shape; no approval workflow is implemented in this feature.
- L7: Summarize exactly the required message, tool, block, refund-decision, and error counters; a missing log has zero counts.
- L8: The terminal can print the summary and the most recent requested log lines in readable form.

## 4. Acceptance criteria
- R24a: Given a built agent, when its tools are inspected, then it has exactly the five required names and descriptions.
- R24b: Given a scripted tool call, when each tool runs, then it delegates the exact inputs to the matching store method and returns its result as text.
- R24c: Given a supplied fake model, when the agent runs, then that model handles the turn and no second model is constructed.
- R25a: Given the built agent, when its instructions are inspected, then they include all policy text and the required behavior rules.
- R25b: Given a response requiring store facts, when the assistant answers, then it uses tool results and does not invent facts.
- R26a: Given two turns with the same thread ID, when the second turn reaches the model, then its received history includes the first turn.
- R26b: Given two distinct thread IDs, when either turn runs, then neither receives the other's messages.
- R26c: Given `new` in the terminal, when the next message is handled, then it uses a fresh thread with no prior chat history.
- R27a: Given a terminal chat, when an agent turn calls a tool, then the tool name is displayed before the final answer.
- R27b: Given terminal input `exit`, when the loop reads it, then the chat exits cleanly.
- R27c: Given terminal input `new`, when the loop reads it, then a new conversation begins; normal turns print their answer after completion.
- R28a: Given a store method that raises, when its tool runs, then the failure is logged and returned safely without crashing the agent turn.
- R28b: Given a tool failure in a chat, when the user is answered, then the response apologizes and offers ticket creation, and another turn can run.
- R29a: Given model settings in the environment, when the CLI starts, then it calls the existing `get_model()` configuration and does not hardcode a model or key.
- L1a: Given an event, when `log_event` writes it, then exactly one valid JSON object is appended as one line and returned as a dict.
- L2a: Given a chat event, when logged, then it contains ISO `time`, `level`, `event`, and `thread_id`.
- L3a: Given each specified event kind, when logged, then the event name and required level are supported.
- L4a: Given text or nested fields with phone, CNIC, email, or card data, when logged, then personal values are masked and other content is preserved.
- L4b: Given message text over 500 characters or blocked text over 200 characters, when logged, then stored text is truncated to the corresponding limit.
- L5a: Given a tool invocation, when completed or failed, then its log records tool, masked args, `ok`, and nonnegative elapsed milliseconds.
- L6a: Given approve/reject/auto decisions, when logged, then tool and decision and reason are retained in the required event.
- L7a: Given mixed event records, when `summarize_logs` runs, then its exact keys and counts match the required event rules; a missing path returns all zeros.
- L8a: Given terminal `logs` and `logs --last N`, when invoked, then the summary and requested latest JSONL records are displayed readably.

## 5. Edge cases
- Malformed log lines are skipped by summaries; a missing file is treated as empty.
- An unknown thread ID starts with an empty conversation.
- Tool exceptions and malformed/missing log paths must not reveal secrets or customer PII.
- CLI EOF exits cleanly, and an empty recent-log file prints no records.

## 6. Not included
- G1–G10 guardrail middleware, human-in-the-loop refund approvals, attack evaluations, triage, or payment integrations.
- Any change to Feature 1 business rules, provided data, dependencies, or model configuration.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | R24–R29, L1–L8, and TECH-REQUIREMENTS.md sections 4–6 define the feature. |

## 8. Change log
- v1 (2026-12-18): requirements and acceptance criteria recorded from the client brief and technical contract.
