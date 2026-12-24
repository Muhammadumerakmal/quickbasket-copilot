# Plan: Feature 4 — Help Center Knowledge Base (RAG) on Pinecone

- Spec: `specs/04-knowledge-base/spec.md`
- Status: Draft for review

> This plan says HOW. It adds no new rules. If a rule is missing, it goes into the spec first.
> The current branch already contains a working Pinecone version of this feature. The tasks below are ordered so the work can be reviewed, rebuilt or audited one task at a time. Phase 1 code is never rewritten.

## 1. Approach

Build the knowledge base as one additive Phase 2 module, `copilot/knowledge.py`, plus additive factories in `copilot/config.py`. The pipeline is: load Markdown pages → split at headings and by size → embed with the configured Gemini model → upsert into a `PineconeVectorStore` namespace → retrieve the top 3 with scores → apply `MIN_SCORE`.

Configuration is the only place that reads environment variables or creates embeddings/Pinecone objects. Every function takes the index and embeddings as arguments, so tests inject fake embeddings and an in-memory Pinecone index and never touch the network. The rebuild is clear-then-write with stable ids, which makes it idempotent. Retrieved text is treated as untrusted data and returned as plain result fields.

## 2. Files

| File | New or changed | What it does |
|---|---|---|
| `copilot/knowledge.py` | New (Phase 2) | `load_help_pages`, `split_pages`, `build_index`, `HelpSearch`; Pinecone vector-store wrapper |
| `copilot/config.py` | Changed (additive) | `_embedding_settings`, `get_embeddings`, `get_vector_client`, `rag_main`; Phase 1 functions untouched |
| `copilot/cli.py` | Changed (additive) | `rebuild-index` command; Phase 1 commands untouched |
| `tests/fakes.py` | Changed (additive) | `fake_embeddings()`, `memory_pinecone()`, `InMemoryPineconeIndex` and helpers |
| `tests/test_setup.py` | Changed (additive) | Phase 2 setup and Pinecone configuration tests |
| `tests/test_knowledge.py` | New | K1–K8, metadata and error tests |
| `.env.example` | Changed (already updated) | Pinecone and embedding settings, no secret values |
| `pyproject.toml`, `requirements.txt`, `uv.lock` | Updated | Declare the supported `pinecone` SDK alongside `langchain-pinecone` and `langchain-text-splitters` |
| `data/help/*.md` | Read-only | 20 provided help pages |

Must not change: `copilot/store.py`, `copilot/agent.py`, `copilot/safety.py`, `copilot/logs.py`, the Phase 1 tools, settings or log events, and `data/`.

## 3. Dependencies and environment variables

### 3.1 Packages

No new packages are needed for this feature:

- `langchain-pinecone` (Pinecone vector store)
- `pinecone` (the SDK providing `Pinecone` and `ServerlessSpec`)
- `langchain-text-splitters` (recursive splitting)
- `langchain-google-genai` (Gemini embeddings, already used in Phase 1)

Do not add a community integration package.

Keep the locked SDK version and remove the obsolete `pinecone-client` distribution from both installation paths. Extend the P1 setup test to check installed distribution metadata, then run the full suite in a clean locked environment.

### 3.2 Settings

Every setting is read from the backend `.env` only (or `os.environ` in tests). No secret value is ever written to a file.

| Setting | Example | Default | Used by |
|---|---|---|---|
| `EMBEDDING_MODEL` | `gemini-embedding-001` | `gemini-embedding-001` | `get_embeddings` (K3) |
| `EMBEDDING_DIM` | `768` | `768` | index dimension, `output_dimensionality` |
| `GOOGLE_API_KEY` | (secret) | none | Gemini embeddings (Phase 1 setting) |
| `PINECONE_API_KEY` | (secret) | none | `get_vector_client` (K4) |
| `PINECONE_INDEX` | `quickbasket-help` | `quickbasket-help` | index name; `PINECONE_INDEX_NAME` accepted as an alias |
| `PINECONE_CLOUD` | `aws` | `aws` | serverless index creation |
| `PINECONE_REGION` | `us-east-1` | `us-east-1` | serverless index creation |
| `PINECONE_NAMESPACE` | `quickbasket_help` | `quickbasket_help` | namespace for help chunks (the `collection` argument) |
| `MIN_SCORE` | `0.6` | `0.6` | search cutoff (K7) |

`.env` stays out of Git. `.env.example` lists the names with no values.

## 4. Design details

### 4.1 Pinecone index and namespace

- `get_vector_client()` returns a Pinecone `Index`, not a client wrapper.
- One serverless index (`PINECONE_INDEX`) can hold many namespaces. The help chunks live only in `PINECONE_NAMESPACE`.
- The index is created on first use with `dimension=EMBEDDING_DIM`, `metric="cosine"` and `ServerlessSpec(cloud, region)`. An existing index is reused.
- The namespace is passed to `PineconeVectorStore` as `namespace=collection`; `build_index` and `HelpSearch` default `collection="quickbasket_help"`.
- Pinecone is managed, so there is no local-folder mode. Offline tests use the in-memory fake instead.

### 4.2 Chunk metadata

Each vector stores the chunk text plus:

| Key | Example |
|---|---|
| `file` | `07-refund-policy.md` |
| `title` | `Refund policy` |
| `heading` | `Fresh items` |
| `source` | `Refund policy › Fresh items` (or `Refund policy` when heading equals title) |

Vector ids are stable: `chunk-0`, `chunk-1`, … in page order.

### 4.3 Retrieval scoring and source citations

- Retrieve with `similarity_search_with_score(query, k=3)`; Pinecone cosine scores are higher-is-better.
- Sort best first (the API already does; the wrapper preserves the order).
- `MIN_SCORE` is applied to the **best** score only. If the best passes, up to 3 results are returned; if it fails, `found=False` and `results=[]` (K7).
- Each result carries `text`, `source`, `file`, `score`. `source` comes from chunk metadata, never from the model.
- Feature 5 turns `source` into the visible citation (`From: Refund policy`); Feature 4 only returns it.
- An empty query returns not found instead of the whole index.

### 4.4 Idempotent rebuild

1. Load and split `data/help/` (20 pages).
2. Delete every vector in the help namespace (`delete_all=True`; an empty namespace is ignored).
3. Upsert every chunk with its stable id.
4. Return `{"pages": 20, "chunks": N}` from the loaded data.

Running it twice clears the namespace both times, so counts are identical and the namespace vector count equals N. Other namespaces are untouched. A failure mid-rebuild surfaces as `Rebuild failed: …`; the next run clears the partial data first.

### 4.5 Error handling matrix

| Failure | Where it is caught | Behavior | Rule |
|---|---|---|---|
| Missing `PINECONE_API_KEY` | `get_vector_client` | `ValueError` naming the setting, before any request | K4, EH1 |
| Missing `GOOGLE_API_KEY` | `get_embeddings` | `ValueError` naming the setting | K3, EH1 |
| Invalid `EMBEDDING_DIM` | `_embedding_settings` | `ValueError` naming the setting | PC1 |
| Pinecone query or embedding error during search | `HelpSearch.search` | `found=False`, empty results, customer-safe error offering a ticket | K8, EH2/EH6 |
| Vector store cannot be built | `HelpSearch.__init__` | store stays `None`; search returns the error result | EH4 |
| Empty or missing namespace | `HelpSearch.search` | `found=False`, empty results, `error=None` | K7, EH3 |
| Rebuild/upsert failure | CLI `rebuild-index` | exits with `Rebuild failed: …`, no success counts | EH5 |
| Index dimension mismatch | Pinecone on upsert | rebuild fails clearly; recreate the index after changing `EMBEDDING_DIM` | PC3 |
| Instructions hidden in a help page | knowledge layer | returned as plain text only; never executed | G13, SEC1/SEC2 |

## 5. Function contracts

| Function | Input | Output | Rules |
|---|---|---|---|
| `get_embeddings()` | settings | Gemini embeddings with `output_dimensionality=EMBEDDING_DIM`, no `task_type` | K3, PC2 |
| `get_vector_client()` | settings | Pinecone `Index`, created or reused | K4, PC3 |
| `load_help_pages(folder="data/help")` | folder | one `Document` per `.md` file with `file`, `title` | K1 |
| `split_pages(pages, max_chars=800)` | pages | chunks with `file`, `title`, `heading`, `source`; each ≤ `max_chars` | K2 |
| `build_index(client, embeddings, collection="quickbasket_help", folder="data/help")` | index, embeddings | `{"pages": int, "chunks": int}` after clear + upsert | K4, K5 |
| `HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6)` | index, embeddings | object with `search(query)` | K6–K8 |
| `HelpSearch.search(query)` | text | `{"found": bool, "results": [...], "error": str or None}` | K6, K7, K8 |
| `fake_embeddings()` | — | `DeterministicFakeEmbedding(size=64)` | PC7 |
| `memory_pinecone()` | — | in-memory Pinecone index | PC7 |

## 6. Task breakdown

Dependency order:

```
T1 ──→ T2 ──┐
T3 ─────────┼──→ T6 ──→ T7 ──→ T9 ──→ T10
T4 ──→ T5 ──┘        └──→ T8 ──┘
```

### T1. Embedding settings and factory (K3, PC1, PC2)

- Depends on: none
- Files: `copilot/config.py`
- Work: `_embedding_settings()` reads and validates `EMBEDDING_MODEL`/`EMBEDDING_DIM`; `get_embeddings()` returns Gemini embeddings with `output_dimensionality`, no `task_type`, and a clear error when `GOOGLE_API_KEY` is missing.
- Acceptance: valid settings return `(model, dim)`; a non-integer or non-positive dim raises `ValueError` naming `EMBEDDING_DIM`; missing key raises naming `GOOGLE_API_KEY`; the FastEmbed backup is used only when the lead approves it.
- Verify: `uv run pytest tests/test_setup.py -k "P2 or embedding"`.

### T2. Pinecone index factory (K4, PC3)

- Depends on: T1 (index dimension)
- Files: `copilot/config.py`
- Work: `get_vector_client()` requires `PINECONE_API_KEY`, reads index/cloud/region, reuses an existing index or creates it with the embedding dimension, cosine metric and serverless spec, then returns the `Index`.
- Acceptance: missing key fails before any network call; existing index is not recreated; a new one is created exactly once with the expected arguments; `PINECONE_INDEX_NAME` still works as an alias.
- Verify: `uv run pytest tests/test_setup.py -k "vector_client"`.

### T3. Offline test doubles (PC7, P4)

- Depends on: none (parallel with T1/T2)
- Files: `tests/fakes.py`
- Work: `fake_embeddings()`; `InMemoryPineconeIndex` with `config.api_key/host`, `upsert`, `query`, `delete`, `describe_index_stats`, `count`; cosine scoring; per-namespace storage; `memory_pinecone()`.
- Acceptance: same text gives the same 64-dim vector and different text gives a different one; upsert/query/delete work per namespace; scores are cosine; no socket is opened.
- Verify: `uv run pytest tests/test_setup.py -k "P4"`.

### T4. Load help pages (K1)

- Depends on: none (tests use T3)
- Files: `copilot/knowledge.py`
- Work: sorted `*.md` glob, UTF-8 read, title from the first `# ` line (filename fallback), one `Document` per page.
- Acceptance: exactly 20 documents for `data/help/`; `07-refund-policy.md` has title `Refund policy`; metadata has `file` and `title`.
- Verify: `uv run pytest tests/test_knowledge.py -k "K1"`.

### T5. Split pages into chunks (K2, M1, M2)

- Depends on: T4
- Files: `copilot/knowledge.py`
- Work: section split at `## `, sentence split, recursive size split (`800`, overlap `80`), metadata assembly; skip the `# ` title line in bodies.
- Acceptance: headings start new chunks; no chunk exceeds 800; consecutive chunks overlap; `source` is `Title › Heading` (or `Title`); a page with no headings uses its title; metadata is complete on every chunk.
- Verify: `uv run pytest tests/test_knowledge.py -k "K2"`.

### T6. Pinecone index build with idempotent rebuild (K4, K5, PC4, PC5)

- Depends on: T2, T3, T5
- Files: `copilot/knowledge.py`
- Work: `_vector_store()` wraps `PineconeVectorStore(index=client, embedding=embeddings, namespace=collection)`; `build_index` clears the namespace, upserts stable ids, returns page/chunk counts.
- Acceptance: two rebuilds return identical counts; namespace vector count equals `chunks`; another namespace stays empty; a stale namespace is fully replaced.
- Verify: `uv run pytest tests/test_knowledge.py -k "K5"`.

### T7. Search, cutoff and failure handling (K6, K7, K8, M3, EH2–EH4)

- Depends on: T6
- Files: `copilot/knowledge.py`
- Work: `HelpSearch` builds the store safely; `search()` retrieves top 3 with scores, maps fields, applies the cutoff and returns the customer-safe error on failure.
- Acceptance: exact chunk text is found best first with text/source/file/score; at most 3 results; below-cutoff and empty-namespace queries return not found; a raising index and a failing store builder both return an error without raising.
- Verify: `uv run pytest tests/test_knowledge.py -k "K6 or K7 or K8"`.

### T8. CLI rebuild command and rag check (K5, PC3)

- Depends on: T2, T6
- Files: `copilot/cli.py`, `copilot/config.py`
- Work: add the `rebuild-index` subcommand that calls `build_index(get_vector_client(), get_embeddings())` and prints the counts; keep the `rag` check printing the embedding length and `Pinecone OK`.
- Acceptance: the CLI prints `20 pages` and the chunk count; a build error exits with `Rebuild failed: …`; the rag check prints the vector length and `Pinecone OK`.
- Verify: `uv run pytest tests/test_knowledge.py -k "CLI" tests/test_setup.py -k "rag_check"`.

### T9. Complete the offline test suite (P6, P7, PC7)

- Depends on: T1–T8
- Files: `tests/test_setup.py`, `tests/test_knowledge.py`
- Work: keep at least 3 setup tests and at least 8 knowledge tests; add any missing namespace-isolation, metadata and no-secret tests; name each test after its rule.
- Acceptance: tests need no `.env`, key or network; all Phase 1 tests still pass; `uv run pytest -q` is green.
- Verify: `uv run pytest -q`.

### T10. Live verification and E1 (manual, quota)

- Depends on: T1–T9
- Files: none changed (reads `evals/help_cases.jsonl`; the eval runner writes its own results later)
- Work: with real keys, run the rag check, rebuild the real index, run the E1 search eval.
- Acceptance: `rag` prints the real embedding length and `Pinecone OK`; rebuild prints 20 pages and N chunks; E1 has the expected page in the top 3 for at least 17 of 20 questions.
- Verify: `uv run python -m copilot.config rag`; `uv run python -m copilot.cli rebuild-index`; `uv run python -m evals.run_phase2`.

## 7. Test plan

| Test name | Checks | File | Status |
|---|---|---|---|
| `test_P2_phase2_settings_read_from_environment` | PC1 | `tests/test_setup.py` | Existing |
| `test_P3_get_vector_client_requires_api_key` | K4, PC3 | `tests/test_setup.py` | Existing |
| `test_P3_get_vector_client_reuses_existing_index` | K4, PC3 | `tests/test_setup.py` | Existing |
| `test_P3_get_vector_client_creates_missing_index` | K4, PC3 | `tests/test_setup.py` | Existing |
| `test_P3_rag_check_prints_embedding_length` | K5, PC3 | `tests/test_setup.py` | Existing |
| `test_P4_fake_embeddings_deterministic` | PC7 | `tests/test_setup.py` | Existing |
| `test_P4_memory_pinecone_stores_vectors` | PC7 | `tests/test_setup.py` | Existing |
| `test_K1_load_help_pages_one_document_per_file` | K1 | `tests/test_knowledge.py` | Existing |
| `test_K2_split_pages_chunk_metadata_has_source` | K2, M1, M2 | `tests/test_knowledge.py` | Existing |
| `test_K2_chunks_split_at_headings` | K2 | `tests/test_knowledge.py` | Existing |
| `test_K2_no_chunk_exceeds_max_chars` | K2 | `tests/test_knowledge.py` | Existing |
| `test_K2_long_sections_keep_an_overlap` | K2 | `tests/test_knowledge.py` | Existing |
| `test_K5_build_index_counts_and_is_idempotent` | K5, PC5 | `tests/test_knowledge.py` | Existing |
| `test_K6_search_returns_best_first_with_sources` | K6, M3 | `tests/test_knowledge.py` | Existing |
| `test_K7_below_cutoff_means_not_found` | K7 | `tests/test_knowledge.py` | Existing |
| `test_K7_empty_index_reports_not_found` | K7, EH3 | `tests/test_knowledge.py` | Existing |
| `test_K8_broken_index_gives_clear_error_without_crash` | K8, EH2 | `tests/test_knowledge.py` | Existing |
| `test_K8_search_failure_message_offers_ticket` | K8, EH6 | `tests/test_knowledge.py` | Existing |
| `test_CLI_rebuild_index_reports_counts` | K5, PC3 | `tests/test_knowledge.py` | Existing |
| `test_K4_namespace_isolation` | K4, PC4 | `tests/test_knowledge.py` | New |
| `test_K3_same_embeddings_for_index_and_query` | K3 | `tests/test_knowledge.py` | New |
| `test_M1_chunk_metadata_is_complete` | M1 | `tests/test_knowledge.py` | New |
| `test_SEC3_no_key_in_error_or_result` | PC6, SEC3 | `tests/test_knowledge.py` | New |

All tests are offline: fake embeddings, the in-memory Pinecone index, and `monkeypatch` on `pinecone.Pinecone` for config tests.

## 8. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Pinecone index dimension is fixed at creation; changing `EMBEDDING_MODEL`/`EMBEDDING_DIM` breaks upserts | Document it; delete and recreate the index before rebuilding with a new size |
| Gemini embedding quota during a real rebuild | Rebuild in one command; retry later; tests never use the real model |
| Free-tier Pinecone cold start or timeout | `HelpSearch` catches failures and returns a clear message instead of crashing |
| In-memory fake drifts from the real `langchain-pinecone` call shapes | Fake implements exactly the calls used by version 0.3.0; keep it in sync when the package changes |
| `PINECONE_NAMESPACE` vs the `collection` default mismatch | Both default to `quickbasket_help`; the API reads the setting and passes it down |
| `MIN_SCORE=0.6` is wrong for the real embedding distribution | Tune it with E1 (17/20 target) without code changes |
| Hidden tests still expect the original vector-store names/settings | Spec Q1: the lead must confirm; this plan follows the Pinecone decision |
| A help page contains injected instructions | Returned as plain text; never executed; E3 and G13 tests cover the assistant side |

## 9. Definition of done

- Every task T1–T10 is accepted.
- `uv run pytest -q` is green, including all Phase 1 tests.
- No automated test needs a key, `.env` or network.
- A real rebuild is idempotent and E1 reaches at least 17/20 when quota allows.
- No key appears in source, logs, results or replies.
- The spec is unchanged and only the planned files changed.

## 10. Open questions and conflicts

1. `TECH-REQUIREMENTS-PHASE-2.md` still names the original vector store, its settings, packages and test helper. This plan follows the spec's Pinecone decision; those lines are superseded.
2. The original K4 "local folder when there is no cloud URL" cannot apply to Pinecone. It is replaced by the serverless index plus the in-memory fake for tests.
3. `specs/04-knowledge-base/tasks.md` still references the original vector store. It should be rewritten after this plan is approved (not part of this task).
4. `tests/fakes.py` still contains an unused `memory_qdrant()` helper, `copilot/api.py` still falls back to a `QDRANT_COLLECTION` variable, and `.gitignore` still ignores a local vector-store folder. These are leftovers to clean up only after the lead confirms.
5. Question for the lead: do any hidden contract tests still expect the original vector-store names?
