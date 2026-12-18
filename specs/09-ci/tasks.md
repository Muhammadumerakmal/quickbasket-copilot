# Tasks: GitHub Actions CI

- Plan: specs/09-ci/plan.md

- [x] 1 (CI1–CI5): Add the GitHub Actions workflow | Files: `.github/workflows/ci.yml` | Done when: push and pull requests run lock validation, locked install, pytest, and compile checks without secrets.
- [x] 2 (CI3–CI5): Verify the same commands locally | Files: `pyproject.toml`, `uv.lock` | Done when: `uv lock --check`, `uv sync --locked`, and `uv run pytest -q` pass locally.
