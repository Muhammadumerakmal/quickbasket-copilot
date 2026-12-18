# Spec: LangSmith Tracing (Bonus 5)

- Feature: 08 Optional Tracing
- Status: Done

> Tracing is an optional observability feature. It must never be required for tests, local use, or CI.

## 1. Goal
Allow operators to turn on LangSmith traces with environment variables while keeping keys out of code and keeping customer PII out of model traces.

## 2. Rules
- TR1: Tracing is disabled by default and can be enabled with `LANGSMITH_TRACING=true`.
- TR2: `LANGSMITH_API_KEY` comes only from the environment; no key is hardcoded or returned by application code.
- TR3: Enabling tracing without `LANGSMITH_API_KEY` fails with a clear configuration error.
- TR4: `LANGSMITH_PROJECT` defaults to `quickbasket-copilot` and can be overridden.
- TR5: Ordinary tests, CI, CLI runs, and the Streamlit app work unchanged with tracing disabled.
- TR6: PII masking stays active: agent middleware masks model input/output, and triage masks its structured-output input before calling the model.
- TR7: Trace metadata contains no credentials or customer text.

## 3. Acceptance criteria
- TR1-a: Given no tracing setting, `tracing_enabled()` is false and `configure_tracing()` returns `{"enabled": False, "project": None}`.
- TR2-a: Given a configured key, configuration output and trace metadata do not contain the key.
- TR3-a: Given tracing enabled without a key, a `ValueError` mentions `LANGSMITH_API_KEY`.
- TR4-a: Given tracing enabled without a project, the default project is set.
- TR5-a: Given the test suite, no LangSmith credentials or network access are required.
- TR6-a: Given a triage message containing a phone number, the structured model receives `[PHONE]` instead of the raw number.
- TR7-a: Given trace metadata, it contains only app, PII mode, and an optional opaque thread ID.

## 4. Setup
```text
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=your-key
LANGSMITH_PROJECT=quickbasket-copilot
```
Create a free LangSmith account, run one blocked attack and one refund chat, and verify the trace appears under the configured project. All store data is fictional; never use real customer data.

## 5. Not included
- Online trace screenshots (operator action requiring a personal account).
- Sending traces from automated tests or CI.

## 6. Change log
- v1 (2026-12-18): optional tracing scope and privacy rules recorded.
