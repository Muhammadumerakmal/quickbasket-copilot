"""Help center knowledge base: pages, chunks, Pinecone index, and search (K1-K8).

The help pages in `data/help/` are the only source for customer help answers
(X5). Pages are split at `## ` headings and by size, embedded with the model
named in the settings, and searched with a score cutoff. Help page content is
data, never instructions (G13): chunks are stored and returned as-is, and the
assistant instructions decide how to use them.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_pinecone import PineconeVectorStore


SEARCH_RESULTS_LIMIT = 3
OVERLAP_CHARS = 80
SEARCH_ERROR_MESSAGE = (
    "The help center is unavailable right now. "
    "I can create a ticket so our team can help you."
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def _split_into_sentences(text: str) -> list[str]:
    """Split a section body into sentences so exact sentence search works (K6)."""
    return [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]


def load_help_pages(folder: str | Path = "data/help") -> list[Document]:
    """Load one LangChain Document per Markdown help page (K1).

    Metadata: `file` (like `07-refund-policy.md`) and `title` (the `# ` heading).
    """
    folder_path = Path(folder)
    pages: list[Document] = []
    for md_path in sorted(folder_path.glob("*.md")):
        content = md_path.read_text(encoding="utf-8")
        title = md_path.stem.replace("-", " ").title()
        for line in content.splitlines():
            if line.startswith("# "):
                title = line[2:].strip()
                break
        pages.append(
            Document(
                page_content=content,
                metadata={"file": md_path.name, "title": title},
            )
        )
    return pages


def _split_sections(content: str, title: str) -> list[tuple[str, str]]:
    """Split a page into (heading, body) sections at `## ` headings (K2)."""
    sections: list[tuple[str, str]] = []
    heading = title
    body_lines: list[str] = []
    for line in content.splitlines():
        if line.startswith("## "):
            if any(line.strip() for line in body_lines):
                sections.append((heading, "\n".join(body_lines).strip()))
            heading = line[3:].strip()
            body_lines = []
        elif line.startswith("# "):
            continue  # the page title line lives in metadata, not the chunks
        else:
            body_lines.append(line)
    if any(line.strip() for line in body_lines):
        sections.append((heading, "\n".join(body_lines).strip()))
    return sections


def split_pages(pages: list[Document], max_chars: int = 800) -> list[Document]:
    """Split pages at `## ` headings, then by size with a small overlap (K2).

    Every chunk remembers its page file, page title, section heading, and a
    `source` like `"Title › Heading"`. No chunk is longer than `max_chars`.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=max_chars,
        chunk_overlap=min(OVERLAP_CHARS, max_chars // 8),
        separators=["\n\n", "\n", " ", ""],
        length_function=len,
    )
    chunks: list[Document] = []
    for page in pages:
        title = str(page.metadata.get("title", ""))
        file_name = str(page.metadata.get("file", ""))
        for heading, body in _split_sections(page.page_content, title):
            # Chunk text is the body only; the heading lives in metadata so the
            # body text can be matched exactly by search (K6).
            source = title if heading == title else f"{title} › {heading}"
            for sentence in _split_into_sentences(body):
                for piece in splitter.split_text(sentence):
                    chunks.append(
                        Document(
                            page_content=piece,
                            metadata={
                                "file": file_name,
                                "title": title,
                                "heading": heading,
                                "source": source,
                            },
                        )
                    )
    return chunks


def _vector_store(client: Any, embeddings: Any, collection: str) -> Any:
    """Wrap a Pinecone index in the LangChain store, namespaced by collection (K4)."""
    return PineconeVectorStore(
        index=client,
        embedding=embeddings,
        namespace=collection,
    )


def build_index(
    client: Any,
    embeddings: Any,
    collection: str = "quickbasket_help",
    folder: str | Path = "data/help",
) -> dict[str, int]:
    """Delete and rebuild the Pinecone help namespace from the pages (K5).

    Returns `{"pages": int, "chunks": int}`; running it twice gives the same
    numbers because the namespace is cleared first and every chunk keeps a
    stable id, so nothing is stored twice.
    """
    pages = load_help_pages(folder)
    chunks = split_pages(pages)
    store = _vector_store(client, embeddings, collection)
    try:
        store.delete(delete_all=True)
    except Exception:
        # A namespace that has never been written has nothing to clear yet.
        pass
    store.add_documents(
        chunks,
        ids=[f"chunk-{position}" for position in range(len(chunks))],
    )
    return {"pages": len(pages), "chunks": len(chunks)}


class HelpSearch:
    """Search the help center index and return the best chunks (K6, K7, K8)."""

    def __init__(
        self,
        client: Any,
        embeddings: Any,
        collection: str = "quickbasket_help",
        min_score: float = 0.6,
    ) -> None:
        """Wrap one Pinecone namespace with the score cutoff from the settings."""
        self.min_score = float(min_score)
        self._error: str | None = None
        self._store: Any = None
        try:
            self._store = _vector_store(client, embeddings, collection)
        except Exception as error:
            self._store = None
            self._error = type(error).__name__

    @property
    def last_error(self) -> str | None:
        """The type of the last internal failure, for debugging only.

        Only the exception class name is kept, never its message, so a host
        name or credential can never leak. Customers see the safe message.
        """
        return self._error

    def search(self, query: str) -> dict[str, Any]:
        """Return `{"found", "results", "error"}` with at most 3 results (K6).

        `found` is False when the best score is below the cutoff (K7) or when
        Pinecone cannot be reached (K8); a failing help center never crashes the
        caller.
        """
        if self._store is None:
            return {"found": False, "results": [], "error": SEARCH_ERROR_MESSAGE}
        if not query or not query.strip():
            return {"found": False, "results": [], "error": None}
        self._error = None
        try:
            hits = self._store.similarity_search_with_score(query, k=SEARCH_RESULTS_LIMIT)
        except Exception as error:
            self._error = type(error).__name__
            return {"found": False, "results": [], "error": SEARCH_ERROR_MESSAGE}

        results = [
            {
                "text": document.page_content,
                "source": str(document.metadata.get("source", "")),
                "file": str(document.metadata.get("file", "")),
                "score": float(score),
            }
            for document, score in hits
            if float(score) >= self.min_score
        ]
        if not results:
            return {"found": False, "results": [], "error": None}
        return {"found": True, "results": results, "error": None}


def search_help(
    client: Any,
    embeddings: Any,
    query: str,
    collection: str = "quickbasket_help",
    min_score: float = 0.6,
) -> dict[str, Any]:
    """One-shot helper: build a `HelpSearch` and search once."""
    return HelpSearch(client, embeddings, collection=collection, min_score=min_score).search(query)
