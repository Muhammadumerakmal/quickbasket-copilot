"""Scripted chat model and in-memory vector index for network-free tests."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field, PrivateAttr


class FakeChatModel(BaseChatModel):
    """Return scripted text, tool calls, or structured output without a network."""

    responses: list[str | dict[str, Any]]
    messages_received: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[Any] = Field(default_factory=list)
    structured_responses: list[Any] = Field(default_factory=list)
    structured_schemas: list[Any] = Field(default_factory=list)
    structured_inputs: list[Any] = Field(default_factory=list)
    _response_index: int = PrivateAttr(default=0)
    _structured_index: int = PrivateAttr(default=0)

    def with_structured_output(
        self,
        schema: dict[str, Any] | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> RunnableLambda:
        """Return a runnable that serves the next scripted structured response."""
        del kwargs
        self.structured_schemas.append(schema)

        def parse(value: Any) -> Any:
            self.structured_inputs.append(value)
            if self._structured_index >= len(self.structured_responses):
                raise RuntimeError("FakeChatModel ran out of structured responses.")
            response = self.structured_responses[self._structured_index]
            self._structured_index += 1

            if isinstance(response, BaseModel):
                parsed: Any = response
            elif (
                isinstance(schema, type)
                and issubclass(schema, BaseModel)
                and isinstance(response, dict)
            ):
                parsed = schema(**response)
            else:
                parsed = response

            if include_raw:
                return {
                    "raw": AIMessage(content=""),
                    "parsed": parsed,
                    "parsing_error": None,
                }
            return parsed

        return RunnableLambda(parse)

    @property
    def _llm_type(self) -> str:
        """Identify this model in LangChain traces."""
        return "quickbasket-scripted-fake"

    def bind_tools(
        self,
        tools: Sequence[Any],
        **kwargs: Any,
    ) -> FakeChatModel:
        """Accept LangChain tools so the model can be passed to `create_agent`."""
        del kwargs
        self.bound_tools.extend(tools)
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Return the next scripted response as a LangChain chat result."""
        del stop, run_manager, kwargs
        self.messages_received.append(list(messages))
        if self._response_index >= len(self.responses):
            raise RuntimeError("FakeChatModel ran out of scripted responses.")

        response = self.responses[self._response_index]
        self._response_index += 1
        if isinstance(response, str):
            message = AIMessage(content=response)
        else:
            tool_call = response.get("tool_call", response)
            name = tool_call.get("name")
            arguments = tool_call.get("args", tool_call.get("inputs", {}))
            if not isinstance(name, str) or not isinstance(arguments, dict):
                raise ValueError("A scripted tool call needs a name and argument mapping.")
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": name,
                        "args": arguments,
                        "id": f"fake-tool-call-{self._response_index}",
                        "type": "tool_call",
                    }
                ],
            )

        return ChatResult(generations=[ChatGeneration(message=message)])


def fake_embeddings() -> Any:
    """Return deterministic fake embeddings for network-free RAG tests (P4).

    Same text always yields the same vector and different texts yield
    unrelated vectors, so an exact chunk text scores near 1 while other
    text scores low.
    """
    from langchain_core.embeddings import DeterministicFakeEmbedding

    return DeterministicFakeEmbedding(size=64)


class _PineconeIndexConfig:
    """The `index.config` attributes `PineconeVectorStore` reads on setup."""

    def __init__(self, api_key: str, host: str) -> None:
        self.api_key = api_key
        self.host = host


class _UpsertReceipt:
    """Stand-in for the future `langchain-pinecone` awaits when `async_req=True`."""

    def get(self, timeout: float | None = None) -> None:
        return None


class InMemoryPineconeIndex:
    """In-memory stand-in for a Pinecone index: upsert, query, delete (P4).

    Vectors are stored per namespace, scored with cosine similarity, and kept
    in plain Python, so RAG tests run with no API key and no network.
    """

    def __init__(
        self,
        api_key: str = "test-key",
        host: str = "https://fake.pinecone.io",
    ) -> None:
        self.config = _PineconeIndexConfig(api_key=api_key, host=host)
        self._namespaces: dict[str, dict[str, tuple[list[float], dict[str, Any]]]] = {}

    def upsert(
        self,
        vectors: Sequence[tuple[str, list[float], dict[str, Any]]],
        namespace: str = "",
        async_req: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Store `(id, vector, metadata)` tuples under one namespace."""
        stored = self._namespaces.setdefault(namespace, {})
        for vector_id, vector, metadata in vectors:
            stored[vector_id] = (list(vector), dict(metadata))
        return _UpsertReceipt() if async_req else None

    def query(
        self,
        vector: list[float],
        top_k: int = 4,
        include_metadata: bool = True,
        namespace: str = "",
        filter: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Return the `matches` structure `langchain-pinecone` parses (K6)."""
        stored = self._namespaces.get(namespace, {})
        ranked = sorted(
            (
                (_cosine_similarity(vector, stored_vector), vector_id, metadata)
                for vector_id, (stored_vector, metadata) in stored.items()
            ),
            key=lambda hit: hit[0],
            reverse=True,
        )
        return {
            "matches": [
                {"id": vector_id, "score": score, "metadata": dict(metadata)}
                for score, vector_id, metadata in ranked[:top_k]
            ]
        }

    def delete(
        self,
        ids: list[str] | None = None,
        delete_all: bool = False,
        namespace: str = "",
        filter: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        """Clear a whole namespace or the given ids from it (K5)."""
        if delete_all:
            self._namespaces.pop(namespace, None)
            return
        stored = self._namespaces.get(namespace, {})
        for vector_id in ids or []:
            stored.pop(vector_id, None)

    def describe_index_stats(self) -> dict[str, Any]:
        """Report one namespace per stored vector count."""
        return {
            "namespaces": {
                namespace: {"vector_count": len(vectors)}
                for namespace, vectors in self._namespaces.items()
            }
        }

    def count(self, namespace: str = "", **kwargs: Any) -> Any:
        """Count the vectors in a namespace (test helper for K5)."""
        from types import SimpleNamespace

        return SimpleNamespace(count=len(self._namespaces.get(namespace, {})))


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine similarity in `[0, 1]` for two equally sized fake vectors."""
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def memory_pinecone() -> InMemoryPineconeIndex:
    """Return an in-memory Pinecone index for network-free RAG tests (P4)."""
    return InMemoryPineconeIndex()


def memory_qdrant() -> Any:
    """Return an in-memory Qdrant client for network-free contract checks (P4)."""
    from qdrant_client import QdrantClient

    return QdrantClient(":memory:")
