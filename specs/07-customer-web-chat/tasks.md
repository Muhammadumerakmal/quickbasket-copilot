# Tasks: Feature 7 — Customer Web Chat

- Plan: specs/07-customer-web-chat/plan.md

- [x] 1 (W1, W2, W3, W4, W5, W6, W7, W8): Write the specification with acceptance criteria and the implementation plan | Files: `specs/07-customer-web-chat/spec.md`, `specs/07-customer-web-chat/plan.md` | Done when: every W1–W8 rule maps to acceptance criteria and tests.
- [x] 2 (W1, W2, W3, W4, W5, W6, W7, W8, Error): Add frontend static checks and Node behavior tests before implementation | Files: `tests/test_web_chat_frontend.py`, `web/tests/web-chat.test.mjs`, `web/scripts/check-page.mjs`, `web/package.json` | Done when: tests exist for login, failure messages, disabled Send and typing, sources, ticket display, staff replies, handover, new chat, logout, 401/429/server errors, security, and responsive markup.
- [x] 3 (W1–W8, Error): Add FastAPI integration tests for the four frontend endpoints with fakes | Files: `tests/test_web_chat_api.py` | Done when: tests cover login success/failure/lockout, chat reply/sources, handover ticket, tickets list with staff reply, logout invalidation, 401, and 429 using `TestClient` and no real model.
- [x] 4 (W1, W2, W3, W4, W6, W7, W8, Error): Implement the customer web chat page | Files: `web/index.html` | Done when: login, chat, sources, ticket card, tickets view, talk to a person, new chat, logout, session token handling, safe errors, and responsive layout work against the backend endpoints.
- [x] 5 (W1–W8, Error): Run frontend build check, frontend Node tests, web/API integration tests, and full regression suite | Files: `web/`, `tests/` | Done when: all frontend checks/tests, backend tests, and `uv run pytest -q` pass.
- [x] 6 (W8): Verify no unrelated files are changed and review git status | Files: `git status` | Done when: only Feature 7 spec, web, and test files are touched by this work.
