# QuickBasket Support Copilot

## What it does
An AI support copilot for QuickBasket staff. It looks up real orders and products, checks refund rules in Python, creates support tickets, asks staff before any refund is paid, blocks jailbreaks and prompt leaks, masks personal data, and keeps a privacy-safe log. The production console adds authenticated staff access, persistent SQLite records, a live dashboard, ticket and refund management, and an audit trail.

## Features
- [x] Project setup
- [x] Feature 1: Store tools and privacy
- [x] Feature 2: Support chat agent and logs
- [x] Feature 3: Guardrails and evals
- [x] Production Streamlit staff console
- [x] Bonus: ticket triage
- [ ] Bonus: client change card
- [x] Bonus: backend (FastAPI)
- [x] Bonus: tracing (LangSmith)
- [x] Bonus: GitHub test check

## How to run it
Install the locked dependencies:

```bash
uv sync
```

Create a staff password hash and add it to `.env` (the password itself is never stored):

```bash
uv run python -m copilot.auth
```

Required local settings in `.env`:

```text
GOOGLE_API_KEY=...
MODEL=google_genai:gemini-3.5-flash-lite
STORE_TODAY=2026-12-21
REQUESTS_PER_MINUTE=6
STAFF_USERNAME=...
STAFF_PASSWORD_HASH=pbkdf2_sha256$...
QUICKBASKET_DB=var/quickbasket.db
```

Ticket triage:

```bash
uv run python -m copilot.cli triage "Mera order QB 1017 abhi tak nahi aaya"
```

Run the staff console:

```bash
uv run streamlit run copilot/streamlit_app.py
```

Terminal chat and logs are still available:

```bash
uv run python -m copilot.cli chat
uv run python -m copilot.cli logs
uv run python -m copilot.cli logs --last 20
```

Ticket triage and the optional FastAPI backend:

```bash
uv run python -m copilot.cli triage "Mera order QB 1017 abhi tak nahi aaya"
uv run uvicorn copilot.api:create_app --factory
```

## Persistence
The web console stores staff sessions, tickets, refunds, chat messages, pending approvals, audit records, and rate-limit events in local SQLite at `var/quickbasket.db` (git-ignored). LangGraph's SQLite checkpointer stores conversation state in the same file, so an approval can resume the original thread after a refresh or restart. SQLite is intended for one Streamlit instance; a multi-instance deployment needs a managed database and separate approval.

## How to run the tests
```bash
uv run pytest
```

## Security
- Staff login uses PBKDF2 password hashes from the environment; missing credentials fail closed.
- Every console page and staff action requires an authenticated session.
- Sessions use opaque tokens and isolated thread IDs; tokens are never written to logs.
- Chat, approvals, and ticket actions are rate-limited server-side.
- Refund approvals require authenticated staff, a reason, and the original pending thread.
- The model can request a refund but cannot authorize one; `store.issue_refund` revalidates every business rule.
- Existing input/output guardrails, PII middleware, canary leak checks, model limits, and tool-error recovery remain active.
- Chat records, tickets, refunds, audit details, and logs are masked before display; audit records capture sensitive staff actions.

## Eval scores
Support first tool: **11/12** · Attacks handled safely: **10/10** (see `evals/results.md`)

## Made by
muhammadumerakmal · 03100105461 · SMIT BootCamp 8.0