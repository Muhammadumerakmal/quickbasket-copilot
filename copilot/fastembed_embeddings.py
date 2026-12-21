"""Local FastEmbed embeddings (backup only, used when the lead says so).

Called directly through the `fastembed` package — never `langchain-community`.
Install with `uv add fastembed` before selecting
`EMBEDDING_MODEL=fastembed:intfloat/multilingual-e5-small` and
`EMBEDDING_DIM=384`.
"""

from __future__ import annotations

from typing import Any


class FastEmbedEmbeddings:
    """Minimal LangChain-compatible embeddings around `fastembed.TextEmbedding`."""

    def __init__(self, model_name: str = "intfloat/multilingual-e5-small") -> None:
        """Load the local FastEmbed model once for this instance."""
        try:
            from fastembed import TextEmbedding
        except ImportError as error:  # pragma: no cover - environment specific
            raise ValueError(
                "fastembed is not installed. Run `uv add fastembed` to use the "
                "FastEmbed backup embeddings."
            ) from error
        self._model = TextEmbedding(model_name=model_name)
        self.model_name = model_name

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """Embed texts with FastEmbed, tolerating its generator output."""
        return [list(vector) for vector in self._model.embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        """Embed one query text."""
        return self._embed([text])[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of document texts."""
        return self._embed(list(texts))

    def __call__(self, text: str) -> list[float]:
        """Allow plain-call embedding for utilities that expect a callable."""
        return self.embed_query(text)

    def __getattr__(self, name: str) -> Any:
        """Expose nothing else; keep attribute errors clear."""
        raise AttributeError(name)
