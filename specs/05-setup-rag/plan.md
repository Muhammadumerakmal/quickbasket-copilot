# Plan: Setup + Feature 4 (RAG)

1. Workspace change request: copy of the Phase 1 repository; staff API renamed to `staff_api` so the Phase 2 contract owns `copilot/api.py`; phase 2 data files copied in; settings extended (P1, P2, P5).
2. `config.py` gains two factories: `get_embeddings()` (Gemini embeddings with `output_dimensionality=EMBEDDING_DIM`, no task type) and `get_vector_client()` (requires `PINECONE_API_KEY`, returns the `PINECONE_INDEX` serverless index and creates it when missing). `python -m copilot.config rag` smoke-checks both (P3).
3. `knowledge.py` implements the pipeline as pure functions over LangChain `Document`s so tests can call each step without a network: load pages → split at `## ` then by size (overlap, `langchain-text-splitters`) → `build_index` (clear the namespace, upsert with stable `chunk-N` ids so rebuild is idempotent) → `HelpSearch.search` (k=3, score cutoff K7, try/except → K8 error).
4. Tests use `fake_embeddings()` + `memory_pinecone()` (P4): deterministic vectors mean an exact chunk text search scores ~1 and unrelated text low, so K6/K7 are testable offline. Setup tests cover settings, fakes, and the rag check wiring.

Middleware/order notes: none yet. Risks: Gemini embedding quota during real rebuild, and Pinecone needing a `PINECONE_API_KEY` (tests never need one; the index is recreated from `data/help/` with one command).
