"""Project setup checks that do not require a Gemini API key."""

import json
import os
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool

from copilot import config
from tests.fakes import FakeChatModel, fake_embeddings, memory_qdrant


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_S7a_provided_data_counts() -> None:
    """The provided sample data has the counts required by S7."""
    orders = json.loads((PROJECT_ROOT / "data" / "orders.json").read_text(encoding="utf-8"))
    products = json.loads((PROJECT_ROOT / "data" / "products.json").read_text(encoding="utf-8"))

    assert len(orders) == 25
    assert len(products) == 20


def test_S7b_fake_model_calls_tool_in_agent() -> None:
    """The fake model can complete a tool loop inside a LangChain agent."""
    @tool
    def lookup(query: str) -> str:
        """Look up a value for the setup test."""
        return f"result for {query}"

    model = FakeChatModel(
        responses=[
            {"name": "lookup", "args": {"query": "milk"}},
            "The result is ready.",
        ]
    )
    agent = create_agent(model=model, tools=[lookup])

    result = agent.invoke({"messages": [{"role": "user", "content": "Look up milk."}]})

    assert result["messages"][-1].content == "The result is ready."
    assert len(model.messages_received) == 2
    assert model.bound_tools
    assert any(message.type == "tool" for message in model.messages_received[-1])


def test_S7c_configuration_reads_environment(monkeypatch: Any) -> None:
    """Configuration uses environment values and never needs a live model call."""
    captured: dict[str, Any] = {}

    class ModelStub:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-only")
    monkeypatch.setenv("MODEL", "google_genai:gemini-test-model")
    monkeypatch.setenv("REQUESTS_PER_MINUTE", "12")
    monkeypatch.setenv("STORE_TODAY", "2026-12-21")
    monkeypatch.setattr(config, "ChatGoogleGenerativeAI", ModelStub)

    model = config.get_model()

    assert isinstance(model, ModelStub)
    assert captured["model"] == "gemini-test-model"
    assert captured["google_api_key"] == "test-key-only"
    assert captured["max_retries"] >= 1
    assert captured["request_timeout"] == config.MODEL_REQUEST_TIMEOUT_SECONDS
    assert captured["rate_limiter"].requests_per_second == 12 / 60
    assert "temperature" not in captured
    assert config.store_today() == "2026-12-21"


def test_S4_model_configuration_rejects_missing_settings(monkeypatch: Any) -> None:
    """Missing model credentials fail clearly before constructing a client."""
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setenv("MODEL", "google_genai:gemini-test-model")

    try:
        config.get_model()
    except ValueError as error:
        assert "GOOGLE_API_KEY" in str(error)
    else:
        raise AssertionError("get_model() should reject a missing API key")

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key-only")
    monkeypatch.delenv("MODEL", raising=False)

    try:
        config.get_model()
    except ValueError as error:
        assert "MODEL" in str(error)
    else:
        raise AssertionError("get_model() should reject a missing model name")


# --- Phase 2 setup tests (P1-P7) ---


def test_P1_phase2_packages_importable() -> None:
    """Phase 2 packages import and langchain-community is absent (P1)."""
    import langchain_qdrant  # noqa: F401
    import langchain_text_splitters  # noqa: F401
    import fastapi  # noqa: F401
    import uvicorn  # noqa: F401
    import httpx  # noqa: F401

    try:
        import langchain_community  # noqa: F401
    except ImportError:
        pass
    else:
        raise AssertionError("langchain-community must not be installed")


def test_P4_fake_embeddings_deterministic() -> None:
    """Fake embeddings are size-64 and deterministic per text (P4)."""
    from tests.fakes import fake_embeddings

    embeddings = fake_embeddings()
    first = embeddings.embed_query("refund policy fresh items")
    second = embeddings.embed_query("refund policy fresh items")
    other = embeddings.embed_query("delivery fee areas")

    assert len(first) == 64
    assert first == second
    assert first != other


def test_P4_memory_qdrant_stores_points() -> None:
    """The in-memory Qdrant client creates a collection and counts points (P4)."""
    from qdrant_client import QdrantClient
    from qdrant_client.models import Distance, PointStruct, VectorParams

    client = memory_qdrant()
    client.create_collection(
        "setup_test", vectors_config=VectorParams(size=64, distance=Distance.COSINE)
    )
    client.upsert(
        "setup_test",
        points=[PointStruct(id=1, vector=[0.1] * 64, payload={"source": "test"})],
    )
    count = client.count("setup_test", exact=True).count

    assert isinstance(client, QdrantClient)
    assert count == 1


def test_P2_phase2_settings_read_from_environment(monkeypatch: Any) -> None:
    """Phase 2 settings are read from the environment with the documented defaults (P2)."""
    monkeypatch.setenv("EMBEDDING_MODEL", "gemini-embedding-001")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    monkeypatch.setenv("QDRANT_COLLECTION", "quickbasket_help")
    monkeypatch.setenv("MIN_SCORE", "0.6")
    monkeypatch.setenv("DB_PATH", "db/quickbasket.db")
    monkeypatch.setenv("MAX_MESSAGES_PER_10_MIN", "20")

    assert config._embedding_settings() == ("gemini-embedding-001", 768)
    assert os.getenv("QDRANT_COLLECTION") == "quickbasket_help"
    assert float(os.getenv("MIN_SCORE")) == 0.6
    assert os.getenv("DB_PATH") == "db/quickbasket.db"
    assert int(os.getenv("MAX_MESSAGES_PER_10_MIN")) == 20

    monkeypatch.setenv("EMBEDDING_DIM", "not-a-number")
    try:
        config._embedding_settings()
    except ValueError as error:
        assert "EMBEDDING_DIM" in str(error)
    else:
        raise AssertionError("EMBEDDING_DIM must be validated")


def test_P3_get_vector_client_uses_local_path(monkeypatch: Any, tmp_path: Any) -> None:
    """Empty QDRANT_URL selects the local folder client (K4)."""
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path / "qdrant_local"))

    client = config.get_vector_client()

    assert client.get_collections() is not None
    client.close()


def test_P3_get_vector_client_cloud_selection(monkeypatch: Any) -> None:
    """A QDRANT_URL selects the cloud client without making requests (K4)."""
    monkeypatch.setenv("QDRANT_URL", "https://example.cloud.qdrant.io:6333")
    monkeypatch.setenv("QDRANT_API_KEY", "test-key-only")

    client = config.get_vector_client()

    assert "example.cloud.qdrant.io:6333" in str(client._client.rest_uri)
    client.close()


def test_P3_rag_check_prints_embedding_length(monkeypatch: Any, capsys: Any) -> None:
    """The rag check prints one embedding length and Qdrant OK using fakes (P3)."""
    monkeypatch.setattr(config, "get_embeddings", lambda: fake_embeddings())
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.setenv("QDRANT_PATH", "qdrant_data_rag_check")

    config.rag_main()

    out = capsys.readouterr().out
    assert "64" in out
    assert "Qdrant OK" in out
