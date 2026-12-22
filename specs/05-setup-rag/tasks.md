# Tasks: Setup + Feature 4 (RAG)

- [x] Copy Phase 1 repo; move staff `copilot/api.py` → `copilot/staff_api.py` (+ its tests) so Phase 2 `copilot/api.py` can be the customer backend
- [x] Copy `data/help/`, `data/customers.json`, phase 2 eval files into the project
- [x] `.gitignore`: add `db/`; `.env.example` + `.env`: add section 3 settings
- [x] `uv add langchain-pinecone langchain-text-splitters` (Qdrant removed)
- [ ] `copilot/config.py`: `get_embeddings()`, `get_vector_client()`, `rag` subcommand
- [ ] `tests/fakes.py`: `fake_embeddings()`, `memory_pinecone()`
- [ ] `copilot/knowledge.py`: `load_help_pages`, `split_pages`, `build_index`, `HelpSearch`
- [ ] `copilot/cli.py`: `rebuild-index`
- [ ] Tests: 3 setup + 8 knowledge, offline via fakes
- [ ] `uv run pytest` fully green; commit before customer agent work
