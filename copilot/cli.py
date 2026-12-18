"""Staff-facing terminal chat and log commands."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage

from copilot import config
from copilot.agent import build_agent
from copilot.logs import log_event, summarize_logs
from copilot.store import Store


DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")


def _message_text(content: Any) -> str:
    """Convert a LangChain message content value to displayable text."""
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, default=str)


def _print_recent(path: Path, limit: int, output_fn: Callable[[str], None]) -> None:
    """Print the newest valid log records as readable JSON objects."""
    if limit < 1 or not path.exists():
        output_fn("No log records.")
        return
    valid_records: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict):
                valid_records.append(record)
    except OSError:
        output_fn("No log records.")
        return
    for record in valid_records[-limit:]:
        output_fn(json.dumps(record, ensure_ascii=False, indent=2))


def _run_chat(
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
    log_path: Path,
) -> None:
    """Run the interactive support loop using configured model and store."""
    model = config.get_model()
    agent = build_agent(model, Store(), log_path=log_path)
    thread_id = str(uuid4())
    output_fn("QuickBasket support chat. Type 'new' for a new chat or 'exit' to quit.")

    while True:
        try:
            message = input_fn("You: ")
        except EOFError:
            output_fn("Goodbye.")
            return
        command = message.strip().casefold()
        if command == "exit":
            output_fn("Goodbye.")
            return
        if command == "new":
            thread_id = str(uuid4())
            output_fn("Starting a new chat.")
            continue

        log_event(
            log_path,
            "message_in",
            thread_id=thread_id,
            text=message,
            chars=len(message),
        )
        final_text = ""
        try:
            updates = agent.stream(
                {"messages": [{"role": "user", "content": message}]},
                config={"configurable": {"thread_id": thread_id}},
                stream_mode="updates",
            )
            for update in updates:
                for node_update in update.values():
                    messages = node_update.get("messages", []) if isinstance(node_update, dict) else []
                    for response in messages:
                        if isinstance(response, AIMessage):
                            for call in response.tool_calls:
                                output_fn(f"Using tool: {call['name']}")
                            text = _message_text(response.content)
                            if text:
                                final_text = text
                        elif isinstance(response, ToolMessage):
                            continue
            if not final_text:
                final_text = "I’m sorry, I could not complete that response. Please try again or create a support ticket."
        except Exception:
            log_event(
                log_path,
                "error",
                level="ERROR",
                thread_id=thread_id,
                where="chat",
                error="Chat turn failed.",
            )
            final_text = "I’m sorry, something went wrong. I can create a support ticket for you. Please try again."

        log_event(log_path, "message_out", thread_id=thread_id, text=final_text)
        output_fn(f"QuickBasket: {final_text}")


def main(
    argv: Sequence[str] | None = None,
    *,
    input_fn: Callable[[str], str] | None = None,
    output_fn: Callable[[str], None] | None = None,
    log_path: str | Path | None = None,
) -> None:
    """Run `chat`, `logs`, or `logs --last N` from the terminal."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    read_input = input if input_fn is None else input_fn
    write_output = print if output_fn is None else output_fn
    resolved_log_path = DEFAULT_LOG_PATH if log_path is None else Path(log_path)

    if not arguments or arguments[0] == "chat":
        _run_chat(read_input, write_output, resolved_log_path)
        return
    if arguments[0] == "logs":
        if len(arguments) == 1:
            write_output(json.dumps(summarize_logs(resolved_log_path), ensure_ascii=False, indent=2))
            return
        if len(arguments) == 3 and arguments[1] == "--last":
            try:
                limit = int(arguments[2])
            except ValueError as error:
                raise SystemExit("logs --last requires an integer count") from error
            _print_recent(resolved_log_path, limit, write_output)
            return
    raise SystemExit("Usage: python -m copilot.cli chat | logs [--last N]")


if __name__ == "__main__":
    main()
