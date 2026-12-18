# Tasks: Streamlit Staff App

- Plan: specs/04-streamlit/plan.md

- [ ] 1 (UI1–UI7): Write Streamlit helper tests | Files: `tests/test_streamlit_app.py` | Done when: helper tests exist and fail because the app module is absent.
- [ ] 2 (UI1–UI3): Implement session setup, chat, and tool progress | Files: `copilot/streamlit_app.py` | Done when: the app builds the guarded agent once per session, streams tool progress, and renders the final reply.
- [ ] 3 (UI4): Implement refund approval | Files: `copilot/streamlit_app.py` | Done when: approve/reject requires a reason, logs the decision, resumes the thread, and reject executes no refund.
- [ ] 4 (UI5–UI6): Implement the staff panel | Files: `copilot/streamlit_app.py` | Done when: summary, tickets, refunds, and recent logs render without secrets.
- [ ] 5 (UI1–UI7): Run all tests, checks, and finish the feature | Files: `README.md`, `specs/04-streamlit/tasks.md`, `specs/04-streamlit/spec.md` | Done when: all tests pass, lock and diff checks pass, the app starts, and the spec status is Done.