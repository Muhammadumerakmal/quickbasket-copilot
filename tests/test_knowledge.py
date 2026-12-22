"""Feature 4 knowledge base tests: offline via fake embeddings and in-memory Pinecone."""

from typing import Any

from langchain_core.documents import Document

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


