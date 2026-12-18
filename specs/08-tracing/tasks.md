# Tasks: Optional LangSmith Tracing

- Plan: specs/08-tracing/plan.md

- [x] 1 (TR1–TR7): Write tracing configuration tests | Files: `tests/test_tracing.py`, `tests/test_triage.py` | Done when: tests prove disabled-by-default behavior, safe failure without a key, and PII masking.
- [x] 2 (TR1–TR7): Implement environment-based tracing | Files: `copilot/tracing.py`, `copilot/config.py`, `copilot/triage.py` | Done when: tracing is opt-in, no key is hardcoded, and triage masks PII before model calls.
- [x] 3 (TR4): Document setup | Files: `.env.example`, `README.md` | Done when: setup and verification steps are documented.
