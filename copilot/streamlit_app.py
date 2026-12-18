"""Streamlit staff interface for the guarded QuickBasket copilot."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from uuid import uuid4

import streamlit as st
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command

from copilot import config
from copilot.agent import build_agent
from copilot.logs import log_event, summarize_logs
from copilot.store import Store


LOG_PATH = Path("logs/copilot.jsonl")
FALLBACK_REPLY = (
    "I’m sorry, I could not complete that response. "
    "Please try again or create a support ticket."
)


def _message_text(content: Any) -> str:
    """Convert LangChain message content to displayable text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return " ".join(part for part in parts if part)
    return str(content)


def consume_updates(
    updates: Iterable[dict[str, Any]],
    on_tool: Callable[[str], None] | None = None,
) -> tuple[str, Any, list[str]]:
    """Collect the final reply, any interrupt, and tool names from a run."""
    final_text = ""
    interrupt: Any = None
    tools: list[str] = []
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
                        name = call.get("name")
                        if isinstance(name, str):
                            tools.append(name)
                            if on_tool is not None:
                                on_tool(name)
                    text = _message_text(response.content)
                    if text:
                        final_text = text
                elif isinstance(response, ToolMessage):
                    continue
    return final_text, interrupt, tools


def pending_requests(interrupts: Any) -> list[dict[str, Any]]:
    """Extract pending refund requests from one or more interrupts."""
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


def approval_decisions(
    requests: list[dict[str, Any]],
    decision: str,
    reason: str,
) -> dict[str, Any]:
    """Build a human-in-the-loop resume payload for a staff decision."""
    clean_reason = reason.strip()
    if not clean_reason:
        raise ValueError("A reason is required for the refund decision.")

    decisions: list[dict[str, str]] = []
    for _ in requests or [{}]:
        if decision == "approve":
            decisions.append({"type": "approve"})
        else:
            decisions.append({"type": "reject", "message": clean_reason})
    return {"decisions": decisions}


def recent_records(path: str | Path, limit: int) -> list[dict[str, Any]]:
    """Return the newest valid JSON Lines records, skipping malformed lines."""
    log_path = Path(path)
    if limit < 1 or not log_path.exists():
        return []
    records: list[dict[str, Any]] = []
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records[-limit:]


def _start_session() -> None:
    """Create the per-session store, thread, and guarded agent once."""
    if "store" not in st.session_state:
        st.session_state.store = Store()
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = str(uuid4())
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "pending" not in st.session_state:
        st.session_state.pending = None
    if "agent" not in st.session_state:
        try:
            model = config.get_model()
            st.session_state.agent = build_agent(
                model,
                st.session_state.store,
                log_path=str(LOG_PATH),
            )
        except ValueError as error:
            st.error(f"Model configuration error: {error}")
            st.stop()
        except Exception:
            st.error("The copilot could not start. Check your local .env settings.")
            st.stop()


def _agent_config() -> dict[str, Any]:
    """Return the LangGraph config for the current chat thread."""
    return {"configurable": {"thread_id": st.session_state.thread_id}}


def _finish_turn(final_text: str, interrupt: Any) -> None:
    """Store the pending interrupt or append the guarded final reply."""
    if interrupt:
        st.session_state.pending = {
            "interrupt": interrupt,
            "requests": pending_requests(interrupt),
        }
        return
    reply = final_text or FALLBACK_REPLY
    log_event(
        LOG_PATH,
        "message_out",
        thread_id=st.session_state.thread_id,
        text=reply,
    )
    st.session_state.messages.append({"role": "assistant", "content": reply})


def _stream_turn(payload: Any, label: str) -> str:
    """Run one guarded turn and show tool progress while it works."""
    final_text = ""
    interrupt: Any = None
    with st.status(label, expanded=True) as status:
        final_text, interrupt, _ = consume_updates(
            st.session_state.agent.stream(
                payload,
                config=_agent_config(),
                stream_mode="updates",
            ),
            on_tool=lambda name: status.write(f"Using tool: {name}"),
        )
        status.update(
            label="Waiting for staff approval" if interrupt else "Finished",
            state="complete" if not interrupt else "running",
        )
    _finish_turn(final_text, interrupt)
    return final_text


def _handle_message(message: str) -> None:
    """Log and run one customer message."""
    log_event(
        LOG_PATH,
        "message_in",
        thread_id=st.session_state.thread_id,
        text=message,
        chars=len(message),
    )
    st.session_state.messages.append({"role": "user", "content": message})
    _stream_turn({"messages": [{"role": "user", "content": message}]}, "Working")


def _render_approval() -> None:
    """Render the refund approval form and resume the thread on submit."""
    pending = st.session_state.pending
    requests = pending.get("requests", [])
    st.subheader("Refund approval required")
    if requests:
        for action in requests:
            arguments = action.get("args", {})
            st.write(
                f"Order: {arguments.get('order_id')} · "
                f"SKU: {arguments.get('sku')} · "
                f"Reason: {arguments.get('reason')}"
            )
    else:
        st.write("The copilot is waiting for a staff decision.")

    with st.form("refund_approval"):
        decision = st.radio("Decision", ["approve", "reject"], horizontal=True)
        reason = st.text_input("Reason (required)")
        submitted = st.form_submit_button("Submit decision")

    if not submitted:
        return
    if not reason.strip():
        st.error("A reason is required for the refund decision.")
        return

    for _ in requests:
        log_event(
            LOG_PATH,
            "approval",
            thread_id=st.session_state.thread_id,
            tool="issue_refund",
            decision=decision,
            reason=reason.strip(),
        )
    resume = approval_decisions(requests, decision, reason)
    final_text = _stream_turn(Command(resume=resume), "Resuming")
    if not st.session_state.pending:
        st.session_state.pending = None
    del final_text
    st.rerun()


def _render_staff_panel() -> None:
    """Render log summary, tickets, refunds, and recent log records."""
    store = st.session_state.store
    with st.sidebar.expander("Staff panel", expanded=False):
        summary = summarize_logs(LOG_PATH)
        left, right = st.columns(2)
        with left:
            st.metric("Messages in", summary["messages_in"])
            st.metric("Tool calls", summary["tool_calls"])
            st.metric("Blocked", summary["blocked"])
            st.metric("Refunds approved", summary["refunds_approved"])
        with right:
            st.metric("Messages out", summary["messages_out"])
            st.metric("Tool errors", summary["tool_errors"])
            st.metric("Refunds rejected", summary["refunds_rejected"])
            st.metric("Errors", summary["errors"])

        tickets = store.list_tickets()
        st.markdown("**Tickets**")
        if tickets:
            st.dataframe(tickets, use_container_width=True, hide_index=True)
        else:
            st.caption("No tickets yet.")

        refunds = store.list_refunds()
        st.markdown("**Refunds**")
        if refunds:
            st.dataframe(refunds, use_container_width=True, hide_index=True)
        else:
            st.caption("No refunds yet.")

        st.markdown("**Recent log records**")
        recent = recent_records(LOG_PATH, 10)
        if recent:
            st.json(recent)
        else:
            st.caption("No log records yet.")


def main() -> None:
    """Render the Streamlit staff application."""
    st.set_page_config(page_title="QuickBasket Copilot", page_icon="🛒", layout="wide")
    _start_session()

    st.sidebar.title("QuickBasket Copilot")
    st.sidebar.caption(f"Chat: {st.session_state.thread_id[:8]}")
    if st.sidebar.button("New chat", use_container_width=True):
        st.session_state.thread_id = str(uuid4())
        st.session_state.messages = []
        st.session_state.pending = None
        st.rerun()

    _render_staff_panel()

    st.title("Support chat")
    st.caption("Ask about orders, products, refunds, or tickets. Refunds always need staff approval.")

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    if st.session_state.pending:
        _render_approval()
        st.stop()

    prompt = st.chat_input("Message the QuickBasket copilot")
    if prompt:
        _handle_message(prompt)
        st.rerun()


if __name__ == "__main__":
    main()