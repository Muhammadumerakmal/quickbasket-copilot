# Tasks: Feature 4 — Help Center Knowledge Base

- Plan: specs/04-knowledge-base/plan.md

- [x] 1 (P1, P2, P5): copy phase 2 files, add packages `langchain-qdrant`, `langchain-text-splitters`, extend `.env.example`/`.env`/`.gitignore` | Files: pyproject.toml, .env.example, .gitignore | Done when: imports work and Phase 1 tests stay green
- [x] 2 (P3): `get_embeddings()` + `get_vector_client()` + `python -m copilot.config rag` | Files: copilot/config.py | Done when: rag check prints the vector length and "Qdrant OK"
- [x] 3 (P4): `fake_embeddings()` and `memory_qdrant()` | Files: tests/fakes.py | Done when: deterministic 64-dim vectors and in-memory client work
- [x] 4 (P6): 3+ setup tests, offline | Files: tests/test_setup.py | Done when: `uv run pytest tests/test_setup.py` green
- [x] 5 (K1, K2): load and split pages | Files: copilot/knowledge.py | Done when: K1/K2 tests pass
- [x] 6 (K3–K5): build_index deletes + recreates and counts | Files: copilot/knowledge.py | Done when: K5 test passes
- [x] 7 (K6–K8): HelpSearch with cutoff and error handling | Files: copilot/knowledge.py | Done when: K6/K7/K8 tests pass
- [x] 8 (K5): `rebuild-index` CLI command | Files: copilot/cli.py | Done when: CLI test passes and the command prints pages + chunks
- [x] Last: run `uv run pytest`, set the spec status to Done | Done when: all tests are green
