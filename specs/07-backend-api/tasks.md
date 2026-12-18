# Tasks: FastAPI Backend

- Plan: specs/07-backend-api/plan.md

- [x] 1 (API1–API12): Write fake-model API tests first | Files: `tests/test_api.py` | Done when: the tests cover health, chat, guardrails, approvals, auth, filters, rate limits, and safe failures without a real key.
- [x] 2 (API2–API6): Implement the app factory, auth dependency, thread isolation, and routes | Files: `copilot/api.py` | Done when: chat, approval, ticket, refund, log, dashboard, audit, and message endpoints work through the existing services.
- [x] 3 (DATA1, SEC13): Add thread ownership and PII-safe repository storage | Files: `copilot/database.py` | Done when: thread ownership is enforced and stored records never expose raw PII or secrets.
- [x] 4 (API8–API11): Add validation, safe errors, rate limits, documentation, and security headers | Files: `copilot/api.py` | Done when: invalid requests get 422, failures return safe messages, and `/docs` is available.
- [x] 5 (API12): Add dependencies and run the full regression suite | Files: `pyproject.toml`, `uv.lock`, `README.md` | Done when: `uv lock --check` and `uv run pytest -q` pass.
