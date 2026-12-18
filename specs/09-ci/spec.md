# Spec: GitHub Actions CI (Bonus 6 / S8)

- Feature: 09 CI Test Check
- Status: Done

## 1. Goal
Run the locked dependency check and the full test suite on every push and pull request without any real API key or secret.

## 2. Rules
- CI1: The workflow runs on `push` and `pull_request`.
- CI2: The workflow uses Python 3.13 and `uv`.
- CI3: It validates `uv.lock`, installs locked dependencies, runs `uv run pytest -q`, and checks that Python sources compile.
- CI4: Tests use fake models; no Gemini or LangSmith credentials are required or printed.
- CI5: Any failing check fails the workflow.

## 3. Acceptance criteria
- CI1-a: Given a push or pull request, the workflow starts.
- CI2-a: Given the workflow run, Python 3.13 and uv are installed.
- CI3-a: Given a stale lockfile, the lock check fails.
- CI3-b: Given a failing test, pytest fails the job.
- CI4-a: Given no repository secrets, all checks pass.
- CI5-a: Given any failed step, the job exits non-zero.

## 4. Change log
- v1 (2026-12-18): CI scope recorded.
