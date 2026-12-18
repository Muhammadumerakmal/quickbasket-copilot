# Plan: FastAPI Backend

- Spec: specs/07-backend-api/spec.md

## 1. Approach
Add `copilot/api.py` as a thin HTTP layer over the existing `build_agent`, `PersistentStore`, `Database`, `staff_service`, and `logs` modules. The app factory accepts an injected model/model factory, database, checkpointer, and log path so tests need no network. Each thread gets one cached agent context backed by the shared SQLite checkpointer.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/api.py` | New | FastAPI app factory, schemas, auth dependency, rate limits, routes, safe errors, security headers. |
| `copilot/database.py` | Changed | Adds thread ownership, refund lookup, and PII-safe storage. |
| `tests/test_api.py` | New | Fake-model API tests for chat, guardrails, approvals, authorization, filters, rate limits, and safe failures. |
| `pyproject.toml`, `uv.lock` | Changed | Adds `fastapi`, `uvicorn`, and dev `httpx`. |
| `README.md` | Changed | Documents API endpoints, auth, and how to run it. |

## 3. Endpoints
| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/health` | No | Liveness |
| POST | `/auth/login` | No | Issue staff bearer token |
| POST | `/auth/logout` | Staff | Invalidate token |
| POST | `/chat` | Optional | Guarded chat; returns reply or approval request |
| GET | `/approvals/{thread_id}` | Staff | Pending refund for a thread |
| POST | `/approve` | Staff | Approve/reject and resume the same thread |
| GET | `/tickets`, `/tickets/{id}` | Staff | Ticket list and detail |
| PATCH | `/tickets/{id}` | Staff | Validated status update with audit |
| GET | `/refunds`, `/refunds/{id}` | Staff | Issued refund list and detail |
| GET | `/refund-decisions` | Staff | Audited approve/reject decisions, including rejections |
| GET | `/logs/summary` | Staff | Privacy-safe log counters |
| GET | `/dashboard` | Staff | Persisted stats plus log counters |
| GET | `/threads/{id}/messages` | Staff | Masked stored chat |
| GET | `/audit` | Staff | Recent staff audit records |

## 4. Security decisions
- Staff tokens come from `POST /auth/login` using `STAFF_USERNAME` and `STAFF_PASSWORD_HASH`; no default account exists.
- Bearer or `X-Staff-Token` headers are accepted. Tokens are never logged.
- Thread owners prevent another staff session from approving or reading a thread.
- `/chat` accepts an optional staff token. Unauthenticated chat is allowed for a public support widget but cannot approve refunds.
- Rate limits are stored in SQLite and fail closed if storage errors.
- Global exception handling returns generic errors and logs only safe markers.
- Security headers and optional CORS (via `CORS_ORIGINS`) are applied.

## 5. Test plan
- `test_api_health_needs_no_auth`
- `test_api_chat_returns_reply_and_persists_logs`
- `test_api_chat_blocks_jailbreak_before_the_model`
- `test_api_chat_validates_thread_id`
- `test_api_chat_model_configuration_failure_is_safe`
- `test_api_refund_approval_flow_executes_and_records`
- `test_api_refund_approval_requires_authentication`
- `test_api_refund_approval_requires_a_reason`
- `test_api_refund_approval_rejects_another_staff_session`
- `test_api_refund_rejection_does_not_pay`
- `test_api_malformed_pending_approval_is_refused`
- `test_api_tickets_search_filters_and_status_updates`
- `test_api_thread_messages_are_masked_and_owner_scoped`
- `test_api_rate_limit_refuses_extra_chat_requests`
- `test_api_login_rejects_bad_credentials`
- `test_api_login_fails_closed_without_configuration`
- `test_api_staff_reads_require_authentication`

## 6. Risks
- SQLite checkpointing is single-instance; multi-instance deployment needs a managed database.
- A failed resume after an approval decision is logged; the pending approval stays available for retry.
- Unauthenticated chat is intentionally open for customer-facing use; staff data and money actions remain protected.
