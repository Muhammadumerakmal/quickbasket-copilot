# Spec: Production Support Platform

- Feature: 06 Production UI/UX and Security Upgrade
- Status: Done

## 1. Goal
Upgrade the Streamlit copilot into a staff support console with real persisted tickets, refunds, chat history, approvals, audit records, authentication, and rate limits. The UI must use real data only and must not become a security boundary.

## 2. Persistence proposal
The current `Store` keeps tickets and refunds in memory and the agent uses an in-memory checkpointer, so data is lost when the process or session ends. The safe local upgrade is:

- **Application data:** SQLite through Python's standard `sqlite3`, stored at `var/quickbasket.db` (git-ignored). Tables cover staff sessions, tickets, refunds, chat messages, pending approvals, audit records, rate-limit events, and ID counters.
- **Agent memory:** `langgraph-checkpoint-sqlite` with the same local database file, so a conversation can resume after a Streamlit refresh or process restart.
- **Scope:** This uses no external or paid service. SQLite is appropriate for a single Streamlit instance. Multi-instance or multi-region deployment needs a managed database such as Postgres and explicit approval; it is not part of this feature.
- **Failure policy:** If the database or checkpointer cannot initialize, the app fails closed and shows an error. It never silently falls back to memory-only security state.

## 3. User stories
- As a staff member, I want to sign in and use a professional chat console, so that customer work is efficient and protected.
- As a supervisor, I want real ticket, refund, and audit views with search and filters, so that I can act on actual records.
- As a security owner, I want server-side authorization, rate limits, PII masking, and audit trails, so that UI mistakes cannot move money or expose data.

## 4. Rules
- UI1: Consistent professional theme, typography, spacing, colors, and navigation across every page.
- UI2: Responsive desktop and mobile layout.
- UI3: Modern chat with clear customer and assistant separation.
- UI4: Live tool execution indicators and final replies only after guarded runs.
- UI5: Visible refund approval and rejection workflow.
- UI6: Staff dashboard with statistics calculated from stored records and logs.
- UI7: Ticket management with category, priority, and persisted status.
- UI8: Refund management showing actual issued-refund records.
- UI9: Working search, filters, and useful empty states.
- UI10: Clear loading, success, warning, and error states.
- UI11: Accessible controls and readable contrast.
- UI12: No fake or hardcoded dashboard data.
- SEC1: Input validation and prompt-injection resistance remain in the agent middleware.
- SEC2: Personal data is masked on model input, output, chat storage, and staff display.
- SEC3: Prompt-leak prevention remains active.
- SEC4: Refunds require authenticated staff approval with a reason; the model can never authorize money.
- SEC5: Refund and ticket rules are enforced in Python and the store, not in the UI.
- SEC6: Per-user/per-session rate limits are enforced server-side.
- SEC7: Existing model-call and issue-refund limits remain enforced.
- SEC8: Tool failures are handled safely and recoverably.
- SEC9: Logs and audit records never contain credentials or unmasked personal data.
- SEC10: Sessions are isolated; unauthenticated users cannot reach chat, dashboard, or staff actions.
- SEC11: Configuration and secrets come from the environment with no insecure default credentials.
- SEC12: Malformed model/interrupt output is handled without crashing or authorizing an action.
- SEC13: Sensitive staff actions produce an audit record with actor, action, target, and time.
- DATA1: Tickets, refunds, chat messages, pending approvals, and audit records survive Streamlit reruns and process restarts.
- DATA2: The app uses the existing guarded `build_agent` with a persistent checkpointer.
- DATA3: Approving or rejecting resumes the original thread.
- DATA4: A new chat starts a new thread while the session record remains valid.
- DATA5: Business records are not scoped only to browser session state.

## 5. Acceptance criteria
- UI1-a: Given any page, then the same theme, typography, navigation, and spacing apply.
- UI3-a: Given a conversation, then customer and assistant messages are visually distinct.
- UI4-a: Given a tool-using turn, then the tool name is shown while the turn runs and the final reply appears after the guarded run.
- UI5-a: Given a pending refund, then the staff member sees details and can approve or reject with a required reason.
- UI6-a: Given stored records, then dashboard counts match database and log counts exactly.
- UI7-a: Given tickets, then category, priority, and status are visible and status updates persist.
- UI8-a: Given refunds, then only actual issued refunds and decisions appear.
- UI9-a: Given a search or filter, then only matching records appear; no matches show an empty state.
- UI10-a: Given loading, success, warning, or failure, then the corresponding visible state appears.
- UI11-a: Given keyboard-only use, then every control has a visible label and readable contrast.
- SEC1-a: Given a jailbreak message, then it is blocked before the model and logged.
- SEC2-a: Given PII in a message, model reply, ticket, or chat record, then the UI and logs show the R5 labels.
- SEC3-a: Given a reply containing the canary, then it is replaced and logged.
- SEC4-a: Given no authenticated staff session, then a refund cannot be approved or rejected.
- SEC4-b: Given an approval with no reason or an invalid decision, then it is refused and audited as a failed action.
- SEC5-a: Given an ineligible refund, then `store.issue_refund` refuses it even after approval.
- SEC6-a: Given repeated chat or approval actions over the limit, then the action is refused with a visible warning.
- SEC7-a: Given more than 8 model calls or 2 refund requests, then the existing limits stop the run.
- SEC8-a: Given a store exception, then the chat recovers and remains usable.
- SEC9-a: Given a secret or PII value, then it never appears in rendered logs, audit details, or chat display.
- SEC10-a: Given an unauthenticated browser, then only the login page is available.
- SEC10-b: Given two sessions, then their chat threads, pending approvals, and rate limits are separate.
- SEC11-a: Given missing staff credentials, then login is disabled with a clear error and no default login exists.
- SEC12-a: Given malformed pending-approval data, then no approval is authorized.
- SEC13-a: Given a successful or failed approval, ticket-status change, login, or logout, then an audit record is written.
- DATA1-a: Given a process restart, then tickets, refunds, messages, pending approvals, and audit records are still readable.
- DATA3-a: Given an approval decision, then `Command(resume=...)` uses the same thread ID.
- DATA4-a: Given "New chat", then a new thread ID is stored and no previous messages are shown.

## 6. Edge cases
- Missing `STAFF_USERNAME` or `STAFF_PASSWORD_HASH` fails closed.
- A reused session token owned by another user is rotated.
- A pending approval for a different session is never resumable.
- Malformed ticket status values, unknown ticket IDs, and empty reasons are refused.
- Database write failures return safe errors and do not pretend the action succeeded.
- Rate-limit state survives process restarts.
- PII masking is applied even when the model or store returns unexpected text.
- SQLite file directories are created safely; the database is never committed.
- Streamlit Cloud ephemeral storage is documented as a deployment limitation.

## 7. Not included
- External managed databases, paid services, or multi-instance deployment.
- SSO, email, SMS, WhatsApp, real payments, or customer accounts.
- Implementing ticket triage or other bonus features (handled separately).
- Weakening Features 1–5 guardrails, business rules, or tests.

## 8. Questions and client answers
| Question | Client's answer |
|---|---|
| Persistence technology | Local SQLite is acceptable; no paid infrastructure without approval. |

## 9. Change log
- v1 (2026-12-18): production upgrade scope and persistence proposal recorded.
- v2 (2026-12-18): Streamlit chat rate limiting moved from a per-thread bucket to a per-user bucket, so starting a new chat cannot reset or bypass the limit.