"""Scripted chat model for network-free tests using LangChain agents."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field, PrivateAttr


class FakeChatModel(BaseChatModel):
    """Return scripted text or tool calls and record every received message list."""

    responses: list[str | dict[str, Any]]
    messages_received: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[Any] = Field(default_factory=list)
    _response_index: int = PrivateAttr(default=0)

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
