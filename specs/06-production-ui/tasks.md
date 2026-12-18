# Tasks: Production Support Platform

- Plan: specs/06-production-ui/plan.md

- [ ] 1 (SEC4, SEC6, SEC10, SEC11, SEC13, DATA1): Write security, persistence, and service tests | Files: `tests/test_auth.py`, `tests/test_database.py`, `tests/test_persistent_store.py`, `tests/test_staff_service.py` | Done when: tests exist and fail because the production modules are absent.
- [ ] 2 (SEC11): Implement authentication and credential hashing | Files: `copilot/auth.py`, `.env.example` | Done when: missing credentials fail closed and valid/invalid logins behave correctly.
- [ ] 3 (DATA1, SEC6, SEC10, SEC13): Implement the SQLite repository | Files: `copilot/database.py`, `.gitignore` | Done when: sessions, tickets, refunds, messages, pending approvals, audit, rate limits, and counters persist and pass tests.
- [ ] 4 (SEC5, DATA1): Implement the persistent Store | Files: `copilot/persistent_store.py` | Done when: global ticket/refund IDs persist and duplicate refunds are blocked across sessions.
- [ ] 5 (SEC4, SEC13, UI6, UI7): Implement server-side staff service | Files: `copilot/staff_service.py` | Done when: approvals, status changes, audit, and dashboard stats are validated and tested.
- [ ] 6 (UI1–UI12, SEC10–SEC12, DATA2–DATA4): Redesign Streamlit console | Files: `copilot/streamlit_app.py`, `.streamlit/config.toml` | Done when: login, chat, approvals, dashboard, tickets, refunds, audit, filters, states, and persistence work.
- [ ] 7 (DATA2): Add persistent LangGraph checkpointer | Files: `copilot/streamlit_app.py`, `pyproject.toml`, `uv.lock`, `requirements.txt` | Done when: the same thread can resume after a refresh and setup failure fails closed.
- [ ] 8 (UI1–UI12, SEC1–SEC13): Run regressions, security checks, and finish the feature | Files: `README.md`, `specs/06-production-ui/spec.md`, `specs/06-production-ui/tasks.md` | Done when: all tests pass, lock and diff checks pass, the app starts, secrets remain untracked, and the spec status is Checked.