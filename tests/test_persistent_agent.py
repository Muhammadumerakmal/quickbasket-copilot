"""Persistent conversation checkpoint tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langchain_core.messages import HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from copilot.agent import build_agent
from copilot.store import Store
from tests.fakes import FakeChatModel


def test_thread_history_survives_checkpointer_reopen(tmp_path: Path) -> None:
    database_path = tmp_path / "checkpoints.sqlite"

    first_connection = sqlite3.connect(database_path, check_same_thread=False)
    first_saver = SqliteSaver(first_connection)
    first_saver.setup()
    first_model = FakeChatModel(responses=["First answer."])
    first_agent = build_agent(
        first_model,
        Store(),
        checkpointer=first_saver,
        log_path=str(tmp_path / "first.jsonl"),
    )
    first_agent.invoke(
        {"messages": [HumanMessage(content="Remember the word mango.")]},
        config={"configurable": {"thread_id": "persistent-thread"}},
    )
    first_connection.close()

    second_connection = sqlite3.connect(database_path, check_same_thread=False)
    second_saver = SqliteSaver(second_connection)
    second_saver.setup()
    second_model = FakeChatModel(responses=["Second answer."])
    second_agent = build_agent(
        second_model,
        Store(),
        checkpointer=second_saver,
        log_path=str(tmp_path / "second.jsonl"),
    )
    second_agent.invoke(
        {"messages": [HumanMessage(content="What word did I give you?")]},
        config={"configurable": {"thread_id": "persistent-thread"}},
    )

    prior_messages = second_model.messages_received[0]
    assert any(
        message.type == "human" and "mango" in str(message.content)
        for message in prior_messages
    )
    second_connection.close()