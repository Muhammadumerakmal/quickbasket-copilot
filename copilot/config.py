"""Environment-backed model configuration for the QuickBasket copilot."""

import os
from typing import Any

from dotenv import load_dotenv
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI

from copilot.tracing import configure_tracing


load_dotenv()

MODEL_REQUEST_TIMEOUT_SECONDS = 30.0


def store_today() -> str:
    """Return the configured store date, defaulting to the client brief's date."""
    return os.getenv("STORE_TODAY", "2026-12-21").strip()


def _embedding_settings() -> tuple[str, int]:
    """Read and validate the embedding model name and vector size."""
    model_setting = os.getenv("EMBEDDING_MODEL", "gemini-embedding-001").strip()
    if not model_setting:
        raise ValueError("EMBEDDING_MODEL is missing. Use gemini-embedding-001 or fastembed:MODEL.")
    dim_text = os.getenv("EMBEDDING_DIM", "768").strip()
    try:
        dim = int(dim_text)
    except ValueError as error:
        raise ValueError(
            "EMBEDDING_DIM must be an integer (768 for Gemini, 384 for FastEmbed)."
        ) from error
    if dim <= 0:
        raise ValueError("EMBEDDING_DIM must be a positive integer.")
    return model_setting, dim


def get_embeddings() -> Any:
    """Build the embedding model named in the settings (K3).

    Gemini embeddings use `output_dimensionality=EMBEDDING_DIM` and no task
    type: LangChain already marks documents and queries correctly. The
    `fastembed:` prefix selects the local FastEmbed backup, called directly
    (never langchain-community).
    """
    model_setting, dim = _embedding_settings()
    if model_setting.startswith("fastembed:"):
        from copilot.fastembed_embeddings import FastEmbedEmbeddings

        return FastEmbedEmbeddings(model_name=model_setting.removeprefix("fastembed:"))

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing. Add it to your local .env file.")
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=model_setting,
        google_api_key=api_key,
        output_dimensionality=dim,
    )


def get_vector_client() -> Any:
    """Return the Qdrant client chosen by the settings (K4).

    A non-empty `QDRANT_URL` selects Qdrant Cloud with `QDRANT_API_KEY`;
    an empty one selects the local folder at `QDRANT_PATH`.
    """
    from qdrant_client import QdrantClient

    url = os.getenv("QDRANT_URL", "").strip()
    if url:
        api_key = os.getenv("QDRANT_API_KEY", "").strip() or None
        return QdrantClient(url=url, api_key=api_key)
    path = os.getenv("QDRANT_PATH", "qdrant_data").strip() or "qdrant_data"
    return QdrantClient(path=path)


def get_model() -> ChatGoogleGenerativeAI:
    """Build the configured Gemini chat model with retries and request limiting."""
    configure_tracing()
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise ValueError("GOOGLE_API_KEY is missing. Add it to your local .env file.")

    model_setting = os.getenv("MODEL", "").strip()
    provider, separator, model_name = model_setting.partition(":")
    if not separator or provider != "google_genai" or not model_name.strip():
        raise ValueError(
            "MODEL is missing or invalid. Use the format google_genai:MODEL-NAME."
        )

    requests_per_minute_text = os.getenv("REQUESTS_PER_MINUTE", "").strip()
    try:
        requests_per_minute = int(requests_per_minute_text)
    except ValueError as error:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.") from error
    if requests_per_minute <= 0:
        raise ValueError("REQUESTS_PER_MINUTE must be a positive integer.")

    rate_limiter = InMemoryRateLimiter(
        requests_per_second=requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )
    return ChatGoogleGenerativeAI(
        model=model_name.strip(),
        google_api_key=api_key,
        max_retries=2,
        request_timeout=MODEL_REQUEST_TIMEOUT_SECONDS,
        rate_limiter=rate_limiter,
    )


def main() -> None:
    """Make one live model call when this module is run directly (S5)."""
    response = get_model().invoke("Reply with a short QuickBasket setup confirmation.")
    print(response.content)


def rag_main() -> None:
    """Check embeddings and Qdrant when run as `python -m copilot.config rag` (P3)."""
    embeddings = get_embeddings()
    vector = embeddings.embed_query("How much is the delivery fee?")
    print(len(vector))
    client = get_vector_client()
    try:
        client.get_collections()
        print("Qdrant OK")
    finally:
        client.close()


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "rag":
        rag_main()
    else:
        main()
