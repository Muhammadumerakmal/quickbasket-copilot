# Tasks: Python 3.13 and uv project setup

- Plan: specs/setup/plan.md

> Tests are written before implementation. Tick tasks only after their checks pass.

- [x] 1 (S1–S3): Create uv project metadata, Python pin, and package/test folders; verify existing example settings and ignore rules | Files: `pyproject.toml`, `uv.lock`, `.python-version`, `copilot/__init__.py`, `tests/__init__.py`, `.env.example`, `.gitignore` | Done when: Python 3.13 and required dependencies are declared/locked; `.env` remains ignored and untracked.
- [x] 2 (S7): Write setup tests before implementation | Files: `tests/test_setup.py` | Done when: tests specify data counts, fake tool calling, and environment configuration without Gemini.
- [x] 3 (S4–S6): Implement model configuration and scripted fake | Files: `copilot/config.py`, `tests/fakes.py` | Done when: model settings include retry/rate limit/no temperature, direct module entry point makes one real call, and fake works with `create_agent`.
- [x] 4 (S1–S7): Install/resolve dependencies and run setup checks | Files: `uv.lock`, `specs/setup/tasks.md`, `specs/setup/spec.md` | Done when: `uv sync`, `uv run pytest`, and `git diff --check` pass; S1–S7 are checked and the spec is marked Done.
- [x] 5 (S5-b): Add a subprocess regression test, then fix the chat smoke check | Files: `tests/test_setup.py`, `copilot/config.py` | Verified: all five invalid-settings cases exit with one actionable stderr line and status 1, and all 339 Python tests pass.
