# Plan: Optional LangSmith Tracing

- Spec: specs/08-tracing/spec.md

## 1. Approach
Add `copilot/tracing.py` with `tracing_enabled`, `configure_tracing`, `trace_metadata`, and `safe_trace_input`. `config.get_model()` calls `configure_tracing()` before creating the model, so enabling tracing is environment-driven and disabling it is a no-op. No LangSmith client is constructed by tests.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/tracing.py` | New | Reads tracing settings and safely configures project metadata. |
| `copilot/config.py` | Changed | Calls `configure_tracing()` before building the model. |
| `copilot/triage.py` | Changed | Masks PII before the structured-output model call. |
| `.env.example` | Changed | Documents `LANGSMITH_TRACING`, `LANGSMITH_API_KEY`, and `LANGSMITH_PROJECT`. |
| `tests/test_tracing.py`, `tests/test_triage.py` | Changed | Covers disabled mode, missing key, project default, secret non-exposure, and triage masking. |

## 3. Verification
1. Run `uv run pytest -q tests/test_tracing.py tests/test_triage.py` with no LangSmith variables.
2. Optionally set `LANGSMITH_TRACING=true` and a personal key in `.env`, then run a chat and a blocked attack and inspect the LangSmith project.

## 4. Risks
- LangSmith stores traces online; use fictional data only.
- Traces include model messages after middleware masking; never disable the PII middleware when tracing is on.
