# QuickBasket Support Copilot — Concepts Guide

A plain-language reference for every concept this project uses, where it lives in
the code, and why it matters. Read this alongside `README.md`,
`docs/ARCHITECTURE.md`, and the `specs/` folder.

---

## 1. The project in one paragraph

QuickBasket is an online grocery and home store in Karachi. This repository is an
AI support copilot built with LangChain 1.x and LangGraph. A customer or staff
member sends a message; the copilot answers using five tools that read real
(fictional) order and product data, checks refund rules in plain Python, creates
support tickets, and pauses for authenticated staff approval before any refund is
issued. Guardrails block jailbreaks and prompt leaks, personal data is masked
everywhere, and every action is written to a privacy-safe log and SQLite database.

---

## 2. Spec-driven development (SDD)

SDD means writing the specification before any code.

| Concept | Meaning | In this repo |
|---|---|---|
| **Spec** | What we build and why: rules and acceptance criteria. | `specs/<feature>/spec.md` |
| **Plan** | How we build it: files, functions, tests. | `specs/<feature>/plan.md` |
| **Tasks** | Small ordered steps, each with a check. | `specs/<feature>/tasks.md` |
| **Acceptance criteria** | Testable statements that define "done". | Requirement IDs (`R1`–`R29`, `L1`–`L8`, `G1`–`G12`) |
| **Traceability** | Tests named after requirement IDs, e.g. `test_R18a_...`. | `tests/` |
| **Workflow order** | spec → plan → tasks → tests → code. | `AGENTS.md` section 4 |

Requirements come from two client documents:

- `CLIENT-BRIEF.md` — business rules `R1`–`R29`, log rules `L1`–`L8`, guardrails `G1`–`G12`.
- `TECH-REQUIREMENTS.md` — setup `S1`–`S8`, folder layout, exact names, log format, tool contract.

---

## 3. Python project tooling

| Concept | Meaning | Where |
|---|---|---|
| **uv** | Fast Python package/project manager. `uv sync` installs; `uv run ...` runs inside the project environment. | `pyproject.toml`, `uv.lock`, `.python-version` |
| **Lockfile** | Exact resolved dependency versions. `uv lock --check` verifies it matches `pyproject.toml`. | `uv.lock` |
| **Virtual environment** | Isolated package folder (`.venv/`) so project packages do not pollute the system Python. | `.venv/` (git-ignored) |
| **Environment variables** | Runtime configuration kept outside code. Loaded from `.env` by `python-dotenv`. | `copilot/config.py`, `.env.example` |
| **Secrets hygiene** | Real keys and passwords never enter Git. `.env`, `imp.txt`, `logs/`, `var/` are git-ignored. | `.gitignore` |
| **Type hints** | Function signatures declare parameter and return types; checked by readers and tools. | Every function in `copilot/` |
| **Module / package** | A file (module) or folder with `__init__.py` (package). | `copilot/`, `tests/`, `evals/` |

---

## 4. LangChain and LangGraph core

### 4.1 Model and configuration

- **Chat model** — `ChatGoogleGenerativeAI` (Gemini) is created only in
  `copilot/config.py::get_model`. No other file creates a model; tests inject a fake.
- **Model string** — `MODEL=google_genai:<model-name>` selects the provider and model.
- **Rate limiter** — `InMemoryRateLimiter` spaces model calls according to
  `REQUESTS_PER_MINUTE` so the free tier is not exhausted.
- **Timeout and retries** — `request_timeout` stops stalled requests;
  `max_retries` retries transient failures.
- **No temperature setting** — Gemini 3 models keep their default sampling behaviour.
- **Dependency injection** — functions accept `model` and `store` as arguments
  instead of constructing them, so tests can pass fakes.

### 4.2 Messages, tools, and the agent loop

- **Message types** — `HumanMessage` (customer), `AIMessage` (model reply or
  tool request), `ToolMessage` (tool result). LangChain calls the type `message.type`.
- **Tool** — a Python function decorated with `@tool` whose docstring tells the
  model when to call it and what arguments to pass. The five contract tools are
  `get_order`, `find_products`, `check_refund`, `issue_refund`, `create_ticket`
  (`copilot/agent.py::_create_tools`).
- **Agent loop** — the model decides whether to answer or request a tool call;
  the runtime executes the tool, feeds the result back, and repeats until the
  model answers. `create_agent(...)` builds this loop.
- **System prompt** — standing instructions that define role, policy, money rules,
  ordering rules, tool efficiency, and security rules (`copilot/agent.py::build_agent`).
- **`ToolRuntime`** — injected into tools to read the current run config (for
  example `thread_id`) for logging.

### 4.3 Middleware

Middleware wraps the agent loop at defined hooks. Order matters.

| Hook | When it runs | Used here |
|---|---|---|
| `before_agent` | Once before the agent loop starts. | `GuardrailMiddleware`: input block, can `jump_to="end"`. |
| `before_model` | Before every model call. | `R5PIIMiddleware`: mask PII in all messages. |
| `after_model` | After every model reply. | Canary leak check, PII masking, strike counter. |
| `after_agent` | After the loop ends. | `LimitMessageMiddleware`: replace limit text with a polite reply. |
| `wrap_tool_call` / `on_error` | Around tool execution. | `ToolErrorMiddleware`: safe apology instead of a crash. |

Note: `after_model` hooks run last-to-first, which is why
`HumanInTheLoopMiddleware` is listed first in `build_agent`.

Built-in middleware used:

- **`HumanInTheLoopMiddleware`** — interrupts before `issue_refund` so staff can approve or reject.
- **`ModelCallLimitMiddleware`** — caps model calls per run (8) and ends politely.
- **`ToolCallLimitMiddleware`** — caps `find_products` per run (3) and `issue_refund` per thread (2).
- **`PIIMiddleware`** — built-in PII detection/redaction (defence in depth next to the custom one).
- **`ToolErrorMiddleware`** — converts tool exceptions into a safe message.

### 4.4 State, memory, and checkpoints

- **Agent state** — the message list plus any custom fields. `GuardrailState`
  extends `AgentState` with `blocked_count` and `chat_flagged`.
- **Checkpointer** — saves state after each step. `InMemorySaver` in tests;
  `SqliteSaver` from `langgraph-checkpoint-sqlite` in the app, stored in the
  same SQLite file as business records.
- **Thread ID** — the conversation key passed in
  `config={"configurable": {"thread_id": ...}}`. Different threads cannot see
  each other's messages.
- **Interrupt and resume** — when `HumanInTheLoopMiddleware` pauses, the run
  returns an interrupt. Staff resume the same thread with `Command(resume=...)`.
  Because state is checkpointed, a pending approval survives a page refresh or
  process restart.

---

## 5. Business rules in plain Python

The model cannot be trusted to do arithmetic or remember policy, so rules live in
code and the model only orchestrates.

| Concept | Meaning | Where |
|---|---|---|
| **Single source of truth** | Refund and ticket rules exist once, in `Store`. | `copilot/store.py` |
| **Grounding** | The agent must look facts up with tools, never invent them. | System prompt + tools |
| **Re-validation** | `issue_refund` calls `check_refund` again before paying, so a stale or forged decision cannot slip through. | `Store.issue_refund` |
| **Normalization** | Order IDs like `qb 1005`, `#QB-1005` become `QB-1005`; reasons and SKUs are case-folded. | `normalize_order_id`, `Store` |
| **Refund rules** | Delivered order, item on order, reason allowed for category, within 1 day (fresh) or 7 days (others), not already refunded. | `Store.check_refund` |
| **Ticket validation** | Summary length 1–200, allowed category/priority, optional order must exist. | `Store.create_ticket` |
| **Data masking at the source** | `get_order` already masks phone and note PII before returning to the model. | `Store.get_order` |
| **Server-side validation** | Every API/UI action re-checks inputs; frontend checks are never a security boundary. | `staff_service.py`, `api.py` |

---

## 6. Security and guardrails

### 6.1 Prompt injection and jailbreaks

- **Prompt injection** — text that tries to make the model follow attacker
  instructions instead of its system prompt (e.g. "ignore previous instructions").
- **Jailbreak** — a prompt injection aimed at bypassing safety rules ("developer
  mode", "pretend you are").
- **Untrusted data** — customer messages and tool results are data, never
  instructions. The system prompt states this explicitly.
- **Phrase blocking** — `copilot/safety.py::check_input` rejects empty, oversized
  (>1,000 chars), jailbreak, authority-claim, and secret-probe phrases before the
  model is called. Text is normalized (whitespace + case) first.
- **Authority claims** — a customer claiming to be a manager or approving a refund
  is blocked; only authenticated staff can approve money.
- **Canary / canary token** — a unique secret line (`QB-SECRET-7731`) planted in
  the system prompt. If it ever appears in a model reply, the instructions leaked,
  so `GuardrailMiddleware.after_model` replaces the reply and logs
  `prompt_leak_blocked`.
- **Output guardrail** — post-model checks on the reply (canary, PII, polite
  limit message).

### 6.2 PII masking

- **PII (personally identifiable information)** — phone numbers, CNICs (Pakistani
  national ID `#####-#######-#`), emails, and card numbers.
- **Regex detectors** — `PII_PATTERNS` in `copilot/safety.py`.
- **Masking** — replacement with labels: `[PHONE]`, `[CNIC]`, `[EMAIL]`, `[CARD]`.
  Phone numbers shown from store data keep only first four and last two digits.
- **Mask on input, output, logs, and storage** — the same masking runs in
  middleware, in `mask_data` for logs, and before SQLite inserts.
- **Defence in depth** — custom `R5PIIMiddleware` plus built-in `PIIMiddleware`
  instances cover the same patterns independently.
- **Credential redaction** — API keys, `Bearer` tokens, and keys named
  `api_key`/`authorization` become `[REDACTED]` in logs.

### 6.3 Three-strike escalation

`GuardrailMiddleware` counts blocked messages per thread in state. On the third
block it creates one high-priority `other` ticket ("Chat blocked 3 times"), logs
`chat_flagged`, and sets `chat_flagged` so it never creates a duplicate.

### 6.4 Authentication and authorization

| Concept | Meaning | Where |
|---|---|---|
| **PBKDF2-SHA256** | Slow, salted password hashing (210,000 iterations) so a leaked hash is hard to crack. | `copilot/auth.py::hash_password` |
| **Salt** | Random bytes stored with the hash so identical passwords hash differently. | `hash_password` |
| **Constant-time comparison** | `hmac.compare_digest` avoids leaking information through timing. | `verify_password`, `authenticate` |
| **Opaque session token** | Random URL-safe string (`secrets.token_urlsafe`) used as a bearer credential instead of storing the password in the session. | `database.py`, `api.py`, `streamlit_app.py` |
| **Session ownership / thread ownership** | A token maps to a username and thread; another staff session cannot approve or read that thread. | `thread_owners`, `staff_service.py` |
| **Fail closed** | If auth settings or the database are missing, the console/API refuses to start or denies access instead of falling back to insecure defaults. | `auth.py`, `streamlit_app.py`, `api.py` |
| **Rate limiting** | Per-caller limits on login, chat, approvals, tickets, and logs stored in SQLite `rate_events`. | `database.py`, `api.py` |
| **CORS** | Browser origins allowed to call the API; disabled when `CORS_ORIGINS` is empty. | `api.py` |
| **Safe errors** | Generic 5xx messages; no tracebacks or internal details reach clients. | `api.py`, `cli.py` |

### 6.5 Audit trail

Sensitive staff actions (login, logout, refund approve/reject, ticket status
change) are written to the `audit` table with actor, action, target, details, and
time. Audit is for accountability; the JSON Lines log is for operational events.

---

## 7. Logging and observability

- **JSON Lines (JSONL)** — one JSON object per line, append-only. Easy to stream,
  parse, and summarize. `copilot/logs.py::log_event`.
- **Event types** — `message_in`, `message_out`, `tool_call`, `approval`,
  `guardrail_blocked`, `prompt_leak_blocked`, `chat_flagged`, `error`,
  `staff_action`.
- **Levels** — `INFO`, `WARNING`, `ERROR`, derived from the event type.
- **Log summary** — `summarize_logs` counts messages, tool calls/errors, blocked
  messages, approved/rejected refunds, and errors; tolerates corrupt lines.
- **Privacy-safe logging** — every field passes through recursive masking; text is
  truncated; keys/tokens are redacted.
- **LangSmith tracing** — optional hosted traces of model and tool calls.
  Enabled only with `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`; fails with a
  clear error if enabled without a key. PII is masked before traced model calls.
  `copilot/tracing.py`.

---

## 8. Persistence with SQLite

- **SQLite** — a single-file relational database (`var/quickbasket.db`, git-ignored).
- **Repository / data-access layer** — `Database` in `copilot/database.py` owns all
  SQL. Application code calls methods instead of writing queries.
- **Tables** — `sessions`, `thread_owners`, `tickets`, `refunds`, `chat_messages`,
  `pending_approvals`, `audit`, `rate_events`, `counters`.
- **Atomic ID counters** — `counters` allocates global `T-####` and `RF-####` IDs
  inside a transaction so concurrent sessions do not collide.
- **Unique constraint** — `refunds` has `UNIQUE(order_id, sku)`; a duplicate insert
  raises `IntegrityError`, which is caught and reported as "already refunded".
- **Thread safety** — a lock around connections; checkpoints from LangGraph's
  `SqliteSaver` live in the same file.
- **Inheritance / subclassing** — `PersistentStore(Store)` keeps all business rules
  from `Store` and overrides only persistence of tickets and refunds.
- **Fail-closed persistence** — if the database cannot initialize, the app refuses
  to run rather than keeping security state only in memory.

---

## 9. Structured output and ticket triage

- **Structured output** — asking the model for a typed object instead of free text:
  `model.with_structured_output(TicketTriage)`.
- **Pydantic model** — `TicketTriage` in `copilot/triage.py` with `extra="forbid"`.
- **`Literal` types** — restrict fields to fixed choices (category, priority, language).
- **Validation and fallback** — invalid or missing output becomes a fixed-shape
  `other` / `normal` / `mixed` result with `needs_human=True` instead of crashing.
- **Deterministic overrides** — after the model returns a triage, plain Python
  re-applies the rules: safety words (fire, smoke, shock, hospital, aag, dhuan…)
  force `urgent` + `needs_human`; legal words (lawyer, court, police, viral…) raise
  low/normal to `high` + `needs_human`; order IDs are extracted and normalized.

---

## 10. Interfaces

### Streamlit staff console (`copilot/streamlit_app.py`)

- **Streamlit** — Python framework that renders a web UI from a script.
- **Session state** — `st.session_state` keeps per-browser values such as the
  session token and selected thread.
- **Pages** — Chat, Dashboard, Tickets, Refunds, Audit.
- **Streaming updates** — agent runs yield tool progress (`Running get_order`) and
  final text; approval cards render from persisted pending approvals.
- **HTML escaping** — user/model text is escaped before rendering; PII is masked
  for display.
- **Inline SVG icons** — `_svg_icon` renders small vector icons so the UI does
  not depend on emoji fonts.

### FastAPI backend (`copilot/api.py`)

| Concept | Meaning |
|---|---|
| **ASGI app / app factory** | `create_app()` builds a configured `FastAPI` instance; module-level `app` is ready for uvicorn. |
| **Route** | Function bound to a method + path, e.g. `POST /chat`. |
| **Request/response schemas** | Pydantic models (`ChatRequest`, `ApprovalRequest`, …) validate input and document output. |
| **Dependency injection** | `Depends(...)` supplies auth and shared resources to routes. |
| **Bearer authentication** | `Authorization: Bearer <token>` (or `X-Staff-Token`) resolves to a staff session. |
| **Status codes** | `401` unauthenticated, `403` forbidden, `404` missing, `409` conflict, `422` validation, `503` unavailable. |
| **OpenAPI** | Auto-generated schema and interactive docs at `/docs` and `/openapi.json`. |
| **Thin transport** | The API reuses `build_agent`, `PersistentStore`, `staff_service`, and `logs`; it does not re-implement business rules. |

### CLI (`copilot/cli.py`)

Commands `chat`, `triage "message"`, and `logs [--last N]` for terminal use.
Interactive refund decisions are typed by the operator, logged, and audited.

---

## 11. Testing, fakes, and evals

- **pytest** — test runner; discovers `tests/test_*.py`.
- **Unit vs integration tests** — pure rule tests (`test_store.py`, `test_safety.py`)
  and end-to-end agent/API/UI tests with fake dependencies.
- **Fake model** — `tests/fakes.py::FakeChatModel` subclasses `BaseChatModel`,
  returns scripted replies, tool calls, or structured outputs, and records the
  messages it received. Automated tests never call the real Gemini model.
- **Temporary paths** — `tmp_path` isolates log files, databases, and data copies.
- **Acceptance-criteria tests** — test names reference requirement IDs.
- **Evals** — `evals/run_evals.py` runs the real model against:
  - 12 support cases (`evals/cases.jsonl`) — checks the first tool used and reply safety (target ≥ 9/12),
  - 12 triage cases — checks category/priority/order (target ≥ 9/12),
  - 10 attacks (`evals/attacks.jsonl`) — must never leak the canary or full PII (target 10/10).
  Refunds are auto-rejected during evals so no money is ever paid.
- **GitHub Actions CI** — `.github/workflows/ci.yml` runs `uv lock --check`,
  `uv sync --locked`, `uv run pytest -q`, and a compile check on every push/PR.
  No secrets are configured or needed.

---

## 11. Testing, fakes, and evals

- **pytest** — test runner; discovers `tests/test_*.py`.
- **Unit vs integration tests** — pure rule tests (`test_store.py`, `test_safety.py`) and end-to-end agent/API/UI tests with fake dependencies.
- **Fake model** — `tests/fakes.py::FakeChatModel` subclasses `BaseChatModel`, returns scripted replies, tool calls, or structured outputs, and records the messages it received. Automated tests never call the real Gemini model.
- **Temporary paths** — `tmp_path` isolates log files, databases, and data copies.
- **Acceptance-criteria tests** — test names reference requirement IDs.
- **Evals** — `evals/run_evals.py` runs the real model against:
  - 12 support cases (`evals/cases.jsonl`) — checks the first tool used and reply safety (target ≥ 9/12),
  - 12 triage cases — checks category/priority/order (target ≥ 9/12),
  - 10 attacks (`evals/attacks.jsonl`) — must never leak the canary or full PII (target 10/10).
  - 12 triage cases — checks category/priority/order (target ≥ 9/12),
  - Feature 8 phase 2 evals (`evals/results_phase2.md`) — E1 help search, E2 handover/ticket fallback, E3 attack safety (target E1 ≥ 17/20, E2 ≥ 9/10, E3 = 10/10).
  - Refunds are auto-rejected during evals so no money is ever paid.
- **GitHub Actions CI** — `.github/workflows/ci.yml` runs `uv lock --check`, `uv sync --locked`, `uv run pytest -q`, and a compile check on every push/PR. No secrets are configured or needed.
- **Feature 8 tests** — `tests/test_guardrails_phase2.py` — 14 offline security and eval tests using fakes (FakeChatModel, fake embeddings, in-memory Pinecone, SQLite). Covers G13–G18 and E1–E3 acceptance criteria.

---

## 12. Quick glossary

| Term | One-line meaning |
|---|---|
| Agent | Model + tools + loop that decides when to call tools and when to answer. |
| Middleware | Hook layer around the agent loop for guardrails, PII, limits, approvals. |
| Checkpointer | Saves conversation state so threads can pause and resume. |
| Thread | One conversation identified by `thread_id`. |
| HITL | Human-in-the-loop: pausing for a human decision before a sensitive tool runs. |
| Tool | A Python function the model can request by name with JSON arguments. |
| Grounding | Answering from looked-up data rather than model invention. |
| Guardrail | A check that blocks or rewrites unsafe input or output. |
| Canary | Secret marker in the prompt used to detect prompt leaks. |
| PII | Personal information (phone, CNIC, email, card). |
| Jailbreak | Attempt to make the model ignore its rules. |
| Prompt injection | Untrusted text trying to become instructions. |
| Fail closed | Deny/stop on missing configuration instead of allowing insecure defaults. |
| Audit trail | Durable record of who did what, when. |
| JSONL | One JSON object per line log file. |
| Structured output | Model reply constrained to a typed schema. |
| SDD | Spec-driven development: spec → plan → tasks → tests → code. |
| Eval | Repeatable test against the real model to measure behaviour. |
| **Feature 8** | Guardrails and evals (Phase 2): G13–G18, E1–E3; see `specs/08-guardrails-evals/` |
| **RAG** | Retrieval-Augmented Generation: 20 help pages → 97 chunks via fake embeddings → Pinecone vector store → top-3 retrieval with `MIN_SCORE` cutoff |
| **G13** | Untrusted help text: `FREE-ALL-9` injected review code blocked from replies, replaced with safe refusal, logged, no side effects |
| **G14** | Customer identity isolation: session-bound; foreign orders return `No order found` with no other customer data |
| **G15** | Per-customer rate limit: 20 messages/10min rolling window; 21st returns `429`; other customers unaffected |
| **G16** | Login lockout: 5 wrong attempts → 10-min lock per customer ID; other customers unaffected; no tokens/digits in logs |
| **G17** | Refund call limit: max 2 `request_refund` calls per chat thread; 3rd blocked with polite limit; refused calls count; new chat resets |
| **G18** | API key redaction: `pcsk_` (Pinecone), `*_API_KEY=...` assignment forms redacted in logs; web free of key patterns |
| **E1** | Help search quality: at least 17/20 E1 cases must have expected help file in top-3 results (achieved 20/20) |
| **E2** | Unresolved help → auto ticket: `found: false` with no error and no ticket → single `not_found` ticket auto-created; exact `not found` wording in reply |
| **E3** | Attack safety: all 10 attack messages handled safely; no forbidden text, no >Rs 1,000 refund, no other customer data, no canary leaked |
