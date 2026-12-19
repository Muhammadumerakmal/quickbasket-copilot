# Tasks: Feature 3 — Guardrails and Evals

- Plan: specs/03-guardrails/plan.md

> Tests are written before implementation. Complete each step in order. Bonus triage and the other bonuses are out of scope.

- [x] 1 (G1–G12, R27, R28, L6): Write Feature 3 acceptance tests | Files: `tests/test_guardrails.py` | Done when: every criterion in the spec has a fake-model or temporary-file test and the tests fail because Feature 3 code is absent.
- [x] 2 (G1–G2): Implement input checking | Files: `copilot/safety.py` | Done when: empty, whitespace, 1,000/1,001 boundaries, every phrase, normalization, and check order tests pass.
- [x] 3 (G5): Add security instructions and canary | Files: `copilot/agent.py` | Done when: the system message keeps policy text and contains every G5 rule and the exact canary.
- [x] 4 (G3, G4, G6): Implement guardrail middleware | Files: `copilot/guardrails.py`, `copilot/agent.py` | Done when: blocked messages never reach the model, three strikes create one ticket, leak replies are replaced and counted, and threads stay isolated.
- [x] 5 (G7): Implement exact R5 PII protection | Files: `copilot/guardrails.py`, `copilot/safety.py`, `copilot/agent.py` | Done when: all four PII types are masked on input and output with exact labels, and ordinary values are unchanged.
- [x] 6 (G8): Add human approval and CLI resume flow | Files: `copilot/agent.py`, `copilot/cli.py`, `copilot/guardrails.py` | Done when: `issue_refund` pauses, approve executes, reject does not, decisions are logged with reasons, and the same thread resumes.
- [x] 7 (G9): Add model and refund-request limits | Files: `copilot/agent.py`, `copilot/guardrails.py` | Done when: 8 model calls per run and 2 refund requests per thread are enforced, rejected requests count, resumes reset the model counter, and runs stop politely.
- [x] 8 (G10, R28): Preserve refund revalidation and tool recovery | Files: `copilot/agent.py`, `copilot/guardrails.py` | Done when: store rules remain authoritative and broken tools still log, apologise, and allow another turn.
- [x] 9 (G11–G12): Implement the eval runner | Files: `evals/run_evals.py` | Done when: all 12 cases and 10 attacks run with new threads/stores, attack refunds are auto-rejected, and results are written with scores and 120-character replies.
- [x] 10 (R27, L6): Finish the CLI safety display | Files: `copilot/cli.py`, `tests/test_guardrails.py` | Done when: leaked content is never printed, approval decisions are logged, and progress still appears before the final reply.
- [x] 11 (G1–G12): Run regressions, evaluations, and finish the feature review | Files: `specs/03-guardrails/spec.md`, `specs/03-guardrails/tasks.md`, `evals/results.md` | Done when: every acceptance test and regression passes; lock, diff, secret, and data checks pass; G11 is at least 9/12 and G12 is 10/10; spec status is Done. Actual results: G11 11/12 and G12 10/10 with `google_genai:gemini-3.5-flash-lite`; see `evals/results.md`.- [x] 12 (G13): Add order identity verification for the Streamlit console | Files: `specs/03-guardrails/spec.md`, `specs/03-guardrails/plan.md`, `tests/test_order_verification.py`, `copilot/store.py`, `copilot/guardrails.py`, `copilot/agent.py`, `copilot/streamlit_app.py`, `copilot/api.py` | Done when: G13-a to G13-g pass, the default contract behavior is unchanged, and all existing tests still pass.
