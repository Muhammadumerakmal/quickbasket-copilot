# Plan: Production Support Platform

- Spec: specs/06-production-ui/spec.md

## 1. Approach
Add a stdlib SQLite repository, a persistent Store subclass, staff authentication, a server-side staff service, and a redesigned Streamlit console. Keep the existing agent, middleware, store rules, logging, and eval behavior unchanged. Use `langgraph-checkpoint-sqlite` so approvals resume after refresh/restart. All UI actions call service functions that validate authentication, inputs, limits, and persisted state before touching the agent or store.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/database.py` | New | SQLite schema/repository: sessions, tickets, refunds, messages, pending approvals, audit, rate limits, counters. |
| `copilot/persistent_store.py` | New | `Store` subclass that allocates persisted ticket/refund IDs and prevents duplicate refunds across sessions. |
| `copilot/auth.py` | New | PBKDF2 password hashing, environment-backed staff authentication, hash generator. |
| `copilot/staff_service.py` | New | Server-side approval validation, audit logging, ticket status updates, dashboard statistics. |
| `copilot/streamlit_app.py` | Rewritten | Login, professional chat, approvals, dashboard, tickets, refunds, audit, search/filter, CSS. |
| `.streamlit/config.toml` | New | Light professional theme and typography. |
| `.env.example` | Changed | Adds staff-credential and database settings with no real secrets. |
| `.gitignore` | Changed | Ignores the local SQLite directory and WAL files. |
| `requirements.txt`, `pyproject.toml`, `uv.lock` | Changed | Adds `langgraph-checkpoint-sqlite`. |
| `tests/test_auth.py` | New | Hash/verify/login configuration and authorization boundaries. |
| `tests/test_database.py` | New | Persistence, IDs, filters, stats, audit, pending approvals, rate limits, session isolation. |
| `tests/test_persistent_store.py` | New | Persisted tickets/refunds and cross-session duplicate prevention. |
| `tests/test_staff_service.py` | New | Invalid approvals, unauthorized actors, status updates, audit, dashboard accuracy. |
| `tests/test_streamlit_app.py` | Changed | Adds production helper and malformed-output tests; retains existing UI tests. |
| `tests/test_streamlit_pages.py` | New | AppTest login, all-page navigation, authenticated chat, and persisted-message verification with a fake model. |
| `tests/test_guardrails.py`, `test_store.py`, `test_agent.py`, `test_logs.py` | Unchanged | Existing Feature 1–4 regressions. |
| `copilot/agent.py`, `guardrails.py`, `safety.py`, `store.py`, `logs.py` | Unchanged | Guardrails, rules, and logging remain authoritative. |

## 3. Data
- `sessions(token, username, current_thread, created_at)`
- `tickets(ticket_id, session_id, summary, category, priority, order_id, status, created_at)`
- `refunds(refund_id, session_id, order_id, sku, reason, amount, decision, actor, created_at)`, unique `(order_id, sku)`
- `chat_messages(id, session_id, role, content, created_at)`
- `pending_approvals(session_id, thread_id, requests, created_at)`
- `audit(id, created_at, actor, action, target, details)`
- `rate_events(id, bucket, created_at)`
- `counters(name, value)` for `T-####` and `RF-####`

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `Database.initialize` | Database path | Ready schema | DATA1; idempotent. |
| `Database.next_id` | `T` or `RF` | Formatted ID | SEC5; atomic counter. |
| `Database.list_tickets/refunds` | Search and filters | Real records | UI7–UI9. |
| `Database.allow_rate` | Bucket, limit, window | Bool | SEC6; fail closed. |
| `PersistentStore.create_ticket/issue_refund` | Same as Store | Safe result | SEC5, DATA1; persisted IDs. |
| `hash_password/verify_password/authenticate` | Password/credentials | Hash/bool | SEC11. |
| `validate_refund_decision` | Actor, decision, reason, requests | Normalized values or error | SEC4. |
| `record_refund_decision` | Database, actor, session, requests, decision, reason | Audit + log | SEC13. |
| `update_ticket_status` | Database, actor, ticket, status | Updated ticket/audit | UI7, SEC13. |
| `dashboard_snapshot` | Database, log path | Real counts | UI6, UI12. |
| Streamlit `main` | Streamlit runtime | Login/console UI | UI1–UI11, SEC10. |

## 5. Screens
- Login: branded panel, labeled username/password fields, clear error state.
- Chat: navigation sidebar, session header, chat bubbles, tool status, approval card, new chat, logout.
- Dashboard: real metrics, recent activity, empty states.
- Tickets: search, category/priority/status filters, table, status update form.
- Refunds: search/decision filters, actual refund records and amounts.
- Audit: recent staff actions with actor/action/target/time.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_auth_password_hash_and_verify` | SEC11 | `tests/test_auth.py` |
| `test_auth_missing_credentials_denies_login` | SEC11-a | `tests/test_auth.py` |
| `test_session_token_rotation_for_different_user` | SEC10 | `tests/test_database.py` |
| `test_database_persists_tickets_and_filters` | UI7, UI9, DATA1 | `tests/test_database.py` |
| `test_database_persists_refunds_and_stats` | UI6, UI8, DATA1 | `tests/test_database.py` |
| `test_database_session_and_pending_isolation` | SEC10-b, SEC12 | `tests/test_database.py` |
| `test_database_rate_limit_with_injected_clock` | SEC6 | `tests/test_database.py` |
| `test_persistent_store_allocates_global_ids` | SEC5, DATA1 | `tests/test_persistent_store.py` |
| `test_persistent_store_prevents_cross_session_duplicate_refund` | SEC5 | `tests/test_persistent_store.py` |
| `test_staff_service_rejects_unauthenticated_or_invalid_approval` | SEC4 | `tests/test_staff_service.py` |
| `test_staff_service_records_audit_for_decisions` | SEC13 | `tests/test_staff_service.py` |
| `test_staff_service_ticket_status_validation_and_audit` | UI7, SEC13 | `tests/test_staff_service.py` |
| `test_dashboard_snapshot_matches_database` | UI6, UI12 | `tests/test_staff_service.py` |
| `test_streamlit_helpers_and_malformed_interrupts` | UI4, SEC12 | `tests/test_streamlit_app.py` |
| `test_authenticated_staff_console_pages_and_chat` | UI1–UI5, UI10, SEC10 | `tests/test_streamlit_pages.py` |

## 7. Risks
- SQLite is single-instance storage; Streamlit Cloud redeploys may reset it. This is documented and requires a managed database for production scale.
- SQLite connections in Streamlit need `check_same_thread=False` and repository locking.
- Persistent checkpointer setup must happen before the agent is built.
- All actions must remain server-side; hiding buttons is not authorization.
- Database failures must fail closed.
- Existing CLI and tests must remain green; the CLI may continue using in-memory Store, while the web app uses PersistentStore.
- Never log session tokens; use random thread IDs for logs.