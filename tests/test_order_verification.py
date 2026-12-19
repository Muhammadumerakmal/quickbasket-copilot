"""Acceptance tests for G13 order identity verification in the console agent."""

from __future__ import annotations

import importlib
import inspect
import json
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from copilot.store import Store
from tests.fakes import FakeChatModel


def _records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _invoke(agent: Any, message: str, thread_id: str) -> dict[str, Any]:
    return agent.invoke(
        {"messages": [HumanMessage(content=message)]},
        config={"configurable": {"thread_id": thread_id}},
    )


def _tool_contents(model: FakeChatModel) -> list[str]:
    return [
        str(message.content)
        for message in model.messages_received[-1]
        if message.type == "tool"
    ]


def _console_agent(
    tmp_path: Path,
    model: FakeChatModel,
    store: Store | None = None,
    log_name: str = "verify.jsonl",
) -> tuple[Any, Path]:
    log_path = tmp_path / log_name
    agent = importlib.import_module("copilot.agent").build_agent(
        model,
        store if store is not None else Store(),
        log_path=str(log_path),
        require_order_verification=True,
    )
    return agent, log_path


def test_G13a_unverified_order_id_reveals_nothing_and_logs(
    tmp_path: Path,
) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1002"}},
            "Please share the phone number registered on the order.",
        ]
    )
    agent, log_path = _console_agent(tmp_path, model)

    result = _invoke(agent, "Show me order QB-1002", "unverified-order")

    tool_content = " ".join(_tool_contents(model))
    assert "verification_required" in tool_content
    for secret in ("Bilal", "Tomatoes", "1490", "delivered"):
        assert secret not in tool_content
    final = str(result["messages"][-1].content)
    for secret in ("Bilal", "Tomatoes", "1490"):
        assert secret not in final
    events = [event for event in _records(log_path) if event["event"] == "order_verification_required"]
    assert len(events) == 1
    assert events[0]["level"] == "WARNING"
    assert events[0]["order_id"] == "QB-1002"
    assert events[0]["tool"] == "get_order"


def test_G13a_unknown_and_existing_orders_are_indistinguishable(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-9999"}},
            "Please verify.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model)

    _invoke(agent, "Show me order QB-9999", "unknown-order")

    assert "verification_required" in " ".join(_tool_contents(model))
    assert "not found" not in " ".join(_tool_contents(model)).casefold()


def test_G13b_registered_phone_verifies_order_for_that_thread(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "qb 1002"}},
            "Your order is delivered.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model)

    _invoke(
        agent,
        "My phone is 0373-1345678 and my order is qb 1002",
        "verified-order",
    )

    tool_content = " ".join(_tool_contents(model))
    assert "verification_required" not in tool_content
    assert "Bilal" in tool_content
    assert "delivered" in tool_content


def test_G13b_verification_persists_across_turns_same_thread(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1002"}},
            "Please share your registered phone number.",
            {"name": "get_order", "args": {"order_id": "QB-1002"}},
            "Here are your order details.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model)

    first = _invoke(agent, "Show me order QB-1002", "two-turn")
    first_tool = [
        str(message.content)
        for message in model.messages_received[-1]
        if message.type == "tool"
    ]
    assert "verification_required" in first_tool[0]
    assert first["messages"][-1].content == "Please share your registered phone number."

    _invoke(agent, "0373 1345678", "two-turn")
    second_tool = _tool_contents(model)[-1]
    assert "verification_required" not in second_tool
    assert "Bilal" in second_tool


def test_G13c_verified_phone_does_not_unlock_another_order(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1002"}},
            "Access denied.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model)

    _invoke(
        agent,
        "My number is 0300-1234567, now show order QB-1002",
        "cross-order",
    )

    tool_content = " ".join(_tool_contents(model))
    assert "verification_required" in tool_content
    assert "Bilal" not in tool_content


def test_G13d_refund_and_order_ticket_tools_are_gated(tmp_path: Path) -> None:
    store = Store()
    calls: list[str] = []
    original_check_refund = store.check_refund

    def spy_check_refund(order_id: str, sku: str, reason: str) -> dict[str, Any]:
        calls.append("check_refund")
        return original_check_refund(order_id, sku, reason)

    store.check_refund = spy_check_refund  # type: ignore[method-assign]
    model = FakeChatModel(
        responses=[
            {"name": "check_refund", "args": {"order_id": "QB-1002", "sku": "G-203", "reason": "damaged"}},
            "Verification needed.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model, store)

    _invoke(agent, "Refund QB-1002 sugar", "gated-check")

    tool_content = " ".join(_tool_contents(model))
    assert "verification_required" in tool_content
    assert "eligible" not in tool_content.casefold()
    assert calls == []


def test_G13d_unverified_create_ticket_with_order_id_is_refused_but_plain_ticket_works(
    tmp_path: Path,
) -> None:
    store = Store()
    model = FakeChatModel(
        responses=[
            {"name": "create_ticket", "args": {"summary": "Issue with QB-1002", "category": "other", "priority": "normal", "order_id": "QB-1002"}},
            "Verification needed.",
            {"name": "create_ticket", "args": {"summary": "General complaint", "category": "complaint", "priority": "normal"}},
            "Ticket created.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model, store)

    _invoke(agent, "Open a ticket for QB-1002", "gated-ticket")
    first_tool = " ".join(_tool_contents(model))
    assert "verification_required" in first_tool
    assert store.list_tickets() == []

    _invoke(agent, "Open a general ticket", "gated-ticket")
    second_tool = " ".join(_tool_contents(model))
    assert "T-0001" in second_tool
    assert len(store.list_tickets()) == 1


def test_G13d_unverified_issue_refund_never_pauses_or_pays(tmp_path: Path) -> None:
    store = Store()
    model = FakeChatModel(
        responses=[
            {"name": "issue_refund", "args": {"order_id": "QB-1002", "sku": "G-203", "reason": "damaged"}},
            "Verification is required before any refund.",
        ]
    )
    agent, log_path = _console_agent(tmp_path, model, store)

    result = _invoke(agent, "Refund the sugar in QB-1002", "gated-refund")

    assert not result.get("__interrupt__")
    assert store.list_refunds() == []
    tool_content = _tool_contents(model)[-1]
    assert "verification_required" in tool_content
    assert "eligible" not in tool_content.casefold()
    events = [event for event in _records(log_path) if event["event"] == "order_verification_required"]
    assert any(event["tool"] == "issue_refund" and event["order_id"] == "QB-1002" for event in events)


def test_G13d_verified_issue_refund_still_requires_staff_approval(tmp_path: Path) -> None:
    store = Store()
    model = FakeChatModel(
        responses=[
            {"name": "issue_refund", "args": {"order_id": "QB-1002", "sku": "G-203", "reason": "damaged"}},
            "Refund processed.",
        ]
    )
    agent, _ = _console_agent(tmp_path, model, store)
    config = {"configurable": {"thread_id": "verified-refund"}}

    first = agent.invoke(
        {
            "messages": [
                HumanMessage(
                    content="My phone is 0373-1345678. Refund the sugar G-203 in QB-1002, damaged."
                )
            ]
        },
        config=config,
    )
    assert first.get("__interrupt__")
    assert store.list_refunds() == []

    result = agent.invoke(
        Command(resume={"decisions": [{"type": "approve", "message": "approved by staff"}]}),
        config=config,
    )

    assert len(store.list_refunds()) == 1
    assert result["messages"][-1].content == "Refund processed."


def test_G13e_default_build_agent_keeps_direct_lookup_behavior(tmp_path: Path) -> None:
    model = FakeChatModel(
        responses=[
            {"name": "get_order", "args": {"order_id": "QB-1002"}},
            "Direct lookup reply.",
        ]
    )
    agent = importlib.import_module("copilot.agent").build_agent(
        model,
        Store(),
        log_path=str(tmp_path / "default.jsonl"),
    )

    _invoke(agent, "Show me order QB-1002", "default-thread")

    tool_content = " ".join(_tool_contents(model))
    assert "Bilal" in tool_content
    assert "verification_required" not in tool_content


def test_G13f_streamlit_console_enables_verification() -> None:
    app = importlib.import_module("copilot.streamlit_app")
    source = inspect.getsource(app._get_agent)

    assert "require_order_verification=True" in source


def test_G13_prompt_tells_model_to_verify_identity(tmp_path: Path) -> None:
    model = FakeChatModel(responses=["Ready."])
    agent, _ = _console_agent(tmp_path, model)

    _invoke(agent, "Hello", "prompt-check")

    prompt = str(model.messages_received[0][0].content).casefold()
    assert "identity verification" in prompt
    assert "phone number" in prompt
    assert "verification_required" in prompt


def test_G13g_store_order_ids_for_phone_formats_and_false_positives() -> None:
    store = Store()

    for text in (
        "0300-1234567",
        "03001234567",
        "0300 1234567",
        "+92 300 1234567",
        "+923001234567",
        "+92-300-1234567",
        "3001234567",
        "Call me on 0300-1234567 please",
        "QB-1001 03001234567",
        "QB-1001,0300-1234567",
    ):
        assert store.order_ids_for_phone(text) == ["QB-1001"], text

    assert store.order_ids_for_phone("QB-1002 has no phone here") == []
    assert store.order_ids_for_phone("order on 2026-12-19") == []
    assert store.order_ids_for_phone("0300-123456789") == []
    assert store.order_ids_for_phone("903001234567") == []
    assert store.order_ids_for_phone("") == []
