"""Project setup checks that do not require a Gemini API key."""

import json
from pathlib import Path
from typing import Any

from langchain.agents import create_agent
from langchain.tools import tool

from copilot import config
from tests.fakes import FakeChatModel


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
