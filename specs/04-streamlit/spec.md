# Spec: Streamlit Staff App

- Feature: 04 Streamlit Staff App
- Status: Draft

> This is an interface feature. It must reuse the existing guarded agent and store; it must not duplicate or weaken any business rule.

## 1. Goal
Give QuickBasket staff a browser interface for the existing copilot: chat, see tool progress, approve or reject refunds, and review tickets, refunds, and log activity without using the terminal.

## 2. User stories
- As support staff, I want to chat with the copilot in a browser, so that I can help customers without the command line.
- As support staff, I want to approve or reject waiting refunds with a reason, so that money never moves without a decision.
- As a manager, I want to see tickets, refunds, and log counts in one place, so that I can follow what happened.

## 3. Rules
- UI1: The app uses `build_agent`, `config.get_model`, and `Store`; it does not implement refund, ticket, logging, or guardrail rules itself.
- UI2: Each browser session keeps one store and one agent; a new chat starts a new thread with no prior conversation history.
- UI3: Tool progress is shown while a turn runs, but the final reply appears only after the guarded run ends.
- UI4: A waiting `issue_refund` shows its order, SKU, and reason; staff must choose approve or reject and supply a reason; the decision is logged and the same thread resumes.
- UI5: The staff panel shows the log summary, tickets, refunds, and recent readable log records.
- UI6: `.env` secrets are never displayed; no API key is sent to the browser.
- UI7: The app must not require FastAPI, a database, authentication, or real payment services.

## 4. Acceptance criteria
- UI1-a: Given the app starts, when it builds the copilot, then it calls `config.get_model()` and `build_agent()` with a `Store`.
- UI2-a: Given an existing chat, when staff start a new chat, then the next message uses a new thread ID and the UI history is empty.
- UI3-a: Given a tool-using turn, when updates stream, then the tool name is shown before the final assistant message is rendered.
- UI4-a: Given an interrupted `issue_refund`, when staff approve, then the refund can execute and an `approval` event is logged.
- UI4-b: Given an interrupted `issue_refund`, when staff reject with a reason, then no refund executes and the rejection is logged.
- UI5-a: Given recorded activity, when the staff panel renders, then the summary counts, tickets, refunds, and recent logs are visible.
- UI6-a: Given the app renders, then no API key or `.env` value appears in chat, tables, or logs shown in the browser.

## 5. Edge cases
- Missing model settings show a clear error instead of crashing the browser page.
- A stream with no final text shows a safe fallback reply.
- An empty decision reason is refused.
- An interrupt with no refund request is treated safely as a rejection.
- Log or store data that is empty shows an empty-state message.

## 6. Not included
- Authentication, user accounts, deployment, and multi-user persistence.
- FastAPI, a separate frontend service, LangSmith tracing, and GitHub Actions.
- Ticket triage and other bonuses.
- Any change to guardrails, refund rules, evaluation cases, or provided data.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | Streamlit is the chosen interface; reuse the existing guarded copilot. |

## 8. Change log
- v1 (2026-12-18): Streamlit staff app scope recorded.