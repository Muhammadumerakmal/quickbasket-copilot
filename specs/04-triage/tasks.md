# Tasks: Ticket Triage Bonus

- Plan: specs/04-triage/plan.md

- [x] 1 (R19–R23): Write triage acceptance tests | Files: `tests/test_triage.py` | Done when: every criterion has a fake-model test and the tests fail because triage code is absent.
- [x] 2 (S6): Add scripted structured-output support to the fake model | Files: `tests/fakes.py` | Done when: the fake model returns scripted `TicketTriage` objects without network and existing tests stay green.
- [x] 3 (R19–R23): Implement the triage model and rules | Files: `copilot/triage.py` | Done when: exact fields, order-ID normalization, safety/legal priority rules, and summary limits pass.
- [x] 4 (R19): Add the triage CLI command | Files: `copilot/cli.py` | Done when: `uv run python -m copilot.cli triage "message"` prints the structured result using `config.get_model()`.
- [x] 5 (G11 bonus): Add the triage eval score | Files: `evals/run_evals.py` | Done when: cases are scored by accepted triage category when triage is available, without changing cases or expectations. The runner is updated; `evals/results.md` still needs a real rerun to record the score.
- [x] 6 (R19–R23): Run regressions and finish the feature | Files: `README.md`, `specs/04-triage/spec.md`, `specs/04-triage/tasks.md` | Done when: all tests pass, lock and diff checks pass, and the spec status is Done.
- [x] 7 (R19, R19-c): Harden invalid output and CLI failures | Files: `copilot/triage.py`, `copilot/cli.py`, `tests/test_triage.py` | Done when: malformed structured output returns a safe `other`/`needs_human` result, and missing model configuration exits with a clear message and no traceback.
- [x] 8 (Assignment path): Rename the spec folder to `specs/04-triage/` | Files: `specs/04-triage/`, `specs/05-streamlit/` | Done when: the assignment's expected path exists and no existing spec work is lost.
- [x] 9 (G11 bonus): Run the real triage evaluation once quota allows | Files: `evals/results.md` | Done when: the actual triage category score is recorded from a real model run. Latest clean run: triage 12/12 (target ≥9/12).