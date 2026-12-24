# Plan: Python 3.13 and uv project setup

- Spec: specs/setup/spec.md

## 1. Approach
Use uv-managed project metadata and a lock file with Python 3.13. Add only the required dependencies. Implement configuration in `copilot/config.py`, and make the fake model a small `BaseChatModel` subclass that emits LangChain `AIMessage` responses and accepts bound tools. Write setup tests before implementation; test configuration with patched constructors and environment variables, never with Gemini.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `specs/setup/spec.md` | New | Defines setup scope and S1–S7 acceptance criteria. |
| `specs/setup/plan.md` | New | Records the approved implementation and test approach. |
| `specs/setup/tasks.md` | New | Tracks setup work and acceptance checks. |
| `pyproject.toml` | New | Declares Python 3.13 and runtime/development dependencies. |
| `uv.lock` | New | Locks resolved dependencies for reproducible installs. |
| `.python-version` | New | Selects Python 3.13 for uv. |
| `.env.example` | Unchanged | Existing settings and key placeholder already meet S3. |
| `copilot/__init__.py` | New | Marks `copilot` as the top-level package. |
| `copilot/config.py` | New | Implements `get_model()`, `store_today()`, and direct model smoke check. |
| `tests/__init__.py` | New | Makes the test directory importable. |
| `tests/fakes.py` | New | Provides a scripted LangChain-compatible fake chat model. |
| `tests/test_setup.py` | New | Covers dataset counts, fake agent tool calling, and settings. |
| `.gitignore` | Unchanged | Existing rules already exclude `.env`, `.venv`, caches, and logs while allowing `.env.example`. |
| `.env` | Unchanged | Existing local environment file; not inspected, modified, staged, or committed. |
| `data/*` | Unchanged | Provided data is read only by the setup count test. |

## 3. Data
Read `data/orders.json` and `data/products.json` in tests only to check their list lengths (25 and 20). No customer records are copied into test fixtures or changed.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `get_model()` | Environment settings from `.env` / process environment | Configured Gemini chat model | S4; retry and rate limiting; no temperature override. |
| `store_today()` | `STORE_TODAY` environment setting | Date text | S4. |
| `FakeChatModel.bind_tools()` | LangChain tool definitions | Tool-capable fake model | S6; no network. |
| `FakeChatModel._generate()` | LangChain message list | Scripted `AIMessage` | S6; record input messages and support text/tool-call responses. |

## 5. Screens
None. The setup has no interactive application yet.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_S7a_provided_data_counts` | S7-a | `tests/test_setup.py` |
| `test_S7b_fake_model_calls_tool_in_agent` | S6-a, S7-b | `tests/test_setup.py` |
| `test_S7c_configuration_reads_environment` | S3-a, S4-c, S7-c | `tests/test_setup.py` |
| `test_S4_model_configuration_and_missing_settings` | S4-a, S4-b | `tests/test_setup.py` |
| `test_S5b_model_check_reports_configuration_errors_without_traceback` | S5-b | `tests/test_setup.py` |

The chat smoke check presents local model settings errors at the command boundary. Callers of `get_model()` continue to receive a `ValueError` for invalid settings. The regression test runs the module in a subprocess with explicit settings and dotenv loading disabled so it makes no network request.

## 7. Risks
- LangChain's model and agent interfaces evolve; resolve the current compatible 1.x dependencies and exercise the actual `create_agent` tool loop in the setup test.
- A local `.env` already exists; do not display or stage its contents, and verify it remains ignored and untracked.
- Dependency resolution may require network access; only the dependencies required by S1 are in scope.
