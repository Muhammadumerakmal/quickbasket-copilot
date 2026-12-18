# Plan: GitHub Actions CI

- Spec: specs/09-ci/spec.md

## 1. Approach
Add `.github/workflows/ci.yml` with one Ubuntu job that installs uv and Python 3.13, runs `uv lock --check`, `uv sync --locked`, `uv run pytest -q`, and `uv run python -m compileall -q copilot evals tests`. Set `LANGSMITH_TRACING=false` and use read-only repository permissions.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `.github/workflows/ci.yml` | New | Push/PR test workflow with no secrets. |

## 3. Verification
- Run the same commands locally before pushing.
- Confirm no `.env` values are referenced by the workflow.

## 4. Risks
- A future dependency change without a matching `uv.lock` update will fail `uv lock --check`; that is intentional.
