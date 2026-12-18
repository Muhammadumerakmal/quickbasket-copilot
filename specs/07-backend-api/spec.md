# Spec: FastAPI Backend (Bonus 3)

- Feature: 07 Backend API
- Status: Done

> This bonus exposes the existing guarded copilot over HTTP. It reuses the agent, middleware, store rules, logging, persistent repository, and staff services. It does not duplicate business rules.

## 1. Goal
Give a browser frontend or other client a documented HTTP API for chat, staff refund approval, tickets, refund status, and log summaries while preserving every guardrail, session boundary, and audit rule.

## 2. User stories
- As a support frontend, I want to send a customer message to a thread and receive either a guarded reply or a pending refund approval.
- As authenticated staff, I want to approve or reject a waiting refund with a reason and manage tickets.
- As a security owner, I want unauthenticated callers blocked from staff data and actions, per-caller rate limits, and safe error responses.

## 3. Rules
- API1: `GET /health` returns liveness information and requires no authentication or model key.
- API2: `POST /chat` accepts `thread_id` and `message`, runs the existing guarded `build_agent`, and returns either a reply or the refund waiting for approval.
- API3: All G1–G9 guardrails, PII masking, tool limits, and log events work through `/chat` exactly as in the CLI and Streamlit app.
- API4: Each `thread_id` has its own store and agent context. Convincing thread IDs may not be taken over by another authenticated staff session.
- API5: `POST /approve` accepts `thread_id`, `decision` (`approve`/`reject`), and a required `reason`, validates them server-side, logs/audits the decision, and resumes the same thread with `Command(resume=...)`.
- API6: Staff endpoints require an opaque session token from `POST /auth/login`; missing or invalid tokens get HTTP 401. Missing server credentials fail closed with HTTP 503.
- API7: `GET /tickets`, `GET /tickets/{id}`, `PATCH /tickets/{id}`, `GET /refunds`, `GET /refunds/{id}`, `GET /refund-decisions`, `GET /logs/summary`, `GET /dashboard`, `GET /audit`, and `GET /threads/{id}/messages` return real persisted/logged data only. `/refunds` lists issued transactions; `/refund-decisions` includes audited rejections.
- API8: Request bodies and query parameters are validated with Pydantic/FastAPI; invalid input gets HTTP 422, missing resources 404, authorization failures 403, conflicts 409, and rate limits 429.
- API9: Internal exceptions return safe messages with no traceback, API key, prompt, or raw PII.
- API10: Chat, approval, ticket, and login actions have server-side per-caller rolling rate limits.
- API11: API documentation is available through FastAPI's `/docs` and `/openapi.json`.
- API12: Tests use `TestClient`, fake models, temporary SQLite databases, and in-memory checkpointers; they never need a real key or network.

## 4. Acceptance criteria
- API1-a: Given the API is running, when `/health` is called without a token, then it returns 200 with the service name.
- API2-a: Given a scripted fake reply, when `/chat` is called, then the reply is returned and `message_in`/`message_out` are logged and stored masked.
- API3-a: Given a jailbreak message, when `/chat` is called, then the fake model receives no call and the exact G3 reply is returned.
- API4-a: Given two different thread IDs, then their agent/store contexts and stored messages are isolated.
- API5-a: Given a pending refund, when authenticated staff approve, then the refund executes, is persisted, and is audited.
- API5-b: Given a pending refund, when staff reject, then no refund executes.
- API5-c: Given a blank reason or malformed pending request, then approval is refused and no refund is created.
- API6-a: Given no token, when staff read or action endpoints are called, then HTTP 401 is returned.
- API6-b: Given no configured credentials, when login is attempted, then HTTP 503 is returned and no default login exists.
- API6-c: Given another staff member's thread, when approval is attempted, then HTTP 403 is returned.
- API7-a: Given a stored ticket, then listing, searching, filtering, and status changes return real records.
- API8-a: Given an invalid thread ID or invalid status, then HTTP 422 is returned.
- API9-a: Given a model configuration failure, then HTTP 503 is returned without the underlying secret or stack trace.
- API10-a: Given repeated chat calls over the limit, then HTTP 429 with `Retry-After` is returned.
- API11-a: Given `/openapi.json`, then it lists the documented routes.
- API12-a: Given the automated test suite, then no real model or API key is used.

## 5. Edge cases
- Empty or oversized messages still pass through the agent guardrail, not a client-side rule, so the exact G3 reply and log event match chat.
- A malformed interrupt never authorizes money.
- A restarted process can resume a pending approval when a persistent SQLite checkpointer is configured.
- Staff tokens are opaque, stored only in the local database, never logged, and invalidated on logout.
- CORS is disabled unless `CORS_ORIGINS` is explicitly configured.

## 6. Not included
- A separate browser SPA (Bonus 4) and customer accounts.
- Real payments, SMS, or WhatsApp.
- Multi-instance databases or paid infrastructure.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| API authentication | Not specified in the brief; implemented as environment-backed staff login with opaque bearer tokens and fail-closed defaults. |

## 8. Change log
- v1 (2026-12-18): backend API scope, authorization, and test plan recorded.
