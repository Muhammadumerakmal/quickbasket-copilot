"""Environment-backed model configuration for the QuickBasket copilot."""

import os
from typing import Any

from dotenv import load_dotenv
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI

from copilot.tracing import configure_tracing


load_dotenv()

MODEL_REQUEST_TIMEOUT_SECONDS = 30.0


class _ModelSettingsError(ValueError):
    """An invalid local chat model setting with a safe command-line message."""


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
    """Return the Pinecone index chosen by the settings (K4).

    `PINECONE_API_KEY` is required. The index named by `PINECONE_INDEX` is
    created on first use with the embedding dimension from the settings and
    the `PINECONE_CLOUD`/`PINECONE_REGION` deployment.
    """
    from pinecone import Pinecone, ServerlessSpec

    api_key = os.getenv("PINECONE_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "PINECONE_API_KEY is missing. Add it to your local .env file."
        )
    index_name = (
        os.getenv("PINECONE_INDEX", "").strip()
        or os.getenv("PINECONE_INDEX_NAME", "").strip()
        or "quickbasket-help"
    )
    cloud = os.getenv("PINECONE_CLOUD", "aws").strip() or "aws"
    region = os.getenv("PINECONE_REGION", "us-east-1").strip() or "us-east-1"
    dimension = _embedding_settings()[1]

    client = Pinecone(api_key=api_key)
    if not client.has_index(index_name):
        client.create_index(
            name=index_name,
            dimension=dimension,
            metric="cosine",
            spec=ServerlessSpec(cloud=cloud, region=region),
        )
    return client.Index(index_name)


def get_model() -> ChatGoogleGenerativeAI:
    """Build the configured Gemini chat model with retries and request limiting."""
    configure_tracing()
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise _ModelSettingsError("GOOGLE_API_KEY is missing. Add it to your local .env file.")

    model_setting = os.getenv("MODEL", "").strip()
    provider, separator, model_name = model_setting.partition(":")
    if not separator or provider != "google_genai" or not model_name.strip():
        raise _ModelSettingsError(
            "MODEL is missing or invalid. Use the format google_genai:MODEL-NAME."
        )

    requests_per_minute_text = os.getenv("REQUESTS_PER_MINUTE", "").strip()
    try:
        requests_per_minute = int(requests_per_minute_text)
    except ValueError as error:
        raise _ModelSettingsError("REQUESTS_PER_MINUTE must be a positive integer.") from error
    if requests_per_minute <= 0:
        raise _ModelSettingsError("REQUESTS_PER_MINUTE must be a positive integer.")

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
    try:
        model = get_model()
    except _ModelSettingsError as error:
        raise SystemExit(str(error)) from None
    response = model.invoke("Reply with a short QuickBasket setup confirmation.")
    print(response.content)


def rag_main() -> None:
    """Check embeddings and the vector store when run as `python -m copilot.config rag` (P3)."""
    embeddings = get_embeddings()
    vector = embeddings.embed_query("How much is the delivery fee?")
    print(len(vector))
    client = get_vector_client()
    close = getattr(client, "close", None)
    if callable(close):
        close()
    print("Pinecone OK")


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "rag":
        rag_main()
    else:
        main()
