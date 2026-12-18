# Tasks: Feature 1 — Store Tools & Privacy

- Plan: specs/01-store-tools/plan.md

> Work on one task at a time. Write each task's tests before its implementation. Do not start implementation until this plan is approved.

- [x] 1 (R1–R6): Add order, product, and PII acceptance tests | Files: `tests/test_store.py` | Done when: tests cover normalization, exact order/item shape, unknown orders, phone/note masking, all R5 labels/preservation, name/SKU search, empty query, and five-result limit.
- [x] 2 (R1–R6): Implement masking and read-only store lookups | Files: `copilot/safety.py`, `copilot/store.py` | Done when: tests from task 1 pass and all outputs match TECH-REQUIREMENTS.md contracts.
- [x] 3 (R7–R14): Add refund eligibility and issue tests | Files: `tests/test_store.py` | Done when: tests cover delivery status, SKU/reason normalization, all 24 R10 pairs, day boundaries, amount, duplicate line, revalidation, and IDs.
- [x] 4 (R7–R14): Implement refund checking and issuance | Files: `copilot/store.py` | Done when: task 3 tests pass; no refused attempt consumes an ID and each issued line is revalidated.
- [x] 5 (R15–R18): Add ticket and per-store isolation tests | Files: `tests/test_store.py` | Done when: tests cover summary bounds, optional order, category/priority enums, ticket IDs, and isolated empty state.
- [x] 6 (R15–R18): Implement tickets, run full suite, and update this checklist/spec status | Files: `copilot/store.py`, `tests/test_store.py`, `specs/01-store-tools/spec.md`, `specs/01-store-tools/tasks.md` | Done when: all Feature 1 and setup tests pass, `git diff --check` passes, no data/dependency changes exist, and this feature is ready to commit.
