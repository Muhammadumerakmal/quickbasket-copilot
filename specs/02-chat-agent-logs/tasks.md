# Tasks: Feature 2 — Support Chat Agent and Logs

- Plan: specs/02-chat-agent-logs/plan.md

> Tests are written before implementation. Complete each step in order. Feature 3 and bonus triage are out of scope.

- [x] 1 (R24–R29, L1–L8): Write Feature 2 acceptance tests | Files: `tests/test_agent.py`, `tests/test_logs.py` | Done when: every acceptance criterion has a fake-model or temporary-file test and the tests fail because Feature 2 modules are absent.
- [x] 2 (L1–L7): Implement JSONL logging and summary | Files: `copilot/logs.py` | Done when: `tests/test_logs.py` logging tests pass with exact required keys, PII masking, truncation, and event counts.
- [x] 3 (R24–R26): Implement agent, five tools, policy prompt, and thread memory | Files: `copilot/agent.py` | Done when: tool contracts, injected model, policy, and per-thread memory tests pass.
- [x] 4 (R28): Add safe tool failure reporting and recovery | Files: `copilot/agent.py`, `tests/test_agent.py` | Done when: failing store methods are logged, do not crash a turn, and recovery is testable on the same thread.
- [x] 5 (R27–R29, L8): Implement terminal chat, progress, and log commands | Files: `copilot/cli.py`, `tests/test_agent.py`, `tests/test_logs.py` | Done when: terminal interaction tests pass for tool progress, delayed replies, `new`, `exit`, model factory, summary, and recent lines.
- [x] 6 (R24–R29, L1–L8): Run all regressions and finish the feature review | Files: `specs/02-chat-agent-logs/spec.md`, `specs/02-chat-agent-logs/tasks.md` | Done when: every acceptance test and regression passes; lock, diff, and secret checks pass; spec status is Done.
