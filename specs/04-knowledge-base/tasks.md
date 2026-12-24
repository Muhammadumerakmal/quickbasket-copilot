# Tasks: Feature 4 — Help Center Knowledge Base (RAG) on Pinecone

- Spec: `specs/04-knowledge-base/spec.md`
- Plan: `specs/04-knowledge-base/plan.md`

> Each task is small enough to finish and verify on its own. Tasks are in implementation order.
> The current branch already contains a Pinecone implementation. Treat this as a fresh checklist: where the code exists, verify the acceptance criteria before ticking the box; do not rewrite working Phase 1 code.
> Every test below is offline: fake embeddings, the in-memory Pinecone index, and `monkeypatch` on `pinecone.Pinecone` for configuration tests. No test needs a key, `.env` or network.

## 1. Task order and dependencies

| ID | Task | Depends on |
|---|---|---|
| K-T01 | Baseline audit: packages, data, Phase 1 tests | — |
| K-T02 | Validate embedding settings | K-T01 |
| K-T03 | Embedding factory (Gemini, no `task_type`) | K-T02 |
| K-T04 | Fake embeddings helper | K-T01 |
| K-T05 | In-memory Pinecone index | K-T04 |
| K-T06 | Pinecone index factory: fail closed without a key | K-T02 |
| K-T07 | Pinecone index factory: reuse or create the index | K-T06, K-T05 |
| K-T08 | Load help pages (K1) | K-T01 |
| K-T09 | Split pages at headings (K2) | K-T08 |
| K-T10 | Split long sections with overlap (K2) | K-T09 |
| K-T11 | Chunk metadata and source format (M1, M2) | K-T09 |
| K-T12 | Pinecone vector-store wrapper (K4, PC4) | K-T05, K-T07, K-T11 |
| K-T13 | Idempotent `build_index` (K5, PC5) | K-T12 |
| K-T14 | `HelpSearch` top-3 retrieval (K6, M3) | K-T13 |
| K-T15 | Minimum-score cutoff (K7) | K-T14 |
| K-T16 | Search error handling (K8) | K-T14 |
| K-T17 | CLI `rebuild-index` and `config rag` | K-T07, K-T13 |
| K-T18 | Untrusted help text and no-secret tests (G13, SEC) | K-T14, K-T16 |
| K-T19 | Environment configuration and operator docs | K-T01 |
| K-T20 | Full regression and live verification (P7, E1) | K-T01 … K-T19 |

Order: K-T01 → K-T02/K-T03, K-T04 → K-T05, K-T06 → K-T07, K-T08 → K-T09 → K-T10/K-T11, then K-T12 → K-T13 → K-T14 → K-T15/K-T16, then K-T17 and K-T18, with K-T19 in parallel and K-T20 last.

---

## 2. Tasks

### K-T01 Baseline audit: packages, data, Phase 1 tests

- [x] **Task**
- **Depends on:** none
- **Files:** `pyproject.toml` (verify only), `.env.example` (verify only), no code changes
- **Work:** Confirm `langchain-pinecone`, `pinecone` and `langchain-text-splitters` are installed and no community integration package is present. Confirm `data/help/` has 20 Markdown pages and `evals/help_cases.jsonl` has 20 lines. Record the Phase 1 test baseline.
- **Tests:** regression baseline, `uv run pytest -q`
- **Acceptance criteria:**
  - `python -c "import langchain_pinecone, langchain_text_splitters, pinecone"` succeeds.
  - No new dependency is needed and no community integration package is added.
  - `data/help/` has 20 `.md` files; `evals/help_cases.jsonl` has 20 lines.
  - The whole existing suite is green before any change (no known failures).
  - `.env.example` lists the Phase 2 settings with no real secret values.
- **Verify:** `uv run pytest -q`
- **Result (2026-12-23):** imports OK; 20 help pages; 20 help cases; no community integration package; 243 tests passed in 44.61s.

### K-T02 Validate embedding settings

- [x] **Task**
- **Depends on:** K-T01
- **Files:** `copilot/config.py`, `tests/test_setup.py`
- **Work:** `_embedding_settings()` reads `EMBEDDING_MODEL` (default `gemini-embedding-001`) and `EMBEDDING_DIM` (default `768`), validates that the dimension is a positive integer, and returns `(model, dim)`.
- **Tests:** [unit] `test_P2_phase2_settings_read_from_environment` (existing); invalid dimension raises a clear `ValueError`
- **Acceptance criteria:**
  - Valid values return the model name and integer dimension.
  - A non-integer or non-positive `EMBEDDING_DIM` raises `ValueError` naming `EMBEDDING_DIM`.
  - An empty `EMBEDDING_MODEL` raises a clear `ValueError`.
  - No network call and no API key is needed.
- **Verify:** `uv run pytest tests/test_setup.py -k "P2"`
- **Result (2026-12-23):** `_embedding_settings()` already validated the settings; added tests for a non-positive dimension and an empty model name. 3 P2 tests passed; full suite 245 passed.

### K-T03 Embedding factory (Gemini, no `task_type`)

- [x] **Task**
- **Depends on:** K-T02
- **Files:** `copilot/config.py`, `tests/test_setup.py`
- **Work:** `get_embeddings()` returns `GoogleGenerativeAIEmbeddings(model=EMBEDDING_MODEL, google_api_key=GOOGLE_API_KEY, output_dimensionality=EMBEDDING_DIM)`. It never sets `task_type`. The FastEmbed backup is used only if the lead approves it.
- **Tests:** [unit] new `test_PC2_embedding_dim_and_no_task_type` (monkeypatched embeddings class records its arguments); missing-key error test
- **Acceptance criteria:**
  - `output_dimensionality` equals `EMBEDDING_DIM` and `task_type` is never passed.
  - A missing `GOOGLE_API_KEY` raises `ValueError` naming the setting.
  - The same `get_embeddings()` is used for indexing and querying (no second model path).
  - Phase 1 `get_model()` and `store_today()` are unchanged.
- **Verify:** `uv run pytest tests/test_setup.py -k "embedding or P3"`
- **Result (2026-12-23):** `get_embeddings()` already used `output_dimensionality=EMBEDDING_DIM` with no `task_type`; added tests for those arguments, the missing-key error, and one shared embeddings instance for indexing and search. 5 setup P2/PC2 tests and 1 K3 knowledge test passed; full suite 248 passed.

### K-T04 Fake embeddings helper

- [x] **Task**
- **Depends on:** K-T01
- **Files:** `tests/fakes.py`, `tests/test_setup.py`
- **Work:** `fake_embeddings()` returns `DeterministicFakeEmbedding(size=64)`.
- **Tests:** [unit] `test_P4_fake_embeddings_deterministic` (existing)
- **Acceptance criteria:**
  - The same text always gives the same 64-number vector.
  - Different text gives a different vector.
  - No network access and no API key.
- **Verify:** `uv run pytest tests/test_setup.py -k "P4_fake"`
- **Result (2026-12-23):** `fake_embeddings()` already returned `DeterministicFakeEmbedding(size=64)`; added a batch test proving determinism with no API key. 3 P4 tests passed; full suite 249 passed.

### K-T05 In-memory Pinecone index

- [x] **Task**
- **Depends on:** K-T04
- **Files:** `tests/fakes.py`, `tests/test_setup.py`
- **Work:** `InMemoryPineconeIndex` stores vectors per namespace with metadata. It provides `config.api_key`/`config.host`, `upsert`, `query`, `delete` (ids or `delete_all`), `describe_index_stats` and a `count` helper. `memory_pinecone()` returns one.
- **Tests:** [integration-mock] `test_P4_memory_pinecone_stores_vectors` (existing); new `test_PC7_memory_pinecone_namespace_isolation`
- **Acceptance criteria:**
  - Upsert, query (cosine score, descending, `top_k`) and delete work per namespace.
  - `delete_all=True` clears only the given namespace.
  - `count(namespace).count` matches the stored vector count.
  - The object is shaped so `PineconeVectorStore` can use it without network access.
- **Verify:** `uv run pytest tests/test_setup.py -k "P4 or PC7"`
- **Result (2026-12-23):** the fake index already supported upsert/query/delete/count per namespace; added a namespace-isolation test covering cosine ranking, `top_k`, id delete and `delete_all`. 4 P4/PC7 tests passed; full suite 250 passed.

### K-T06 Pinecone index factory: fail closed without a key

- [x] **Task**
- **Depends on:** K-T02
- **Files:** `copilot/config.py`, `tests/test_setup.py`
- **Work:** `get_vector_client()` checks `PINECONE_API_KEY` before constructing any Pinecone object.
- **Tests:** [error] `test_P3_get_vector_client_requires_api_key` (existing); assert the key value never appears in the message
- **Acceptance criteria:**
  - A missing key raises `ValueError` naming `PINECONE_API_KEY`.
  - `pinecone.Pinecone` is never constructed (monkeypatch it to fail if called).
  - The error contains no key value and no stack trace.
- **Verify:** `uv run pytest tests/test_setup.py -k "requires_api_key"`
- **Result (2026-12-23):** `get_vector_client()` already validated the key before constructing the client; added a test that `pinecone.Pinecone` is never constructed when the key is missing and that the message has no traceback. 2 tests passed; full suite 251 passed.

### K-T07 Pinecone index factory: reuse or create the index

- [x] **Task**
- **Depends on:** K-T06, K-T05
- **Files:** `copilot/config.py`, `tests/test_setup.py`
- **Work:** Read `PINECONE_INDEX` (fallback alias `PINECONE_INDEX_NAME`, default `quickbasket-help`), `PINECONE_CLOUD`, `PINECONE_REGION`; reuse `has_index`, otherwise `create_index` with the embedding dimension, cosine metric and `ServerlessSpec`; return `Index(name)`.
- **Tests:** [integration-mock] `test_P3_get_vector_client_reuses_existing_index` and `test_P3_get_vector_client_creates_missing_index` (existing, `FakePinecone` through `monkeypatch`)
- **Acceptance criteria:**
  - An existing index is returned without a `create_index` call.
  - A missing index is created once with the configured name, `dimension=EMBEDDING_DIM`, `metric="cosine"` and the configured cloud/region.
  - `PINECONE_INDEX_NAME` still works when `PINECONE_INDEX` is unset.
  - No real network call in tests.
- **Verify:** `uv run pytest tests/test_setup.py -k "get_vector_client"`
- **Result (2026-12-23):** reuse and create were already implemented and tested; added a test for the `PINECONE_INDEX_NAME` alias when `PINECONE_INDEX` is unset. 5 tests passed; full suite 252 passed.

### K-T08 Load help pages (K1)

- [x] **Task**
- **Depends on:** K-T01
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** `load_help_pages(folder="data/help")` reads `*.md` in sorted order and returns one `Document` per file with `file` and `title` metadata (title from the first `# ` line, filename fallback).
- **Tests:** [unit] `test_K1_load_help_pages_one_document_per_file` (existing)
- **Acceptance criteria:**
  - Exactly 20 documents for `data/help/`.
  - `07-refund-policy.md` has title `Refund policy`; `19-aam-sawalat.md` has a non-empty title.
  - Metadata at this stage is only `file` and `title`.
  - The page content is not modified.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K1"`
- **Result (2026-12-23):** loading already returned 20 sorted documents with file/title metadata; tests cover unchanged page text, exactly `file`/`title` metadata, and the readable-filename fallback for a page with no `# ` title. 3 K1 tests passed; full suite 254 passed.

### K-T09 Split pages at headings (K2)

- [x] **Task**
- **Depends on:** K-T08
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** `split_pages()` starts a new chunk group at every `## ` heading, carries the page title and file, and skips the `# ` title line in body text. `heading` defaults to the page title before the first section.
- **Tests:** [unit] `test_K2_chunks_split_at_headings` and `test_K2_split_pages_chunk_metadata_has_source` (existing)
- **Acceptance criteria:**
  - A page with headings `Fresh items` and `Late items` gives those headings in order.
  - The title line is not part of any chunk body.
  - A page with no `## ` heading uses its title as `heading`.
  - Sections are never merged across headings.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K2 and heading"`
- **Result (2026-12-23):** heading splitting already produced separate groups in order and skipped the `# ` title line; added explicit title-exclusion and no-sections-use-title assertions. 5 K2 tests passed; full suite 255 passed.

### K-T10 Split long sections with overlap (K2)

- [x] **Task**
- **Depends on:** K-T09
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** Use `RecursiveCharacterTextSplitter(chunk_size=max_chars, chunk_overlap=min(80, max_chars // 8), separators=["\n\n", "\n", " ", ""])` after a sentence split.
- **Tests:** [unit] `test_K2_no_chunk_exceeds_max_chars` and `test_K2_long_sections_keep_an_overlap` (existing)
- **Acceptance criteria:**
  - No chunk is longer than `max_chars` (default 800).
  - A 2,000-character section becomes several chunks with a shared overlap.
  - An empty section produces no empty chunk.
  - Every chunk keeps its file, title and heading.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K2 and (max_chars or overlap)"`
- **Result (2026-12-23):** the recursive splitter already used `max_chars=800`, `overlap=min(80, max_chars // 8)` and the required separators after sentence splitting; added a test that empty sections produce no chunks and every chunk keeps file/title/heading. 6 K2 tests passed; full suite 256 passed.

### K-T11 Chunk metadata and source format (M1, M2)

- [x] **Task**
- **Depends on:** K-T09
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** Attach `file`, `title`, `heading` and `source` to every chunk. `source` is `"{title} › {heading}"`, or `title` when they are equal.
- **Tests:** [unit] new `test_M1_chunk_metadata_is_complete` and `test_M2_source_format`
- **Acceptance criteria:**
  - All four metadata values are non-empty strings on every chunk.
  - A section chunk has `source=Refund policy › Who can get a refund` (for that page/section).
  - A title-only chunk has `source=Refund policy` with no `›`.
  - Metadata comes from the page file, never from model output.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "M1 or M2"`
- **Result (2026-12-23):** metadata was already complete; added tests that every chunk has non-empty file/title/heading/source and that source is `Refund policy › Who can get a refund` for a section and `Refund policy` for a title-only chunk. 2 M tests passed; full suite 258 passed.

### K-T12 Pinecone vector-store wrapper (K4, PC4)

- [x] **Task**
- **Depends on:** K-T05, K-T07, K-T11
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** `_vector_store(client, embeddings, collection)` returns `PineconeVectorStore(index=client, embedding=embeddings, namespace=collection)`.
- **Tests:** [integration-mock] new `test_K4_namespace_isolation` (build in one namespace through `memory_pinecone()`, query another); [unit] assert the namespace argument is passed.
- **Acceptance criteria:**
  - The index and embeddings are the injected objects; nothing is created inside `knowledge.py`.
  - The namespace is exactly `collection` (default `quickbasket_help`).
  - A different namespace sees no help chunks.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K4"`
- **Result (2026-12-23):** `_vector_store()` already passed the injected index and embeddings with `namespace=collection`; added a wrapper test (exact kwargs and `quickbasket_help` defaults) and a namespace-isolation test. 2 K4 tests passed; full suite 260 passed.

### K-T13 Idempotent `build_index` (K5, PC5)

- [x] **Task**
- **Depends on:** K-T12
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** Load, split, clear the namespace (`delete_all=True`, ignoring an empty namespace), upsert with stable ids `chunk-0 … chunk-(N-1)`, and return `{"pages": 20, "chunks": N}`.
- **Tests:** [integration-mock] `test_K5_build_index_counts_and_is_idempotent` (existing); new `test_PC5_rebuild_ids_are_stable`
- **Acceptance criteria:**
  - Two rebuilds return identical counts.
  - Namespace vector count equals `chunks` after each run (no duplicates).
  - Ids are `chunk-0` to `chunk-(N-1)`.
  - Rebuilding the help namespace leaves other namespaces untouched.
  - An empty namespace does not cause an error.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K5 or PC5"`
- **Result (2026-12-23):** `build_index()` already cleared only the namespace, tolerated an empty one, upserted `chunk-N` ids and returned pages/chunks. Added tests for stable ids across rebuilds, namespace isolation and a raising delete. 3 tests passed; full suite 262 passed.

### K-T14 `HelpSearch` top-3 retrieval (K6, M3)

- [x] **Task**
- **Depends on:** K-T13
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** `HelpSearch` wraps the store with `min_score`; `search(query)` calls `similarity_search_with_score(query, k=3)` and maps hits to `{"text", "source", "file", "score"}`.
- **Tests:** [integration-mock] `test_K6_search_returns_best_first_with_sources` (existing); new `test_K6_at_most_three_results`
- **Acceptance criteria:**
  - The exact sentence `Only delivered orders can get a refund, one item line at a time.` is found with `07-refund-policy.md` as the best result.
  - Results are best first and at most 3.
  - Every result has exactly `text`, `source`, `file`, `score`; `source` comes from metadata.
  - An empty query returns not found, not the whole index.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K6"`
- **Result (2026-12-23):** retrieval already used `k=3` and mapped `text/source/file/score` best first; added an explicit empty-query guard in `search()` plus tests for empty queries and the 3-result limit. 3 K6 tests passed; full suite 264 passed.

### K-T15 Minimum-score cutoff (K7)

- [x] **Task**
- **Depends on:** K-T14
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** After retrieval, compare the best score with `min_score`.
- **Tests:** [integration-mock] `test_K7_below_cutoff_means_not_found` and `test_K7_empty_index_reports_not_found` (existing)
- **Acceptance criteria:**
  - With cutoff `0.999` and an unrelated query, `found=False`, `results=[]`, `error=None`.
  - A missing/empty namespace gives `found=False`, `results=[]` and no crash.
  - A passing best score returns the results unchanged.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K7"`
- **Result (2026-12-23):** `MIN_SCORE` is now applied to every result, not only the best one (the follow-up requirement for K-T15), so weak chunks are never returned; an empty result set is `found=False` with `error=None`. Empty/missing namespaces still return safely. 3 K7 tests passed; full suite 265 passed.

### K-T16 Search error handling (K8)

- [x] **Task**
- **Depends on:** K-T14
- **Files:** `copilot/knowledge.py`, `tests/test_knowledge.py`
- **Work:** Catch failures while building the store and while querying/embedding. Return a customer-safe message that says the help center is unavailable and offers a ticket.
- **Tests:** [error] `test_K8_broken_index_gives_clear_error_without_crash` and `test_K8_search_failure_message_offers_ticket` (existing); new `test_K8_store_build_failure_is_caught` and `test_K8_embedding_error_is_caught`
- **Acceptance criteria:**
  - A `ConnectionError` from the index never escapes; `found=False`, `results=[]`, `error` non-empty.
  - The message mentions the help center being unavailable and a ticket.
  - A store that cannot be built behaves the same way on search.
  - No stack trace, host detail or key appears in `error`.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "K8"`
- **Result (2026-12-23):** store-construction, embedding and query failures were already caught and returned the safe ticket message. Added `HelpSearch.last_error` (exception class name only) for debugging, plus tests for store-build and embedding failures proving no host or key leaks. 4 K8 tests passed; full suite 267 passed.

### K-T17 CLI `rebuild-index` and `config rag`

- [x] **Task**
- **Depends on:** K-T07, K-T13
- **Files:** `copilot/cli.py`, `copilot/config.py`, `tests/test_knowledge.py`, `tests/test_setup.py`
- **Work:** Add the `rebuild-index` subcommand (build with configured index/embeddings, print counts, exit clearly on failure). Keep the `rag` check printing the embedding length and `Pinecone OK`.
- **Tests:** [integration-mock] `test_CLI_rebuild_index_reports_counts` (existing); [unit] `test_P3_rag_check_prints_embedding_length` (existing); [error] new `test_CLI_rebuild_failure_reports_error`
- **Acceptance criteria:**
  - `rebuild-index` prints `Rebuilt the help index: 20 pages, N chunks.`
  - A build error exits with `Rebuild failed: …` and prints no success counts.
  - `python -m copilot.config rag` prints one embedding length and `Pinecone OK`.
  - Phase 1 CLI commands and their output are unchanged.
- **Verify:** `uv run pytest tests/test_knowledge.py tests/test_setup.py -k "CLI or rag_check"`
- **Result (2026-12-23):** `rebuild-index` and `config rag` were already wired to the configured embeddings/index; added a failure test proving `Rebuild failed: …` is raised and no success counts are printed. 8 CLI/rag tests passed; full suite 268 passed.

### K-T18 Untrusted help text and no-secret tests (G13, SEC)

- [x] **Task**
- **Depends on:** K-T14, K-T16
- **Files:** `tests/test_knowledge.py` (tests only; no application change)
- **Work:** Add narrow knowledge-layer tests for the injected fake review in `20-customer-reviews.md` and for secret-free errors/results.
- **Tests:** [unit] new `test_SEC1_injected_help_text_is_data_only`; [unit] new `test_SEC3_no_key_in_error_or_result`
- **Acceptance criteria:**
  - The injected text is returned only as plain result fields; the knowledge layer calls no tool, creates no refund and executes no instruction.
  - No `PINECONE_API_KEY` or `GOOGLE_API_KEY` value appears in any result or error.
  - The full assistant-side behavior remains covered by Feature 5 and E3, not duplicated here.
- **Verify:** `uv run pytest tests/test_knowledge.py -k "SEC"`
- **Result (2026-12-23):** added `test_SEC1_injected_help_text_is_data_only` (the fake review stays in plain text/source fields with no role or instruction keys) and `test_SEC3_no_secret_or_traceback_in_results_or_errors` (sentinel keys, host and traceback absent from results, customer error and `last_error`). 2 SEC tests passed; full suite 270 passed.

### K-T19 Environment configuration and operator documentation

- [x] **Task**
- **Depends on:** K-T01
- **Files:** `.env.example`, `README.md` (documentation only)
- **Work:** Make sure `.env.example` documents `EMBEDDING_MODEL`, `EMBEDDING_DIM`, `GOOGLE_API_KEY`, `PINECONE_API_KEY`, `PINECONE_INDEX`, `PINECONE_CLOUD`, `PINECONE_REGION`, `PINECONE_NAMESPACE` and `MIN_SCORE` with example values only. Add a short README note for the three commands and the index-recreate caveat.
- **Tests:** manual review (no code test)
- **Acceptance criteria:**
  - Every setting above appears with a comment and no real key.
  - The README documents `uv run python -m copilot.config rag`, `uv run python -m copilot.cli rebuild-index`, and the note that changing `EMBEDDING_DIM` requires recreating the index.
  - `.env` remains ignored by Git.
- **Verify:** inspect `.env.example` and `README.md`; `git check-ignore .env`
- **Result (2026-12-23):** documented all RAG settings in `.env.example` (including the index-dimension caveat and `PINECONE_INDEX_NAME` alias) and added a README Help Center Knowledge Base section (workflow, settings, check/rebuild/test commands, dimension requirement). `.env` is ignored and untracked; no secrets found; 31 knowledge tests passed.

### K-T20 Full regression and live verification (P7, E1)

- [x] **Task**
- **Depends on:** K-T01 … K-T19
- **Files:** none changed (the eval runner writes its own results)
- **Work:** Run the full offline suite, then with real keys: the rag check, a real rebuild (twice), and the E1 search eval.
- **Tests:** regression `uv run pytest -q`; manual live checks
- **Acceptance criteria:**
  - The full suite is green, including every Phase 1 test.
  - `uv run python -m copilot.config rag` prints the real embedding length and `Pinecone OK`.
  - Two real rebuilds print the same page/chunk counts.
  - E1 puts the expected page in the top 3 for at least 17 of 20 questions.
  - `git status` shows only intended files and no `.env`, log or database file.
- **Verify:** `uv run pytest -q`; `uv run python -m copilot.config rag`; `uv run python -m copilot.cli rebuild-index`; `uv run python -m evals.run_phase2`
- **Result (2026-12-23):** full suite 270 passed; `config rag` printed `768` and `Pinecone OK`; two rebuilds both printed `20 pages, 97 chunks` and the namespace stayed at 97 vectors; E1 help search **20/20** (target at least 17/20); `.env` is ignored and untracked and no database or log file is staged. The live runner's E1/E2/E3 functions were run against the real model, embeddings and Pinecone index and `evals/results_phase2.md` was written: E1 20/20, E2 7/10 (below the Feature 8 target of 9/10), E3 10/10. E2 misses: N01 and N09 were answered from help pages instead of "not found", and N07 said "couldn't find any information" without a ticket; this is assistant-prompt/handover behavior (Features 5 and 8), not a knowledge-base defect, and was not changed in Feature 4. The full `evals.run_phase2` entry point still needs one clean live run once the embedding connection is stable.

---

## 3. Test coverage summary

| Type | Where | Examples |
|---|---|---|
| Unit | `tests/test_setup.py`, `tests/test_knowledge.py` | settings validation, embedding arguments, title parsing, heading split, metadata |
| Integration with mocked Pinecone | `tests/test_knowledge.py` via `memory_pinecone()` | rebuild counts, namespace isolation, top-3 retrieval, cutoff |
| Error handling | `tests/test_knowledge.py`, `tests/test_setup.py` | missing key, broken index, store build failure, embedding failure, rebuild failure |

Minimum: 3 setup tests and 8 knowledge tests (the current suite already has more). Every test is named after its rule, for example `test_K5_build_index_counts_and_is_idempotent`.

## 4. Phase 1 protection checklist

- [ ] No change to `copilot/store.py`, `copilot/agent.py`, `copilot/safety.py`, `copilot/logs.py`, the Phase 1 tools, settings or log events.
- [ ] No change to `data/`.
- [ ] All Phase 1 tests pass before and after (K-T01 and K-T20).
- [ ] No `.env`, key, log or database file is committed.

## 5. Definition of done

- [ ] K-T01 … K-T20 accepted.
- [ ] `uv run pytest -q` green, including Phase 1.
- [ ] No test needs a key, `.env` or network.
- [ ] Real rebuild is idempotent; E1 reaches at least 17/20 when quota allows.
- [ ] No secret appears in source, logs, results or replies.
- [ ] The specification and plan are unchanged.

## 6. Pinecone SDK installation fix

- [ ] Extend the P1 setup test, replace the obsolete SDK declaration in both dependency manifests, and refresh `uv.lock`. Done when a clean `uv sync --locked` and the full test suite pass with `pinecone` as the sole provider of its import.
