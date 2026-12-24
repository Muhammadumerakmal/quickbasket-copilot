# Spec: Python 3.13 and uv project setup

- Feature: Project setup
- Status: Done

> This setup covers technical requirements S1 to S7 only. It does not implement a client feature.

## 1. Goal
Prepare a reproducible Python 3.13 project foundation so developers can install the required dependencies, configure the model locally, and run setup checks without contacting Gemini.

## 2. User stories
- As a developer, I want to install the same locked dependencies with uv, so that the project behaves consistently on another laptop.
- As a developer, I want a configured model factory and a network-free fake model, so that setup and future agent tests can run safely.

## 3. Rules
- S1: Use Python 3.13 and uv with LangChain 1.7 or newer in the 1.x series, LangGraph, the Gemini integration, python-dotenv, and pytest.
- S2: Put the importable code package at `copilot/`; preserve the required project folders and names.
- S3: Load local settings from `.env`; keep `.env` private and provide only placeholders in `.env.example`.
- S4: Provide `get_model()` and `store_today()` in `copilot/config.py`. Construct the configured Gemini chat model with retries and a request rate limiter, without setting temperature; report missing required settings clearly.
- S5: Running `python -m copilot.config` performs one real model call and prints the reply. Automated tests must not run this live check.
- S6: Provide a scripted fake chat model that records received message lists, returns text or tool calls, supports `bind_tools`, and makes no network calls.
- S7: Provide at least three setup tests: data record counts, a fake model tool call through `create_agent`, and environment-based settings.

## 4. Acceptance criteria
- S1-a: Given Python 3.13, when uv syncs the project, then `pyproject.toml` and `uv.lock` specify the required runtime and development dependencies.
- S2-a: Given the project tree, when imports and setup tests run, then application code is under `copilot/` and tests are under `tests/` using the required names.
- S3-a: Given a local `.env`, when configuration loads, then settings come from it; `.env` stays untracked and `.env.example` contains no credential value.
- S4-a: Given valid environment settings, when `get_model()` is called, then it configures Gemini with retries and a limiter derived from `REQUESTS_PER_MINUTE`, and no temperature override.
- S4-b: Given a missing API key or model name, when `get_model()` is called, then it raises a clear configuration error.
- S4-c: Given a `STORE_TODAY` value, when `store_today()` is called, then it returns that value as text.
- S5-a: Given valid credentials, when the config module is run directly, then it makes one model call and prints the reply; tests never invoke that live call.
- S5-b: Given a missing API key, missing or invalid model name, or invalid request limit, when the config module runs its chat smoke check, then it exits with status 1 and writes one actionable line to stderr without a traceback.
- S6-a: Given scripted fake responses, when a LangChain agent binds and calls a tool, then the fake supplies the scripted tool call and records the messages it received without network access.
- S7-a: Given the provided fictional data, when setup tests run, then they confirm 25 orders and 20 products.
- S7-b: Given the fake model and a test tool, when the setup agent test runs, then the tool is called and the scripted final answer is returned.
- S7-c: Given monkeypatched environment settings, when configuration functions are called, then they use those values without contacting Gemini.

## 5. Edge cases
- Missing or blank `GOOGLE_API_KEY` and `MODEL` values produce clear errors.
- Invalid or missing `REQUESTS_PER_MINUTE` is reported as a configuration error rather than silently disabling rate limiting.
- Tests must remain independent of `.env`, the Gemini API, and network access.

## 6. Not included
- Store, order, product, refund, ticket, agent, CLI, logging, guardrail, evaluation, or triage features.
- Changes to provided files under `data/`.
- GitHub Actions workflow S8.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| None | No clarification needed for setup requirements S1–S7. |

## 8. Change log
- v1 (2026-12-17): setup scope recorded from TECH-REQUIREMENTS.md S1–S7.
