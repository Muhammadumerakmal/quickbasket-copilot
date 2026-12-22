# Plan: Feature 4 — Help Center Knowledge Base

- Spec: specs/04-knowledge-base/spec.md

## 1. Approach
Load pages as LangChain Documents, split at `## ` headings then by size with an 80-character overlap, and use `langchain-qdrant`'s `QdrantVectorStore` for both indexing (delete + recreate) and search. Config exposes the embedding model and the Qdrant client chosen by settings; tests use the fake embeddings and in-memory client from tests/fakes.py.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| copilot/config.py | changed | adds `get_embeddings()`, `get_vector_client()`, `rag` check (P3) |
| copilot/fastembed_embeddings.py | new | local FastEmbed backup embeddings adapter (only if the lead says so) |
| copilot/knowledge.py | new | `load_help_pages`, `split_pages`, `build_index`, `HelpSearch` |
| copilot/cli.py | changed | `rebuild-index` command |
| tests/fakes.py | changed | `fake_embeddings()`, `memory_qdrant()` (P4) |
| tests/test_setup.py | changed | Phase 2 setup tests (P6) |
| tests/test_knowledge.py | new | K1–K8 tests |

## 3. Data
Qdrant collection `quickbasket_help`; each point payload: `text`, `source` (`"Refund policy › Fresh items"`), `file`, `title`, `heading`.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `get_embeddings()` | settings | embedding model (768-dim Gemini, no task type) | K3 |
| `get_vector_client()` | settings | cloud or local-folder Qdrant client | K4 |
| `load_help_pages(folder)` | folder | Documents with `file`, `title` | K1 |
| `split_pages(pages, max_chars)` | pages | chunks ≤ 800 chars with `file`, `title`, `heading`, `source` | K2 |
| `build_index(client, embeddings, collection, folder)` | | `{"pages", "chunks"}` after delete + recreate | K5 |
| `HelpSearch.search(query)` | text | `{"found", "results", "error"}` | K6, K7, K8 |

## 5. Screens
None (backend feature). The CLI prints "Rebuilt the help index: 20 pages, N chunks."

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| test_P1_phase2_packages_importable | P1 packages, no langchain-community | tests/test_setup.py |
| test_P4_fake_embeddings_deterministic | P4 fakes | tests/test_setup.py |
| test_P4_memory_qdrant_stores_points | P4 fakes | tests/test_setup.py |
| test_P2_phase2_settings_read_from_environment | P2 settings | tests/test_setup.py |
| test_P3_get_vector_client_uses_local_path | K4 local | tests/test_setup.py |
| test_P3_get_vector_client_cloud_selection | K4 cloud | tests/test_setup.py |
| test_P3_rag_check_prints_embedding_length | P3 check | tests/test_setup.py |
| test_K1_load_help_pages_one_document_per_file | K1 | tests/test_knowledge.py |
| test_K2_split_pages_chunk_metadata_has_source | K2 | tests/test_knowledge.py |
| test_K2_chunks_split_at_headings | K2 | tests/test_knowledge.py |
| test_K2_no_chunk_exceeds_max_chars | K2 | tests/test_knowledge.py |
| test_K2_long_sections_keep_an_overlap | K2 | tests/test_knowledge.py |
| test_K5_build_index_counts_and_is_idempotent | K5 | tests/test_knowledge.py |
| test_K6_search_returns_best_first_with_sources | K6 | tests/test_knowledge.py |
| test_K7_below_cutoff_means_not_found | K7 | tests/test_knowledge.py |
| test_K7_empty_index_reports_not_found | K7 | tests/test_knowledge.py |
| test_K8_broken_qdrant_gives_clear_error_without_crash | K8 | tests/test_knowledge.py |
| test_K8_search_failure_message_offers_ticket | K8 | tests/test_knowledge.py |
| test_CLI_rebuild_index_reports_counts | K5 | tests/test_knowledge.py |

## 7. Risks
- Gemini embedding quota during the real rebuild: mitigated by one-command rebuild and local-folder fallback.
- Local Qdrant folder locked by a second process: the error surfaces from the rebuild command with a clear message.
