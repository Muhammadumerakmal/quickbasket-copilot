# Spec: Phase 2 Setup + Feature 4 — Help Center Knowledge Base (RAG)

- Feature: 05 Setup & RAG Knowledge Base
- Status: In progress

> Covers P1–P7, K1–K8 and the `copilot/config.py` + `copilot/knowledge.py` contracts in TECH-REQUIREMENTS-PHASE-2.md section 4. Phase 1 names must not change (X1 keeps the staff copilot working).

## 1. Goal
Give the customer assistant a searchable help-center knowledge base: help pages are chunked, embedded with the configured model, stored in Pinecone, and searched with a score cutoff. Runs against a Pinecone serverless index created from the settings; tests run network-free with fakes.

## 2. User stories
- As a customer, I want help questions answered from the official help center, so that answers are accurate and sourced.
- As the team, I want the index rebuildable from the repository, so that a deleted index is never a problem.
- As a developer, I want tests that never call Gemini or Pinecone, so that `pytest` passes with Wi-Fi off.

## 3. Rules
- P1: Packages `langchain-pinecone`, `langchain-text-splitters` added; `fastapi`, `uvicorn`, `httpx` already present. Never `langchain-community`. No `task_type` on Gemini embeddings.
- P3: `copilot/config.py` adds `get_embeddings()` and `get_vector_client()`. `python -m copilot.config rag` prints one embedding length and "Pinecone OK".
- P4: `tests/fakes.py` adds `fake_embeddings()` (`DeterministicFakeEmbedding(size=64)`) and `memory_pinecone()` (an in-memory index with `upsert`/`query`/`delete`).
- P5: `.gitignore` ignores `db/`.
- P6/P7: At least 3 new setup tests; all Phase 1 tests keep passing.
- K1: `data/help/` pages are the only source for customer help answers.
- K2: `load_help_pages(folder="data/help")` → one LangChain `Document` per `.md` file with metadata `file` and `title` (the `# ` heading). `split_pages(pages, max_chars=800)` splits at `## ` headings, then long sections by size with a small overlap; chunk metadata: `file`, `title`, `heading`, `source` = `"Title › Heading"`.
- K3: Every chunk embedded with `EMBEDDING_MODEL` (`gemini-embedding-001`, `output_dimensionality=EMBEDDING_DIM`); searches use the same model.
- K4: `get_vector_client()` requires `PINECONE_API_KEY` and returns the index named by `PINECONE_INDEX` (default `quickbasket-help`), creating it on first use with dimension `EMBEDDING_DIM`, metric `cosine`, and the `PINECONE_CLOUD`/`PINECONE_REGION` deployment.
- K5: `build_index(client, embeddings, collection="quickbasket_help", folder="data/help")` clears the `collection` namespace if it exists, stores every chunk under a stable id, returns `{"pages": int, "chunks": int}`. Idempotent.
- K6: `HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6).search(query)` returns `{"found": bool, "results": [{"text", "source", "file", "score"}], "error": str|None}` — at most 3 results, best first.
- K7: Best score below `min_score` → `found=False`, empty `results`.
- K8: Pinecone failure → `found=False`, clear `error`, no crash.
- CLI: `python -m copilot.cli rebuild-index` rebuilds and prints pages + chunks.

## 4. Out of scope
Customer agent, tickets, backend, web chat (later specs). Real-model unit tests.
