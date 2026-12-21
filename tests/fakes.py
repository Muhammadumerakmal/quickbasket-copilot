"""Scripted chat model for network-free tests using LangChain agents."""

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


def memory_qdrant() -> Any:
    """Return an in-memory Qdrant client for network-free RAG tests (P4)."""
    from qdrant_client import QdrantClient

    return QdrantClient(":memory:")
