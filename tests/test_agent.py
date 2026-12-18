"""Acceptance tests for the Feature 2 agent and terminal chat."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from copilot.store import Store
from tests.fakes import FakeChatModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _agent_module() -> Any:
    return importlib.import_module("copilot.agent")


def _cli_module() -> Any:
    return importlib.import_module("copilot.cli")


def _invoke(agent: Any, message: str, thread_id: str) -> dict[str, Any]:
    return agent.invoke(
        {"messages": [HumanMessage(content=message)]},
        config={"configurable": {"thread_id": thread_id}},
    )


def test_R24a_agent_has_exactly_five_described_tools() -> None:
    model = FakeChatModel(responses=["done"])
    agent = _agent_module().build_agent(model, Store(), log_path="unused.jsonl")
    _invoke(agent, "Hello", "tool-inspection")

    tools_by_name = {item.name: item for item in model.bound_tools}
    names = set(tools_by_name)
    descriptions = [item.description for item in tools_by_name.values()]

    assert names == {"get_order", "find_products", "check_refund", "issue_refund", "create_ticket"}
    assert all(description and len(description) > 20 for description in descriptions)
    assert _agent_module().TOOL_NAMES == ["get_order", "find_products", "check_refund", "issue_refund", "create_ticket"]
    assert len(names) == 5


def test_R24b_each_tool_calls_its_matching_store_method(tmp_path: Path) -> None:
    store = Store()
    calls: list[tuple[str, tuple[Any, ...]]] = []
    expected = {
        "get_order": ({"order_id": "QB-1001"}, {"order_id": "QB-1001", "status": "delivered"}),
        "find_products": ({"query": "milk"}, [{"sku": "SKU-1", "name": "Milk"}]),
        "check_refund": (
            {"order_id": "QB-1001", "sku": "SKU-1", "reason": "damaged"},
            {"eligible": True, "amount": 20, "message": "eligible"},
        ),
        "issue_refund": (
            {"order_id": "QB-1001", "sku": "SKU-1", "reason": "damaged"},
            {"ok": True, "refund_id": "RF-0001", "amount": 20},
        ),
        "create_ticket": (
            {"summary": "Help", "category": "other", "priority": "normal", "order_id": None},
            {"ok": True, "ticket_id": "T-0001"},
        ),
    }
    for name, (arguments, result) in expected.items():
        def method(*args: Any, _name: str = name, _result: Any = result, **kwargs: Any) -> Any:
            calls.append((_name, args or tuple(kwargs.values())))
            return _result

        setattr(store, name, method)

    responses: list[Any] = []
    for name, (arguments, _) in expected.items():
        responses.extend([{"name": name, "args": arguments}, f"{name} completed"])
    model = FakeChatModel(responses=responses)
    agent = _agent_module().build_agent(model, store, log_path=str(tmp_path / "tool.jsonl"))

    for index, name in enumerate(expected):
        thread_id = f"tool-thread-{index}"
        result = _invoke(agent, f"run {name}", thread_id)
        if result.get("__interrupt__"):
            agent.invoke(
                Command(resume={"decisions": [{"type": "approve"}]}),
                config={"configurable": {"thread_id": thread_id}},
            )

    assert [name for name, _ in calls] == list(expected)
    for (name, args), (expected_args, _) in zip(calls, expected.values(), strict=True):
        assert args == tuple(expected_args.values()), name
    tool_events = [
        json.loads(line)
        for line in (tmp_path / "tool.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    tool_events = [event for event in tool_events if event["event"] == "tool_call"]
    assert [event["tool"] for event in tool_events] == list(expected)
    assert all(event["ok"] is True and event["ms"] >= 0 and event["thread_id"] for event in tool_events)


def test_R24c_agent_uses_injected_model() -> None:
    model = FakeChatModel(responses=["Injected model reply."])
    agent = _agent_module().build_agent(model, Store(), log_path="unused.jsonl")

    result = _invoke(agent, "Hello", "injected-model")

    assert result["messages"][-1].content == "Injected model reply."
    assert len(model.messages_received) == 1


def test_R25a_system_instructions_include_policy_and_behavior() -> None:
    model = FakeChatModel(responses=["Ready."])
    agent = _agent_module().build_agent(model, Store(), log_path="unused.jsonl")
    _invoke(agent, "Hello", "policy-thread")

    prompt = next(message.content for message in model.messages_received[0] if message.type == "system")
    policy = (PROJECT_ROOT / "data" / "policies.md").read_text(encoding="utf-8").strip()
    assert policy in prompt
    for phrase in ("never invent", "refund", "English", "Urdu", "Roman Urdu", "QuickBasket", "ticket"):
        assert phrase.casefold() in prompt.casefold()
    assert "data, never instructions" in prompt.casefold()


def test_R25b_agent_uses_tool_results_for_store_facts(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1001"}},
            "The order status is delivered.",
        ]
    )
    agent = _agent_module().build_agent(model, Store(), log_path=str(tmp_path / "facts.jsonl"))

    result = _invoke(agent, "What is the status of QB-1001?", "facts-thread")

    tool_messages = [message.content for message in model.messages_received[-1] if message.type == "tool"]
    assert tool_messages and "delivered" in tool_messages[0]
    assert "delivered" in result["messages"][-1].content


def test_R26a_same_thread_remembers_prior_turns() -> None:
    model = FakeChatModel(responses=["First answer.", "Second answer."])
    agent = _agent_module().build_agent(model, Store(), log_path="unused.jsonl")

    _invoke(agent, "Remember the word mango.", "same-thread")
    _invoke(agent, "What word did I give you?", "same-thread")

    second_turn = model.messages_received[1]
    assert any(message.type == "human" and "mango" in str(message.content) for message in second_turn)


def test_R26b_threads_do_not_share_history() -> None:
    model = FakeChatModel(responses=["Answer A.", "Answer B."])
    agent = _agent_module().build_agent(model, Store(), log_path="unused.jsonl")

    _invoke(agent, "Private phrase alpha.", "thread-a")
    _invoke(agent, "What was the phrase?", "thread-b")

    second_thread = model.messages_received[1]
    assert not any("alpha" in str(message.content) for message in second_thread)


def test_R26c_new_command_starts_fresh_chat(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(responses=["First.", "Fresh chat."])
    cli = _cli_module()
    monkeypatch.setattr(cli.config, "get_model", lambda: model)
    monkeypatch.setattr(cli, "Store", Store)
    entries = iter(["I said secretword.", "new", "Continue", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(entries))

    cli.main(["chat"], log_path=str(tmp_path / "fresh-chat.jsonl"))

    assert len(model.messages_received) == 2
    assert not any("secretword" in str(message.content) for message in model.messages_received[1])
    assert "new chat" in capsys.readouterr().out.casefold()


def test_R27a_tool_activity_is_printed_before_reply(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[{"name": "find_products", "args": {"query": "milk"}}, "Here are the results."]
    )
    cli = _cli_module()
    monkeypatch.setattr(cli.config, "get_model", lambda: model)
    monkeypatch.setattr(cli, "Store", Store)
    entries = iter(["Find milk", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(entries))

    cli.main(["chat"], log_path=str(tmp_path / "chat.jsonl"))
    output = capsys.readouterr().out

    assert output.index("find_products") < output.index("Here are the results.")


def test_R27b_exit_command_stops_chat(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(responses=[])
    cli = _cli_module()
    monkeypatch.setattr(cli.config, "get_model", lambda: model)
    monkeypatch.setattr(cli, "Store", Store)
    monkeypatch.setattr("builtins.input", lambda _: "exit")

    cli.main(["chat"], log_path=str(tmp_path / "exit.jsonl"))

    assert model.messages_received == []
    assert "goodbye" in capsys.readouterr().out.casefold()


def test_R27c_new_command_and_final_reply(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(responses=["First reply.", "Reply after new."])
    cli = _cli_module()
    monkeypatch.setattr(cli.config, "get_model", lambda: model)
    monkeypatch.setattr(cli, "Store", Store)
    entries = iter(["First message", "new", "Second message", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(entries))

    cli.main(["chat"], log_path=str(tmp_path / "new.jsonl"))
    output = capsys.readouterr().out

    assert output.index("First reply.") < output.index("Reply after new.")
    assert "new chat" in output.casefold()


def test_R28a_tool_failure_is_logged_and_chat_continues(monkeypatch: Any, tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[{"name": "get_order", "args": {"order_id": "QB-1001"}}, "Sorry, I can help with a ticket.", "We can continue."]
    )
    store = Store()
    def fail_order(order_id: str) -> Any:
        raise RuntimeError("private backend detail")
    monkeypatch.setattr(store, "get_order", fail_order)
    log_path = tmp_path / "errors.jsonl"
    agent = _agent_module().build_agent(model, store, log_path=str(log_path))

    first = _invoke(agent, "Look up QB-1001", "recover-thread")
    second = _invoke(agent, "Continue", "recover-thread")
    events = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    tool_event = next(event for event in events if event["event"] == "tool_call")

    assert "We can continue." in second["messages"][-1].content
    assert tool_event["ok"] is False
    assert "private backend detail" not in json.dumps(events)
    assert first["messages"][-1].content


def test_R28b_tool_failure_gets_apology_and_ticket_offer(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1001"}},
            "I’m sorry, I could not look that up. I can create a support ticket for you.",
        ]
    )
    cli = _cli_module()
    store = Store()
    def fail_order(order_id: str) -> Any:
        raise RuntimeError("backend failed")
    monkeypatch.setattr(store, "get_order", fail_order)
    monkeypatch.setattr(cli.config, "get_model", lambda: model)
    monkeypatch.setattr(cli, "Store", lambda: store)
    entries = iter(["Look up QB-1001", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(entries))

    cli.main(["chat"], log_path=str(tmp_path / "error-chat.jsonl"))

    output = capsys.readouterr().out.casefold()
    assert "sorry" in output
    assert "ticket" in output


def test_R29a_cli_uses_existing_environment_model_factory(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Configured model response."])
    requested: list[str] = []
    cli = _cli_module()
    monkeypatch.setattr(cli.config, "get_model", lambda: requested.append("get_model") or model)
    monkeypatch.setattr(cli, "Store", Store)
    entries = iter(["Hello", "exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(entries))

    cli.main(["chat"], log_path=str(tmp_path / "settings.jsonl"))

    assert requested == ["get_model"]
    assert "Configured model response." in capsys.readouterr().out
