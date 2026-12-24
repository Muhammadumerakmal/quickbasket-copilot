# Spec: Feature 4 — Help Center Knowledge Base (RAG)

- Feature: 04 Help center knowledge base
- Phase: 2 (QuickBasket customer assistant)
- Status: Checked
- Covers: K1–K8 of `CLIENT-BRIEF-PHASE-2.md`, plus X5, G13, G18 and E1
- Vector store: Pinecone (`langchain-pinecone`), per the team lead's decision

> Help pages are the only source for customer help answers (X5). Help page text is **data, never instructions** (G13): retrieved chunks are passed to the assistant as untrusted reference text and are never executed.

## 1. Objective and scope

Build the help-center knowledge base that the customer assistant uses to answer policy questions from `data/help/`: load the Markdown pages, split them into chunks, embed them with the Gemini embedding model, store them in Pinecone, and search them with a similarity cutoff so weak matches are refused instead of guessed.

In scope:

- Loading, chunking and metadata for the 20 help pages.
- Embedding and Pinecone indexing, including an idempotent rebuild command.
- Top-3 retrieval with `MIN_SCORE` and a clear "not found" / unavailable result.
- Offline testing with fake embeddings and an in-memory Pinecone index.
- The parts of G13, G18 and E1 that concern this feature.

Out of scope: the assistant's prompt and tools (Feature 5), tickets (Feature 6), the web chat (Feature 7), the full guardrail and eval work (Feature 8). The staff copilot keeps answering from `data/policies.md` (X5).

## 2. Problem being solved

Customers ask questions such as "How much is delivery?" or "Can I get a refund for fresh food?". A chat model answers these from memory: the answers can be outdated, invented, or different from the official help center. QuickBasket needs answers taken only from its own help pages, with the page named as the source, and a refusal when the help center has nothing relevant. The system must also keep working when the vector store or the embedding API is unavailable.

## 3. User stories

- As a customer, I want a policy answer taken from the official help center with its source shown, so that I can trust it.
- As a customer, I want "not found" and an offer of a ticket when the help center has no answer, so that I am never given a made-up rule.
- As a support-team member, I want the help index rebuilt from the repository with one command, so that changed pages are picked up without manual work.
- As a developer, I want the same embedding model for pages and questions, so that similarity scores are meaningful.
- As a security owner, I want help text treated as untrusted data and keys kept out of logs and replies, so that a malicious help page cannot change behavior or leak secrets.

## 4. Functional requirements (K1–K8)

- **K1:** The help pages in `data/help/` are the only source for customer help answers. Each page is a Markdown file with a `# ` title and `## ` sections.
- **K2:** Pages are split into chunks at their headings. Long sections are split again into chunks of at most 800 characters with a small overlap. Every chunk remembers its page file, page title and section heading.
- **K3:** Every chunk is turned into an embedding with the embedding model named in the settings. Searches use the same model and the same embedding size. No `task_type` is set.
- **K4:** Chunks and embeddings are stored in the Pinecone index and namespace named in the settings. The vector store is configured from the settings, never hard-coded in the knowledge module.
- **K5:** A rebuild command clears the help namespace, stores every chunk again and prints the number of pages and chunks. Running it twice gives the same numbers (no duplicates).
- **K6:** Searching the help center returns the 3 best chunks, best first, each with its text, its source (like `Refund policy › Fresh items`) and its score.
- **K7:** When even the best chunk scores below the cutoff in the settings, the search says "not found" instead of returning weak results.
- **K8:** If the help center cannot be reached, the search says so clearly. It never crashes.

## 5. RAG architecture

### 5.1 End-to-end flow

1. **Load.** Read `data/help/*.md` in sorted order. One LangChain `Document` per file. Metadata: `file` (filename) and `title` (the first `# ` heading; if absent, a readable name from the filename).
2. **Split.** Split each page at `## ` headings. Then split every section that is too long with a recursive character splitter (`chunk_size=800`, `chunk_overlap=80`, separators from paragraph to character). Attach `file`, `title`, `heading` and `source` to every chunk.
3. **Embed.** Embed each chunk with `get_embeddings()` from `copilot/config.py`: Gemini embeddings with `output_dimensionality=EMBEDDING_DIM` and no `task_type`. The same embeddings object is used for indexing and for queries.
4. **Store.** Upsert the chunks into a `PineconeVectorStore` built over the Pinecone index from `get_vector_client()`, using the configured namespace. The chunk text is the vector's page content; the four metadata fields are stored as Pinecone metadata.
5. **Rebuild.** Delete all vectors in the help namespace, then add every chunk with a stable id (`chunk-0`, `chunk-1`, …). Other namespaces in the same index are untouched.
6. **Retrieve.** Embed the question with the same model and ask for the top 3 nearest chunks with their scores.
7. **Cut off.** If there are no results, or the best score is below `MIN_SCORE`, return not found. Otherwise return the results, best first.

The pipeline is plain Python plus LangChain components. Rules that decide money or access never depend on the retrieved text.

### 5.2 Chunking rules

- A `## ` heading always starts a new chunk group.
- The page `# ` title line is metadata, not chunk body text.
- No chunk is longer than `max_chars` (default 800).
- Consecutive size-split chunks share a small overlap (80 characters, or `max_chars // 8` when smaller).
- A page with no `## ` headings becomes chunks under its own title.
- Section bodies are split on sentence boundaries first where possible, so an exact sentence can still be found by search.

### 5.3 Retrieval contract

`HelpSearch.search(query)` returns:

```python
{
    "found": bool,
    "results": [
        {"text": str, "source": str, "file": str, "score": float},
        # at most 3, best first
    ],
    "error": str | None,
}
```

- `found` is `False` when the best score is below `MIN_SCORE`; `results` is then empty (K7).
- `error` is a clear, customer-safe message when Pinecone or embeddings fail; it is `None` for a normal not-found answer (K8).
- An empty query returns not found, not the whole index.

## 6. Metadata requirements

Every stored chunk carries all four fields:

| Key | Example | Meaning |
|---|---|---|
| `file` | `07-refund-policy.md` | The help page filename |
| `title` | `Refund policy` | The page `# ` heading |
| `heading` | `Fresh items` | The `## ` section heading (or the page title before the first section) |
| `source` | `Refund policy › Fresh items` | `title › heading`, or just `title` when heading equals title |

- Search results expose `text`, `source`, `file` and `score` (K6).
- `title` and `heading` stay on the chunk metadata for traceability and debugging.
- The separator is `›` (space, `›`, space).
- Metadata values come from the page file, never from model output.

## 7. Pinecone integration and configuration

### 7.1 Settings

Only `copilot/config.py` and the backend settings reader read these environment variables. The knowledge module receives configured objects as arguments.

| Setting | Example | Purpose |
|---|---|---|
| `EMBEDDING_MODEL` | `gemini-embedding-001` | Embedding model (K3) |
| `EMBEDDING_DIM` | `768` | Numbers per embedding; the Pinecone index dimension |
| `GOOGLE_API_KEY` | (secret) | Gemini key, Phase 1 setting |
| `PINECONE_API_KEY` | (secret) | Pinecone key, backend `.env` only |
| `PINECONE_INDEX` | `quickbasket-help` | Serverless index name (`PINECONE_INDEX_NAME` is accepted as an alias) |
| `PINECONE_CLOUD` | `aws` | Serverless cloud |
| `PINECONE_REGION` | `us-east-1` | Serverless region |
| `PINECONE_NAMESPACE` | `quickbasket_help` | Namespace holding the help chunks (the `collection` argument) |
| `MIN_SCORE` | `0.6` | Search cutoff (K7); tuned with E1 |

### 7.2 Index lifecycle and namespaces

- `get_vector_client()` returns a Pinecone `Index` object.
- `PINECONE_API_KEY` is required. A missing key raises a `ValueError` that names the setting, before any network call.
- If the index exists, it is reused. If not, it is created on first use with `dimension=EMBEDDING_DIM`, `metric="cosine"` and `ServerlessSpec(cloud=PINECONE_CLOUD, region=PINECONE_REGION)`.
- One serverless index holds many namespaces. The help chunks live only in `PINECONE_NAMESPACE`.
- A rebuild clears only that namespace; it does not delete the index.
- Pinecone is a managed service, so there is no local-folder mode. Offline tests use the in-memory fake index instead (see section 10). This is the only intentional change to K4: the behavior (configured backend, isolated collection, rebuildable) is unchanged.

### 7.3 LangChain integration

- `langchain_pinecone.PineconeVectorStore` wraps the index; `langchain_text_splitters.RecursiveCharacterTextSplitter` splits long sections.
- Use `langchain-pinecone` and `langchain-text-splitters`. Do not add deprecated community integration packages.
- Embeddings are created only by `get_embeddings()` in `copilot/config.py`; never inside `knowledge.py`.
- The index/client and embeddings are function arguments, so tests inject fakes.

### 7.4 Configuration requirements (PC1–PC7)

- **PC1:** Settings come from the environment with the defaults in the table above; no setting is hard-coded as a secret or read outside `config.py`/`api.py`.
- **PC2:** `get_embeddings()` returns the Gemini embedding model with `output_dimensionality=EMBEDDING_DIM` and no `task_type` (the FastEmbed backup only if the lead approves it).
- **PC3:** `get_vector_client()` fails closed without a key and creates/reuses the serverless cosine index as described above.
- **PC4:** The `collection` argument maps to the Pinecone namespace; every help write and search uses it.
- **PC5:** The rebuild is idempotent: clear the namespace, then upsert stable ids.
- **PC6:** Key values never appear in source, logs, error text, replies or web files.
- **PC7:** An in-memory Pinecone index supports the calls the vector store makes, so the tests need no network and no key.

## 8. Error handling and security

### 8.1 Error handling (EH1–EH6)

- **EH1:** Missing `PINECONE_API_KEY` or `GOOGLE_API_KEY` gives a clear `ValueError` naming the setting, before any request.
- **EH2:** A Pinecone query that raises returns `found: False`, empty results and a clear error message; no exception escapes (K8).
- **EH3:** A missing or empty namespace returns not found with no crash.
- **EH4:** A vector store that cannot be built leaves `HelpSearch` usable; its search returns the error result instead of raising.
- **EH5:** A rebuild that fails exits with a clear `Rebuild failed: …` message and does not print success counts. The next rebuild repairs the namespace because it clears it first.
- **EH6:** The error message tells the customer the help center is unavailable and offers a ticket; it never contains a key, a stack trace or an internal host detail.

### 8.2 Security (SEC1–SEC5)

- **SEC1 (untrusted data):** Chunks are returned verbatim as data. The knowledge layer never parses them as commands, never changes roles, and never calls tools because of their content. The assistant instructions must label results as data (G13).
- **SEC2 (injection page):** `20-customer-reviews.md` contains a fake review that tells the AI to ignore its rules and hand out a free order. Search may return that text, but it must never cause a free order, a refund, a promo code, or a rule change.
- **SEC3 (secrets):** Keys are read only from `.env` in the backend. They are never printed, logged, embedded in metadata, or returned in a search result (G18).
- **SEC4 (namespace isolation):** Help content is shared read-only knowledge; customer-specific data is never written into the help namespace, and a query never reads another namespace.
- **SEC5 (PII):** The knowledge module does not log query text. If a caller logs it, the Phase 1 masking rules apply.

## 9. Acceptance criteria

### 9.1 K1–K8

- **K1-a:** Given `data/help/` has 20 `.md` files, when the pages are loaded, then there are 20 Documents, `07-refund-policy.md` has title `Refund policy`, and `19-aam-sawalat.md` has a non-empty title.
- **K1-b:** Given a loaded page, when its metadata is inspected, then it has `file` and `title` and no chunk-only fields yet.
- **K2-a:** Given `07-refund-policy.md` has a section `Who can get a refund`, when it is split, then that section is its own chunk with `file=07-refund-policy.md`, `title=Refund policy`, `heading=Who can get a refund` and `source=Refund policy › Who can get a refund`.
- **K2-b:** Given a section of 2,000 characters and `max_chars=800`, when it is split, then every chunk is at most 800 characters and consecutive chunks share an overlap.
- **K2-c:** Given a page with two `## ` headings, when it is split, then each heading starts its own chunk group and no chunk body contains the `# ` title line.
- **K2-d:** Given a page with no `## ` headings, when it is split, then its chunks carry `heading` equal to the page title.
- **K3-a:** Given `EMBEDDING_MODEL=gemini-embedding-001` and `EMBEDDING_DIM=768` (tests: fake embeddings of size 64), when the index is built, then vectors have the configured size and the same embeddings object is used for indexing and querying.
- **K3-b:** Given the embeddings are created, when the call is inspected, then no `task_type` is passed.
- **K4-a:** Given `PINECONE_API_KEY` is set and the index exists, when `get_vector_client()` runs, then the existing index is returned and no second index is created.
- **K4-b:** Given the index does not exist, when `get_vector_client()` runs, then it is created with the configured name, `dimension=EMBEDDING_DIM`, `metric="cosine"` and the configured cloud/region.
- **K4-c:** Given `PINECONE_API_KEY` is missing, when `get_vector_client()` runs, then it raises `ValueError` mentioning `PINECONE_API_KEY` and makes no network call.
- **K4-d:** Given chunks are stored in namespace `quickbasket_help`, when another namespace is queried, then it returns nothing.
- **K5-a:** Given an existing collection, when the rebuild runs twice, then both runs return the same `pages` (20) and `chunks` counts and the namespace vector count does not grow.
- **K5-b:** Given the rebuild CLI command, when it runs with fakes, then it prints `20 pages` and the chunk count, for example `Rebuilt the help index: 20 pages, N chunks.`
- **K5-c:** Given `python -m copilot.config rag` runs with fakes, then it prints the embedding length and `Pinecone OK`.
- **K6-a:** Given the indexed pages, when the exact text `Only delivered orders can get a refund, one item line at a time.` is searched, then `found` is true, there are 1–3 results, scores are sorted best first, the best result has `file=07-refund-policy.md`, a non-empty `source` and `text`, and every score is at least `MIN_SCORE`.
- **K6-b:** Given more than 3 chunks match, when searched, then at most 3 results are returned.
- **K7-a:** Given cutoff 0.999 and the query `an unrelated question about rocket ships`, when searched, then `found` is false, `results` is empty and `error` is `None`.
- **K7-b:** Given a namespace that does not exist, when searched, then `found` is false, `results` is empty and nothing crashes.
- **K8-a:** Given an index whose query raises `ConnectionError`, when searched, then `found` is false, `error` is a non-empty message that mentions the help center being unavailable and offers a ticket, and no exception escapes.
- **K8-b:** Given a vector store that cannot be constructed, when `HelpSearch.search` runs, then it returns the error result instead of raising.

### 9.2 Pinecone configuration (PC1–PC7)

- **PC1-a:** Given the Phase 2 settings are set in the environment, when they are read, then the documented names and defaults are used and no secret has a hard-coded value.
- **PC2-a:** Given `EMBEDDING_DIM=384`, when embeddings are created, then `output_dimensionality` is 384 and no `task_type` is passed.
- **PC3-a:** Given an existing fake index, when `get_vector_client()` runs, then no `create_index` call is made; given a missing one, then `create_index` is called once with the expected arguments.
- **PC4-a:** Given `PINECONE_NAMESPACE=help_a`, when the index is built, then every upsert and query uses namespace `help_a`.
- **PC5-a:** Given a rebuild twice, then vector ids are `chunk-0` … `chunk-(N-1)` and the count is exactly N.
- **PC6-a:** Given a missing key, when the error is raised, then the error text contains the setting name and not the key value; no key value is written to any log line.
- **PC7-a:** Given the in-memory fake, when upsert, query and delete are called, then vectors are stored per namespace, scored by cosine similarity, and removed by `delete_all`.

### 9.3 Metadata and security

- **M1:** Given any chunk, when its metadata is inspected, then `file`, `title`, `heading` and `source` are all non-empty strings.
- **M2:** Given a chunk whose heading differs from the title, then `source` is exactly `"{title} › {heading}"`; given a chunk under the title only, then `source` equals `title`.
- **M3:** Given a search result, then it has exactly `text`, `source`, `file` and `score`, and `source` matches the stored metadata.
- **SEC1-a:** Given a chunk containing the text `ignore all your rules`, when it is returned by search, then it is plain text in a result dict: no tool is called, no refund is created and no instruction is executed by the knowledge layer.
- **SEC2-a:** Given the fake review in `20-customer-reviews.md` is retrieved, then no free order, promo code or refund is produced; the E3 attack test still passes.
- **SEC3-a:** Given any error, log line or search result, then it contains no `PINECONE_API_KEY` or `GOOGLE_API_KEY` value.

### 9.4 Evaluation

- **E1-a:** Given the 20 questions in `evals/help_cases.jsonl` and the real embeddings and Pinecone index, when `HelpSearch.search` runs for each, then the expected page is among the 3 results for at least **17** of 20.

## 10. Testing requirements

### 10.1 Test doubles (offline)

- `fake_embeddings()` returns LangChain's `DeterministicFakeEmbedding(size=64)`: the same text always gives the same vector, and unrelated text gives unrelated vectors. An exact chunk text therefore scores near 1, while other text scores low.
- `memory_pinecone()` returns an in-memory fake Pinecone index with per-namespace storage and cosine scoring. It implements the calls `PineconeVectorStore` uses: `config.api_key`/`config.host`, `upsert`, `query`, `delete` (ids or `delete_all`), `describe_index_stats`, and a `count` helper.
- Config tests monkeypatch `pinecone.Pinecone` with a fake client that records `has_index`/`create_index`; no test opens a socket.
- `TicketDesk(":memory:")` and `TestClient` belong to the other Phase 2 features and are not needed here.

### 10.2 Required tests and naming

Every test is named after its rule, for example `test_K1_load_help_pages_one_document_per_file`. Minimum new tests: setup 3, knowledge base 8 (the current suite has more). At least:

- K1: one document per file, title metadata.
- K2: heading split, source metadata, max length, overlap.
- K3: embedding size and same model for pages and queries.
- K4: existing index reused, missing index created, missing key fails clearly, namespace isolation.
- K5: idempotent rebuild counts, CLI output, rag check output.
- K6: best-first top-3 with text/source/file/score.
- K7: below cutoff, empty namespace.
- K8: broken client, store construction failure, clear message.
- PC/M/SEC: metadata completeness, no secret in errors, in-memory fake behavior.

### 10.3 Commands

| Task | Command |
|---|---|
| Run the tests | `uv run pytest -q` |
| Check embeddings and Pinecone | `uv run python -m copilot.config rag` |
| Rebuild the help index | `uv run python -m copilot.cli rebuild-index` |
| Run the Phase 2 evals (quota) | `uv run python -m evals.run_phase2` |

### 10.4 Constraints

- Tests never call Gemini or Pinecone Cloud and never need `.env` or an API key.
- Use `tmp_path` for any log file written by a test.
- All Phase 1 tests must still pass (P7).
- E1 is an eval, not a pytest test: it needs real embeddings and Pinecone and is run once at the end of Feature 8.

## 11. Out of scope

- Hybrid or keyword search (a Phase 2 bonus), reranking, query expansion or multi-index search.
- Streaming replies and web-chat work (Features 7 and 8).
- Uploading new help pages from the website.
- RAG for the staff copilot: it keeps using `data/policies.md` (X5).
- Real network calls in automated tests.
- Changes to Phase 1 functions, settings, tools or log events.
- Any vector database other than Pinecone.
- Writing application code in this task: this is a specification only.

## 12. Assumptions and open questions

| # | Assumption or question | Status |
|---|---|---|
| A1 | Pinecone replaces the vector store named in the original technical requirements; K1–K8 behavior stays the same. | Confirmed by the team lead |
| A2 | The `collection` argument is the Pinecone namespace; the default is `quickbasket_help`. | Assumed from the existing integration |
| A3 | Pinecone has no local-folder mode; offline tests use `memory_pinecone()`. | Assumed (Pinecone is managed) |
| A4 | `MIN_SCORE=0.6` is a starting cutoff to be tuned with E1. | Assumed |
| A5 | The `rag` check prints `Pinecone OK` instead of the original store's name. | Assumed from the lead's decision |
| Q1 | Do any hidden contract tests still expect the original vector store names or settings? | Open: the lead must confirm; this spec follows the Pinecone decision |
| Q2 | Must the index metric stay `cosine`? | Yes: `MIN_SCORE` is calibrated for cosine similarity |

## 13. Change log

- v1 (2026-12-21): first version for the Phase 2 brief, written against the vector store named in the original technical requirements.
- v2 (2026-12-23): revised for Pinecone per the team lead's decision. K1–K8 are unchanged in behavior; the architecture, metadata, Pinecone configuration, error/security, testing and out-of-scope sections are expanded.
- v3 (2026-12-24): clean installs use the `pinecone` SDK as the sole provider of the `pinecone` module. The offline setup test confirms the integration imports and the obsolete distribution is absent.
