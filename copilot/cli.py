"""Staff-facing terminal chat and log commands."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command

from copilot import config
from copilot.agent import build_agent
from copilot.logs import log_event, summarize_logs
from copilot.store import Store
from copilot.tickets import TicketDesk, approve_refund_ticket, reject_refund_ticket
from copilot.triage import triage_message


DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")
RATE_LIMIT_REPLY = (
    "I’m sorry, the AI service is temporarily rate-limited. "
    "Please wait a few minutes and try again, or create a support ticket."
)


def _usable_text(value: str) -> str | None:
    """Drop empty or underscore-only content blocks some models emit as filler."""
    cleaned = value.strip()
    if not cleaned or set(cleaned) <= {"_"}:
        return None
    return cleaned


def _message_text(content: Any) -> str:
    """Convert a LangChain message content value to displayable text."""
    if isinstance(content, str):
        return _usable_text(content) or ""
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                text = _usable_text(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                text = _usable_text(block["text"])
            else:
                text = None
            if text:
                parts.append(text)
        return " ".join(parts)
    return _usable_text(str(content)) or ""


def friendly_turn_error(error: Exception) -> str:
    """Map model/service failures to a clear, safe staff-facing reply."""
    probe = f"{type(error).__name__}: {error}".casefold()
    if any(
        marker in probe
        for marker in (
            "429",
            "resource_exhausted",
            "rate limit",
            "ratelimit",
            "quota",
            "resource exhausted",
        )
    ):
        return RATE_LIMIT_REPLY
    return (
        "I’m sorry, something went wrong. "
        "I can create a support ticket for you. Please try again."
    )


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


def _consume_updates(
    updates: Any,
    output_fn: Callable[[str], None],
) -> tuple[str, Any]:
    """Collect the final reply and any approval interrupt from a streamed run."""
    final_text = ""
    interrupt: Any = None
    for update in updates:
        if not isinstance(update, dict):
            continue
        if "__interrupt__" in update:
            interrupt = update["__interrupt__"]
            continue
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
    return final_text, interrupt


def _refund_requests(interrupts: Any) -> list[dict[str, Any]]:
    """Extract pending `issue_refund` requests from an approval interrupt."""
    requests: list[dict[str, Any]] = []
    for interrupt in interrupts or ():
        value = getattr(interrupt, "value", None)
        if value is None and isinstance(interrupt, dict):
            value = interrupt.get("value")
        if not isinstance(value, dict):
            continue
        for action in value.get("action_requests", []):
            if isinstance(action, dict) and action.get("name") == "issue_refund":
                requests.append(action)
    return requests


def _ask_decision(input_fn: Callable[[str], str], output_fn: Callable[[str], None]) -> str:
    """Ask staff to approve or reject until a valid choice is entered."""
    while True:
        answer = input_fn("Approve or reject this refund? (approve/reject): ").strip().casefold()
        if answer in {"approve", "a", "yes", "y"}:
            return "approve"
        if answer in {"reject", "r", "no", "n"}:
            return "reject"
        output_fn("Please type approve or reject.")


def _ask_reason(input_fn: Callable[[str], str], output_fn: Callable[[str], None], decision: str) -> str:
    """Require a non-empty reason for the staff decision."""
    while True:
        reason = input_fn(f"Reason for {decision}: ").strip()
        if reason:
            return reason
        output_fn("A reason is required.")


def _approval_resume(
    interrupts: Any,
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None],
    log_path: Path,
    thread_id: str,
) -> dict[str, Any]:
    """Show pending refunds, collect one staff decision, and build a resume payload."""
    requests = _refund_requests(interrupts)
    for action in requests:
        arguments = action.get("args", {})
        output_fn(
            "Refund approval needed: "
            f"order {arguments.get('order_id')}, SKU {arguments.get('sku')}, "
            f"reason {arguments.get('reason')}."
        )

    decision = _ask_decision(input_fn, output_fn)
    reason = _ask_reason(input_fn, output_fn, decision)
    for _ in requests:
        log_event(
            log_path,
            "approval",
            thread_id=thread_id,
            tool="issue_refund",
            decision=decision,
            reason=reason,
        )

    decisions: list[dict[str, str]] = []
    for _ in requests:
        if decision == "approve":
            decisions.append({"type": "approve"})
        else:
            decisions.append({"type": "reject", "message": reason})
    return {"decisions": decisions or [{"type": "reject", "message": reason}]}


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
        agent_config = {"configurable": {"thread_id": thread_id}}
        try:
            final_text, interrupt = _consume_updates(
                agent.stream(
                    {"messages": [{"role": "user", "content": message}]},
                    config=agent_config,
                    stream_mode="updates",
                ),
                output_fn,
            )
            while interrupt:
                resume = _approval_resume(interrupt, input_fn, output_fn, log_path, thread_id)
                final_text, interrupt = _consume_updates(
                    agent.stream(
                        Command(resume=resume),
                        config=agent_config,
                        stream_mode="updates",
                    ),
                    output_fn,
                )
            if not final_text:
                final_text = "I’m sorry, I could not complete that response. Please try again or create a support ticket."
        except Exception as error:
            log_event(
                log_path,
                "error",
                level="ERROR",
                thread_id=thread_id,
                where="chat",
                error=f"Chat turn failed ({type(error).__name__}).",
            )
            final_text = friendly_turn_error(error)

        log_event(log_path, "message_out", thread_id=thread_id, text=final_text)
        output_fn(f"QuickBasket: {final_text}")


def _run_rebuild_index(write_output: Callable[[str], None]) -> None:
    """Rebuild the help center Pinecone index from `data/help/` (K5)."""
    from copilot.config import get_embeddings, get_vector_client
    from copilot.knowledge import build_index

    try:
        counts = build_index(get_vector_client(), get_embeddings())
    except Exception as error:
        raise SystemExit(f"Rebuild failed: {error}") from error
    write_output(
        f"Rebuilt the help index: {counts['pages']} pages, {counts['chunks']} chunks."
    )


def _staff_resources() -> tuple[Store, TicketDesk]:
    """Open a Store and TicketDesk sharing the same persistent DB (X3)."""
    db_path = os.getenv("DB_PATH", "db/quickbasket.db")
    return Store(db_path=db_path), TicketDesk(db_path=db_path)


def _run_staff(
    argv: list[str],
    write_output: Callable[[str], None],
    log_path: str | Path = DEFAULT_LOG_PATH,
) -> None:
    """Run the staff ticket desk: tickets, ticket, reply, status, approve, reject."""
    if not argv or argv[0] not in {
        "tickets",
        "ticket",
        "reply",
        "status",
        "approve",
        "reject",
    }:
        write_output(
            'Usage: python -m copilot.cli staff <tickets|ticket T-0001|reply T-0001 "text"|status T-0001 resolved|approve T-0001|reject T-0001 "reason">'
        )
        return
    store, desk = _staff_resources()
    command = argv[0]
    try:
        if command == "tickets":
            tickets = desk.open_tickets()
            if not tickets:
                write_output("No open tickets.")
                return
            for t in tickets:
                order_part = f" {t['order_id']}" if t.get("order_id") else ""
                write_output(
                    f"{t['ticket_id']} [{t['priority']}] {t['status']} "
                    f"{t['customer_id']}{order_part} — {t['summary']}"
                )
        elif command == "ticket":
            if len(argv) != 2:
                write_output("Usage: staff ticket T-0001")
                return
            ticket = desk.get(argv[1])
            if ticket is None:
                write_output("Ticket not found.")
                return
            write_output(json.dumps(ticket, ensure_ascii=False, indent=2))
        elif command == "reply":
            if len(argv) < 3:
                write_output('Usage: staff reply T-0001 "text"')
                return
            result = desk.reply(argv[1], " ".join(argv[2:]))
            if result.get("ok"):
                log_event(
                    log_path,
                    "ticket_updated",
                    ticket_id=argv[1],
                    status="waiting_on_customer",
                )
                write_output("Replied.")
            else:
                write_output(f"Error: {result.get('error')}")
        elif command == "status":
            if len(argv) != 3:
                write_output("Usage: staff status T-0001 resolved")
                return
            result = desk.set_status(argv[1], argv[2])
            if result.get("ok"):
                log_event(
                    log_path,
                    "ticket_updated",
                    ticket_id=argv[1],
                    status=argv[2],
                )
                write_output("Status updated.")
            else:
                write_output(f"Error: {result.get('error')}")
        elif command == "approve":
            if len(argv) != 2:
                write_output("Usage: staff approve T-0001")
                return
            result = approve_refund_ticket(desk, store, argv[1])
            if result.get("ok"):
                log_event(
                    log_path,
                    "refund_paid",
                    ticket_id=argv[1],
                    refund_id=result["refund_id"],
                    amount=result["amount"],
                )
                log_event(
                    log_path,
                    "ticket_updated",
                    ticket_id=argv[1],
                    status="resolved",
                )
                write_output(
                    f"Refund paid: {result['refund_id']} amount {result['amount']}."
                )
            else:
                write_output(f"Refund not paid: {result.get('error')}")
        elif command == "reject":
            if len(argv) < 3:
                write_output('Usage: staff reject T-0001 "reason"')
                return
            result = reject_refund_ticket(desk, argv[1], " ".join(argv[2:]))
            if result.get("ok"):
                log_event(
                    log_path,
                    "ticket_updated",
                    ticket_id=argv[1],
                    status="resolved",
                )
                write_output("Rejected.")
            else:
                write_output(f"Error: {result.get('error')}")
    finally:
        store.close()
        desk.close()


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
    if arguments[0] == "staff":
        _run_staff(arguments[1:], write_output, log_path=resolved_log_path)
        return
    if arguments[0] == "triage":
        if len(arguments) != 2:
            raise SystemExit('Usage: python -m copilot.cli triage "message"')
        try:
            model = config.get_model()
        except ValueError as error:
            raise SystemExit(f"Configuration error: {error}") from error
        try:
            result = triage_message(arguments[1], model)
        except Exception as error:
            raise SystemExit(
                "Triage failed. Check the model settings and try again."
            ) from error
        write_output(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))
        return
    if arguments[0] == "rebuild-index":
        _run_rebuild_index(write_output)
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
    raise SystemExit(
        'Usage: python -m copilot.cli chat | triage "message" | logs [--last N] | rebuild-index'
    )


if __name__ == "__main__":
    main()
