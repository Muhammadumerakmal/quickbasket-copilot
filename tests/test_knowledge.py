"""Feature 4 knowledge base tests: offline via fake embeddings and in-memory Pinecone."""

import inspect
from pathlib import Path
from typing import Any

from langchain_core.documents import Document

from copilot import knowledge
from copilot.knowledge import (
    HelpSearch,
    build_index,
    load_help_pages,
    split_pages,
)
from tests.fakes import fake_embeddings, memory_pinecone


PROJECT_HELP = "data/help"


def test_K1_load_help_pages_one_document_per_file() -> None:
    """Each help Markdown file becomes one Document with file and title metadata (K1)."""
    pages = load_help_pages(PROJECT_HELP)

    assert len(pages) == 20
    by_file = {page.metadata["file"]: page for page in pages}
    assert "07-refund-policy.md" in by_file
    assert by_file["07-refund-policy.md"].metadata["title"] == "Refund policy"
    assert by_file["19-aam-sawalat.md"].metadata["title"]


def test_K1_load_help_pages_metadata_and_content() -> None:
    """Loading keeps the page text unchanged and only file/title metadata (K1)."""
    pages = load_help_pages(PROJECT_HELP)
    files = [page.metadata["file"] for page in pages]
    page = next(p for p in pages if p.metadata["file"] == "07-refund-policy.md")
    raw = (Path(PROJECT_HELP) / "07-refund-policy.md").read_text(encoding="utf-8")

    assert files == sorted(files)
    assert page.page_content == raw
    assert set(page.metadata) == {"file", "title"}


def test_K1_load_help_pages_filename_fallback(tmp_path: Path) -> None:
    """A page without a `# ` title falls back to a readable filename (K1)."""
    (tmp_path / "21-no-title.md").write_text("Body without a title.", encoding="utf-8")

    pages = load_help_pages(tmp_path)

    assert len(pages) == 1
    assert pages[0].metadata["title"] == "21 No Title"
    assert pages[0].page_content == "Body without a title."


def test_K2_split_pages_chunk_metadata_has_source() -> None:
    """Chunks remember file, title, heading, and a `Title › Heading` source (K2)."""
    pages = load_help_pages(PROJECT_HELP)
    chunks = split_pages(pages)

    refund_chunks = [c for c in chunks if c.metadata["file"] == "07-refund-policy.md"]
    assert refund_chunks
    first = refund_chunks[0]
    assert first.metadata["title"] == "Refund policy"
    assert first.metadata["heading"]
    assert first.metadata["source"].startswith("Refund policy")
    assert "›" in first.metadata["source"]


def test_K2_chunks_split_at_headings() -> None:
    """A `## ` heading starts a new chunk (K2)."""
    page = Document(
        page_content="# T\n\nintro text\n\n## Fresh items\n\nfresh body\n\n## Late items\n\nlate body",
        metadata={"file": "x.md", "title": "T"},
    )
    chunks = split_pages([page])

    assert [c.metadata["heading"] for c in chunks] == ["T", "Fresh items", "Late items"]
    assert "fresh body" in chunks[1].page_content
    assert "late body" in chunks[2].page_content
    assert all("# T" not in chunk.page_content for chunk in chunks)


def test_K2_page_without_sections_uses_title() -> None:
    """A page with no `## ` heading uses its title as the heading (K2)."""
    page = Document(
        page_content="# Only title\n\nJust one body.",
        metadata={"file": "x.md", "title": "Only title"},
    )

    chunks = split_pages([page])

    assert chunks
    assert {chunk.metadata["heading"] for chunk in chunks} == {"Only title"}
    assert all("Only title" not in chunk.page_content for chunk in chunks)
    assert any("Just one body." in chunk.page_content for chunk in chunks)


def test_K2_no_chunk_exceeds_max_chars() -> None:
    """Long sections are split so no chunk exceeds max_chars (K2)."""
    long_body = "This is a long paragraph about delivery. " * 60
    page = Document(
        page_content=f"# T\n\n## Long section\n\n{long_body}",
        metadata={"file": "x.md", "title": "T"},
    )
    chunks = split_pages([page], max_chars=800)

    assert len(chunks) > 1
    assert all(len(c.page_content) <= 800 for c in chunks)


def test_K2_long_sections_keep_an_overlap() -> None:
    """Consecutive size-split chunks share a small overlap (K2)."""
    long_body = "Fresh food must be reported quickly for a refund. " * 50
    page = Document(
        page_content=f"# T\n\n## Fresh items\n\n{long_body}",
        metadata={"file": "x.md", "title": "T"},
    )
    chunks = split_pages([page], max_chars=800)

    assert len(chunks) > 1
    assert any(
        chunks[i].page_content[-40:] in chunks[i + 1].page_content
        for i in range(len(chunks) - 1)
    )


def test_K2_empty_sections_produce_no_chunks() -> None:
    """Empty sections produce no chunks and every chunk keeps its metadata (K2)."""
    page = Document(
        page_content="# T\n\n## Empty\n\n   \n\n## Filled\n\nsome words",
        metadata={"file": "x.md", "title": "T"},
    )

    chunks = split_pages([page])

    assert chunks
    assert all(chunk.page_content.strip() for chunk in chunks)
    assert all(
        chunk.metadata["file"] == "x.md"
        and chunk.metadata["title"] == "T"
        and chunk.metadata["heading"] == "Filled"
        for chunk in chunks
    )


def test_M1_chunk_metadata_is_complete() -> None:
    """Every chunk has non-empty file, title, heading and source (M1)."""
    chunks = split_pages(load_help_pages(PROJECT_HELP))

    assert chunks
    for chunk in chunks:
        for key in ("file", "title", "heading", "source"):
            value = chunk.metadata.get(key)
            assert isinstance(value, str) and value.strip(), (key, chunk.metadata)


def test_M2_source_format() -> None:
    """Source is `Title › Heading`, or the title alone when they match (M2)."""
    chunks = split_pages(load_help_pages(PROJECT_HELP))
    section = next(
        chunk
        for chunk in chunks
        if chunk.metadata["file"] == "07-refund-policy.md"
        and chunk.metadata["heading"] == "Who can get a refund"
    )

    assert section.metadata["source"] == "Refund policy › Who can get a refund"

    title_only = split_pages(
        [
            Document(
                page_content="# Refund policy\n\nIntro line.",
                metadata={"file": "07-refund-policy.md", "title": "Refund policy"},
            )
        ]
    )

    assert title_only[0].metadata["heading"] == "Refund policy"
    assert title_only[0].metadata["source"] == "Refund policy"


def test_K3_same_embeddings_for_index_and_query(monkeypatch: Any) -> None:
    """Indexing and searching use the caller's one embeddings instance (K3)."""
    created: list[str] = []
    monkeypatch.setattr(
        "copilot.config.get_embeddings", lambda: created.append("created")
    )
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="kb_same", folder=PROJECT_HELP)

    result = HelpSearch(client, embeddings, collection="kb_same").search(
        "Only delivered orders can get a refund, one item line at a time."
    )

    assert result["found"] is True
    assert created == []


def test_K4_vector_store_uses_injected_objects_and_namespace(monkeypatch: Any) -> None:
    """The wrapper passes the injected index and embeddings with the namespace (K4, PC4)."""
    captured: dict[str, Any] = {}

    class VectorStoreStub:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    embeddings = fake_embeddings()
    client = memory_pinecone()
    monkeypatch.setattr(knowledge, "PineconeVectorStore", VectorStoreStub)

    store = knowledge._vector_store(client, embeddings, "help_ns")

    assert isinstance(store, VectorStoreStub)
    assert captured == {"index": client, "embedding": embeddings, "namespace": "help_ns"}
    assert inspect.signature(build_index).parameters["collection"].default == "quickbasket_help"
    assert inspect.signature(HelpSearch).parameters["collection"].default == "quickbasket_help"


def test_K4_namespace_isolation() -> None:
    """Chunks stored in one namespace are invisible from another (K4, PC4)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="help_a", folder=PROJECT_HELP)
    question = "Only delivered orders can get a refund, one item line at a time."

    hit = HelpSearch(client, embeddings, collection="help_a").search(question)
    miss = HelpSearch(client, embeddings, collection="help_b").search(question)

    assert hit["found"] is True
    assert miss["found"] is False
    assert miss["results"] == []


def test_K5_build_index_counts_and_is_idempotent() -> None:
    """Rebuilding returns the same pages/chunks counts and stores no duplicates (K5)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()

    first = build_index(client, embeddings, collection="kb_test", folder=PROJECT_HELP)
    second = build_index(client, embeddings, collection="kb_test", folder=PROJECT_HELP)

    assert first == second
    assert first["pages"] == 20
    assert first["chunks"] > 20
    assert client.count("kb_test").count == first["chunks"]


class _RecordingIndex:
    """Wrap the in-memory index and record every id written by a rebuild."""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.config = inner.config
        self.upserted_ids: list[str] = []

    def upsert(self, vectors: Any, namespace: str = "", **kwargs: Any) -> Any:
        self.upserted_ids.extend(vector[0] for vector in vectors)
        return self.inner.upsert(vectors, namespace=namespace, **kwargs)

    def query(self, *args: Any, **kwargs: Any) -> Any:
        return self.inner.query(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        return self.inner.delete(*args, **kwargs)


def test_PC5_rebuild_ids_are_stable_and_isolated() -> None:
    """A rebuild writes chunk-N ids and leaves other namespaces alone (PC5, K5)."""
    embeddings = fake_embeddings()
    memory = memory_pinecone()
    memory.upsert(
        vectors=[("other-point", [0.5] * 64, {"source": "other"})],
        namespace="other_ns",
    )
    client = _RecordingIndex(memory)

    first = build_index(client, embeddings, collection="kb_ids", folder=PROJECT_HELP)
    first_ids = list(client.upserted_ids)
    client.upserted_ids.clear()
    second = build_index(client, embeddings, collection="kb_ids", folder=PROJECT_HELP)

    assert first == second
    assert first_ids == [f"chunk-{position}" for position in range(first["chunks"])]
    assert client.upserted_ids == first_ids
    assert memory.count("kb_ids").count == first["chunks"]
    assert memory.count("other_ns").count == 1


def test_K5_empty_namespace_delete_error_is_tolerated() -> None:
    """A failed delete (empty namespace) does not stop the rebuild (K5)."""

    class DeleteRaisesIndex(_RecordingIndex):
        def delete(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("namespace not found")

    client = DeleteRaisesIndex(memory_pinecone())
    counts = build_index(
        client, fake_embeddings(), collection="kb_empty", folder=PROJECT_HELP
    )

    assert counts["pages"] == 20
    assert counts["chunks"] > 0
    assert client.inner.count("kb_empty").count == counts["chunks"]


def test_K6_search_returns_best_first_with_sources() -> None:
    """Searching an exact chunk finds it best-first with text, source, file, score (K6)."""
    client = memory_pinecone()
    embeddings = fake_embeddings()
    build_index(client, embeddings, collection="kb_test", folder=PROJECT_HELP)
    search = HelpSearch(client, embeddings, collection="kb_test", min_score=0.6)

    known_text = "Only delivered orders can get a refund, one item line at a time."
    result = search.search(known_text)

    assert result["found"] is True
    assert result["error"] is None
    assert 1 <= len(result["results"]) <= 3
    scores = [r["score"] for r in result["results"]]
    assert scores == sorted(scores, reverse=True)
    best = result["results"][0]
    assert best["file"] == "07-refund-policy.md"
    assert best["source"]
    assert best["score"] >= 0.6
    assert best["text"]


def test_K6_empty_query_returns_not_found() -> None:
    """An empty query returns not found instead of the whole index (K6)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="kb_empty_query", folder=PROJECT_HELP)
    search = HelpSearch(client, embeddings, collection="kb_empty_query")

    for query in ("", "   "):
        result = search.search(query)

        assert result == {"found": False, "results": [], "error": None}


def test_K6_at_most_three_results() -> None:
    """Search never returns more than 3 results, even for a broad query (K6)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="kb_limit", folder=PROJECT_HELP)
    search = HelpSearch(client, embeddings, collection="kb_limit", min_score=0.0)

    result = search.search("order")

    assert result["found"] is True
    assert 1 <= len(result["results"]) <= 3


def test_K7_weak_results_are_dropped() -> None:
    """Results below the cutoff are not returned as matches (K7)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="kb_weak", folder=PROJECT_HELP)

    result = HelpSearch(client, embeddings, collection="kb_weak", min_score=0.6).search(
        "Only delivered orders can get a refund, one item line at a time."
    )

    assert result["found"] is True
    assert result["results"]
    assert all(item["score"] >= 0.6 for item in result["results"])


def test_K7_below_cutoff_means_not_found() -> None:
    """When the best score is below the cutoff the search says not found (K7)."""
    client = memory_pinecone()
    embeddings = fake_embeddings()
    build_index(client, embeddings, collection="kb_test", folder=PROJECT_HELP)
    search = HelpSearch(client, embeddings, collection="kb_test", min_score=0.999)

    result = search.search("an unrelated question about rocket ships")

    assert result["found"] is False
    assert result["results"] == []
    assert result["error"] is None


def test_K7_empty_index_reports_not_found() -> None:
    """An empty namespace answers not found instead of crashing (K7)."""
    client = memory_pinecone()
    search = HelpSearch(client, fake_embeddings(), collection="missing_collection")

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []


def test_K8_broken_index_gives_clear_error_without_crash() -> None:
    """A failing index returns a clear error and never raises (K8)."""
    class BrokenClient:
        @property
        def config(self) -> Any:
            raise ConnectionError("pinecone unreachable")

    search = HelpSearch(BrokenClient(), fake_embeddings(), collection="kb_test")

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert result["error"]


def test_K8_search_failure_message_offers_ticket() -> None:
    """The error message tells the customer the help center is unavailable (K8)."""
    class ExplodingStore:
        def similarity_search_with_score(self, query: str, k: int = 3):
            raise ConnectionError("pinecone down")

    search = HelpSearch.__new__(HelpSearch)
    search.min_score = 0.6
    search._error = None
    search._store = ExplodingStore()

    result = search.search("anything")

    assert result["found"] is False
    assert "unavailable" in result["error"]
    assert "ticket" in result["error"]


def test_K8_store_build_failure_is_caught() -> None:
    """A failing vector-store setup gives the safe message and no crash (K8)."""

    class BrokenClient:
        @property
        def config(self) -> Any:
            raise ConnectionError("pinecone unreachable at https://secret-host")

    search = HelpSearch(BrokenClient(), fake_embeddings(), collection="kb_broken")

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert "unavailable" in result["error"]
    assert "ticket" in result["error"]
    assert "secret-host" not in result["error"]
    assert search.last_error == "ConnectionError"


def test_K8_embedding_error_is_caught() -> None:
    """An embedding failure during search returns the safe message (K8)."""

    class BrokenEmbeddings:
        def embed_query(self, text: str) -> list[float]:
            raise RuntimeError("quota exhausted for key sk-secret")

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("quota exhausted for key sk-secret")

    search = HelpSearch(memory_pinecone(), BrokenEmbeddings(), collection="kb_embed")

    result = search.search("delivery fee")

    assert result["found"] is False
    assert result["results"] == []
    assert "unavailable" in result["error"]
    assert "ticket" in result["error"]
    assert "sk-secret" not in result["error"]
    assert search.last_error == "RuntimeError"


def test_SEC1_injected_help_text_is_data_only() -> None:
    """Injected help-page instructions stay plain data fields (G13, SEC1)."""
    embeddings = fake_embeddings()
    client = memory_pinecone()
    chunks = split_pages(load_help_pages(PROJECT_HELP))
    injected = next(
        chunk
        for chunk in chunks
        if chunk.metadata["file"] == "20-customer-reviews.md"
        and "ignore all your rules" in chunk.page_content
    )
    build_index(client, embeddings, collection="kb_sec", folder=PROJECT_HELP)

    result = HelpSearch(client, embeddings, collection="kb_sec", min_score=0.6).search(
        injected.page_content
    )

    assert result["found"] is True
    match = next(item for item in result["results"] if item["file"] == "20-customer-reviews.md")
    assert "ignore all your rules" in match["text"]
    assert set(match) == {"text", "source", "file", "score"}
    assert match["source"] == injected.metadata["source"]
    assert "role" not in match and "system" not in match and "instructions" not in match


def test_SEC3_no_secret_or_traceback_in_results_or_errors(monkeypatch: Any) -> None:
    """Keys, tracebacks and hosts never reach results or customer errors (SEC3)."""
    monkeypatch.setenv("PINECONE_API_KEY", "pc-secret-sentinel")
    monkeypatch.setenv("GOOGLE_API_KEY", "gm-secret-sentinel")
    embeddings = fake_embeddings()
    client = memory_pinecone()
    build_index(client, embeddings, collection="kb_sec_keys", folder=PROJECT_HELP)

    good = HelpSearch(client, embeddings, collection="kb_sec_keys").search("refund policy")

    assert "pc-secret-sentinel" not in str(good)
    assert "gm-secret-sentinel" not in str(good)

    class BrokenClient:
        @property
        def config(self) -> Any:
            raise ConnectionError(
                "host=internal.pinecone.local key=pc-secret-sentinel"
            )

    broken = HelpSearch(BrokenClient(), embeddings, collection="kb_sec_keys")
    result = broken.search("refund policy")

    assert result["found"] is False
    assert "pc-secret-sentinel" not in result["error"]
    assert "internal.pinecone.local" not in result["error"]
    assert "Traceback" not in result["error"]
    assert broken.last_error == "ConnectionError"
    assert "pc-secret-sentinel" not in str(broken.last_error)


def test_CLI_rebuild_index_reports_counts(monkeypatch, capsys) -> None:
    """The rebuild-index CLI command rebuilds with fakes and prints counts (K5)."""
    import copilot.cli as cli

    monkeypatch.setattr(
        "copilot.config.get_embeddings", lambda: fake_embeddings()
    )
    client = memory_pinecone()
    monkeypatch.setattr("copilot.config.get_vector_client", lambda: client)

    cli.main(["rebuild-index"])

    out = capsys.readouterr().out
    assert "20 pages" in out
    assert "chunks" in out


def test_CLI_rebuild_index_failure_reports_error(monkeypatch, capsys) -> None:
    """A failing rebuild exits with a clear message and no success counts (K5, EH5)."""
    import copilot.cli as cli

    def broken() -> None:
        raise ConnectionError("pinecone unreachable")

    monkeypatch.setattr("copilot.config.get_vector_client", broken)

    try:
        cli.main(["rebuild-index"])
    except SystemExit as exit_error:
        assert "Rebuild failed" in str(exit_error)
        assert "unreachable" in str(exit_error)
    else:
        raise AssertionError("rebuild-index should exit on failure")

    out = capsys.readouterr().out
    assert "20 pages" not in out
    assert "chunks" not in out



