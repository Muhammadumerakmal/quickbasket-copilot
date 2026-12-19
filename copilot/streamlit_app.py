"""Production-oriented Streamlit staff console for the QuickBasket copilot."""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import streamlit as st
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from copilot import config
from copilot.agent import build_agent
from copilot.auth import authenticate, credentials_configured
from copilot.database import Database, TICKET_STATUSES
from copilot.logs import log_event, summarize_logs
from copilot.persistent_store import PersistentStore
from copilot.safety import mask_pii
from copilot.staff_service import (
    ActionError,
    dashboard_snapshot,
    record_refund_decision,
    record_staff_event,
    update_ticket_status,
)


LOG_PATH = Path(os.getenv("QUICKBASKET_LOG", "logs/copilot.jsonl"))
DEFAULT_DB_PATH = Path("var/quickbasket.db")
FALLBACK_REPLY = (
    "I’m sorry, I could not complete that response. "
    "Please try again or create a support ticket."
)
RATE_LIMIT_REPLY = (
    "I’m sorry, the AI service is temporarily rate-limited. "
    "Please wait a few minutes and try again, or create a support ticket."
)
CHAT_LIMIT = 20
APPROVAL_LIMIT = 10
TICKET_ACTION_LIMIT = 20
LOGIN_LIMIT = 5
WINDOW_SECONDS = 300
TICKET_CATEGORIES = (
    "order_status",
    "refund",
    "delivery_problem",
    "product_question",
    "complaint",
    "other",
)
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
_SESSION_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_ICONS = {
    "basket": (
        "<path d='m5 11 4-7'/><path d='m19 11-4-7'/><path d='M2 11h20'/>"
        "<path d='M5 11l1.5 9h11L19 11'/><path d='M9 15v3'/><path d='M15 15v3'/>"
    ),
    "chat": (
        "<path d='M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 "
        "8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 "
        "8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z'/>"
    ),
    "search": "<circle cx='11' cy='11' r='8'/><path d='m21 21-4.3-4.3'/>",
    "ticket": (
        "<path d='M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2"
        "a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z'/>"
        "<path d='M13 5v2'/><path d='M13 17v2'/><path d='M13 11v2'/>"
    ),
    "receipt": (
        "<path d='M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1"
        "-2 1-2-1-2 1Z'/><path d='M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8'/>"
        "<path d='M12 17.5v-11'/>"
    ),
    "card": (
        "<rect width='20' height='14' x='2' y='5' rx='2'/>"
        "<line x1='2' x2='22' y1='10' y2='10'/>"
    ),
    "check": "<path d='M20 6 9 17l-5-5'/>",
    "shield": (
        "<path d='M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10'/>"
        "<path d='m9 12 2 2 4-4'/>"
    ),
}


def _svg_icon(name: str, *, size: int = 22) -> str:
    """Return a small inline SVG icon so the console never depends on emoji."""
    paths = _ICONS.get(name, _ICONS["chat"])
    return (
        f"<svg class='qb-icon' width='{size}' height='{size}' viewBox='0 0 24 24' "
        "fill='none' stroke='currentColor' stroke-width='1.8' stroke-linecap='round' "
        f"stroke-linejoin='round' aria-hidden='true' focusable='false'>{paths}</svg>"
    )


def _db_path() -> Path:
    """Resolve the database path at runtime so environment changes apply."""
    return Path(os.getenv("QUICKBASKET_DB", str(DEFAULT_DB_PATH)))


def _usable_text(value: str) -> str | None:
    """Drop empty or underscore-only content blocks some models emit as filler."""
    cleaned = value.strip()
    if not cleaned or set(cleaned) <= {"_"}:
        return None
    return cleaned


def _message_text(content: Any) -> str:
    """Convert LangChain message content to displayable text."""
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
    return FALLBACK_REPLY


def display_text(value: Any) -> str:
    """Mask personal data before any value is rendered or stored for display."""
    text = "" if value is None else str(value)
    return mask_pii(text)


def valid_session_token(token: Any) -> bool:
    """Accept only high-entropy opaque session tokens."""
    return isinstance(token, str) and bool(_SESSION_TOKEN_PATTERN.fullmatch(token))


def format_currency(amount: Any) -> str:
    """Format a rupee amount for the dashboard."""
    try:
        return f"Rs {int(amount):,}"
    except (TypeError, ValueError):
        return "Rs 0"


def format_timestamp(value: Any) -> str:
    """Format an ISO timestamp for compact staff display."""
    text = "" if value is None else str(value)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    return parsed.astimezone().strftime("%d %b · %H:%M")


def status_label(value: Any) -> str:
    """Return a readable label for persisted statuses and decisions."""
    text = "" if value is None else str(value)
    labels = {
        "open": "Open",
        "in_progress": "In progress",
        "resolved": "Resolved",
        "closed": "Closed",
        "approve": "Approved",
        "reject": "Rejected",
        "order_status": "Order status",
        "delivery_problem": "Delivery problem",
        "product_question": "Product question",
    }
    return labels.get(text.casefold(), text.replace("_", " ").title())


def _page_header(eyebrow: str, title: str, subtitle: str) -> None:
    """Render a consistent page heading block."""
    st.markdown(
        "<div class='qb-page-head'>"
        f"<span class='qb-eyebrow'>{html.escape(eyebrow)}</span>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(subtitle)}</p>"
        "</div>",
        unsafe_allow_html=True,
    )


def _empty_state(icon: str, title: str, message: str) -> None:
    """Render a useful empty state instead of a bare info line."""
    st.markdown(
        "<div class='qb-empty'>"
        f"<div class='qb-empty-icon'>{_svg_icon(icon, size=24)}</div>"
        f"<h3>{html.escape(title)}</h3>"
        f"<p>{html.escape(message)}</p>"
        "</div>",
        unsafe_allow_html=True,
    )


def _render_chat_header(thread_id: str) -> None:
    """Render a compact chat heading with the thread badge inline."""
    st.markdown(
        "<div class='qb-chat-head'>"
        "<div>"
        "<span class='qb-eyebrow'>CONVERSATIONS</span>"
        "<h1>Support chat</h1>"
        "</div>"
        f"<span class='qb-pill'>THREAD {html.escape(thread_id[:8])}</span>"
        "</div>"
        "<p class='qb-chat-sub'>Orders, products, delivery, refunds, and tickets. "
        "Refunds always require staff approval. Replies are checked for PII "
        "and prompt leaks before display.</p>",
        unsafe_allow_html=True,
    )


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
    """Extract well-formed refund requests from one or more interrupts."""
    requests: list[dict[str, Any]] = []
    for interrupt in interrupts or ():
        value = getattr(interrupt, "value", None)
        if value is None and isinstance(interrupt, dict):
            value = interrupt.get("value")
        if not isinstance(value, dict):
            continue
        actions = value.get("action_requests", [])
        if not isinstance(actions, list):
            continue
        for action in actions:
            if (
                isinstance(action, dict)
                and action.get("name") == "issue_refund"
                and isinstance(action.get("args"), dict)
            ):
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


@st.cache_resource
def _database(path: str) -> Database:
    """Open and initialize the shared SQLite repository."""
    database = Database(path)
    database.initialize()
    return database


@st.cache_resource
def _checkpointer(path: str) -> SqliteSaver:
    """Open the persistent LangGraph checkpointer."""
    connection = sqlite3.connect(path, check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return saver


@st.cache_resource
def _model() -> Any:
    """Create the configured model once per server process."""
    return config.get_model()


def _inject_theme() -> None:
    """Apply consistent, accessible visual styling."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

        :root {
            --qb-green: #0f5132;
            --qb-green-strong: #0b3d27;
            --qb-green-soft: #e7f2ec;
            --qb-green-tint: #f2f8f4;
            --qb-ink: #12241c;
            --qb-muted: #4b5f56;
            --qb-border: #d6e2dc;
            --qb-surface: #ffffff;
            --qb-bg: #f4f7f5;
            --qb-danger: #b42318;
            --qb-warning: #b45309;
            --qb-shadow: 0 1px 2px rgba(18, 36, 28, .05), 0 10px 28px -22px rgba(18, 36, 28, .35);
        }

        html, body, .stApp, button, input, textarea, select, [class*="css"] {
            font-family: "Plus Jakarta Sans", Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
        }
        .stApp { background: var(--qb-bg); color: var(--qb-ink); }
        .block-container { max-width: 1240px; padding-top: 2rem; padding-bottom: 3.5rem; }
        h1, h2, h3 { color: var(--qb-ink); letter-spacing: -0.02em; font-weight: 800; }
        h1 { font-size: clamp(1.7rem, 3vw, 2.35rem); }
        .stMarkdown p { line-height: 1.6; }
        .qb-icon { display: block; flex: none; }

        /* Sidebar */
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0f5132 0%, #0a3a25 100%);
            border-right: 1px solid rgba(255, 255, 255, .06);
        }
        [data-testid="stSidebar"] * { color: #f4fbf7; }
        [data-testid="stSidebar"] hr { border-color: rgba(255, 255, 255, .16); }
        [data-testid="stSidebar"] .stRadio > div { gap: .25rem; }
        [data-testid="stSidebar"] .stRadio label {
            border-radius: 10px;
            padding: .42rem .6rem;
            transition: background .18s ease, color .18s ease;
        }
        [data-testid="stSidebar"] .stRadio label:hover { background: rgba(255, 255, 255, .10); }
        [data-testid="stSidebar"] .stRadio label:has(input:checked) {
            background: var(--qb-green-soft) !important;
            box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .35);
            font-weight: 700;
        }
        [data-testid="stSidebar"] .stRadio label:has(input:checked) *,
        [data-testid="stSidebar"] .stRadio label:has(input:checked) p { color: var(--qb-green) !important; }
        [data-testid="stSidebarCollapseButton"] button,
        [data-testid="stSidebarCollapsedControl"] button { color: #f4fbf7 !important; }

        /* Sidebar buttons */
        [data-testid="stSidebar"] .stButton > button,
        [data-testid="stSidebar"] .stButton button {
            background: rgba(255, 255, 255, .12) !important;
            border: 1px solid rgba(255, 255, 255, .28) !important;
            color: #f4fbf7 !important;
        }
        [data-testid="stSidebar"] .stButton > button:hover,
        [data-testid="stSidebar"] .stButton button:hover {
            background: rgba(255, 255, 255, .22) !important;
            border-color: rgba(255, 255, 255, .45) !important;
            color: #ffffff !important;
        }
        [data-testid="stSidebar"] .stButton button p,
        [data-testid="stSidebar"] .stButton button span,
        [data-testid="stSidebar"] .stButton button * { color: inherit !important; }
        [data-testid="stSidebar"] .stButton > button[kind="primary"],
        [data-testid="stSidebar"] .stButton button[kind="primary"],
        [data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"] {
            background: var(--qb-green-soft) !important;
            background-color: var(--qb-green-soft) !important;
            border-color: var(--qb-green-soft) !important;
            color: #0f5132 !important;
        }
        [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
        [data-testid="stSidebar"] .stButton button[kind="primary"]:hover,
        [data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"]:hover {
            background: #ffffff !important;
            background-color: #ffffff !important;
            border-color: #ffffff !important;
            color: #0f5132 !important;
        }
        [data-testid="stSidebar"] .stButton button[kind="primary"] *,
        [data-testid="stSidebar"] .stButton button[data-testid="stBaseButton-primary"] * {
            color: var(--qb-green) !important;
        }

        /* Main buttons */
        .stButton > button, .stFormSubmitButton > button, .stFormSubmitButton button {
            border-radius: 10px;
            font-weight: 600;
            min-height: 2.65rem;
            border: 1px solid var(--qb-border);
            transition: background .18s ease, border-color .18s ease, box-shadow .18s ease, transform .08s ease;
        }
        .stButton > button:active, .stFormSubmitButton > button:active,
        .stFormSubmitButton button:active { transform: translateY(1px) scale(.99); }
        .stButton > button[kind="primary"], .stFormSubmitButton > button,
        .stFormSubmitButton button {
            background: var(--qb-green);
            border-color: var(--qb-green);
            color: #ffffff;
        }
        .stButton > button[kind="primary"]:hover, .stFormSubmitButton > button:hover,
        .stFormSubmitButton button:hover {
            background: var(--qb-green-strong);
            border-color: var(--qb-green-strong);
        }
        .stButton > button[kind="secondary"]:hover {
            border-color: var(--qb-green);
            color: var(--qb-green);
            background: var(--qb-green-tint);
        }

        /* Cards: bordered containers and approval/auth cards */
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 16px;
            box-shadow: var(--qb-shadow);
        }
        .st-key-approval-card { border-left: 4px solid #d97706; }
        [data-testid="stVerticalBlockBorderWrapper"]:has(.st-key-approval-card) {
            border-left: 4px solid #d97706;
        }
        .st-key-auth-card { padding: .25rem .1rem; }

        /* Inputs and selects */
        div[data-baseweb="input"], div[data-baseweb="base-input"],
        div[data-baseweb="select"] > div {
            border-radius: 10px !important;
            border-color: var(--qb-border) !important;
            background: #ffffff !important;
            transition: border-color .18s ease, box-shadow .18s ease;
        }
        div[data-baseweb="input"]:focus-within, div[data-baseweb="base-input"]:focus-within,
        div[data-baseweb="select"] > div:focus-within {
            border-color: var(--qb-green) !important;
            box-shadow: 0 0 0 3px rgba(15, 81, 50, .14) !important;
        }

        /* Chat */
        [data-testid="stChatMessage"] {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 16px;
            padding: .8rem 1rem;
            box-shadow: var(--qb-shadow);
        }
        [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
            background: var(--qb-green-soft);
            border-color: #c7dfd2;
        }
        [data-testid="stChatMessage"] [data-testid="chatAvatarIcon-assistant"] {
            background: var(--qb-green);
            color: #ffffff;
        }
        [data-testid="stChatInput"] > div {
            border-radius: 14px;
            border: 1px solid var(--qb-border);
            background: #ffffff;
            box-shadow: var(--qb-shadow);
        }
        [data-testid="stChatInput"] > div:focus-within {
            border-color: var(--qb-green);
            box-shadow: 0 0 0 3px rgba(15, 81, 50, .12);
        }
        [data-testid="stBottom"] > div { background: var(--qb-bg); }

        /* Metrics and alerts */
        [data-testid="stMetric"] {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 14px;
            padding: .95rem 1.05rem;
            box-shadow: var(--qb-shadow);
        }
        [data-testid="stMetricLabel"] p {
            color: var(--qb-muted);
            font-size: .72rem;
            font-weight: 700;
            letter-spacing: .08em;
            text-transform: uppercase;
        }
        [data-testid="stMetricValue"] {
            color: var(--qb-green);
            font-weight: 800;
            letter-spacing: -0.02em;
        }
        [data-testid="stAlert"] {
            border-radius: 12px;
            border: 1px solid var(--qb-border);
            padding: .75rem .95rem;
        }
        [data-testid="stAlert"] p { font-size: .9rem; }
        [data-testid="stCaptionContainer"] p { color: var(--qb-muted); }

        /* Tables and status */
        [data-testid="stDataFrame"] {
            border-radius: 14px;
            overflow: hidden;
            border: 1px solid var(--qb-border);
            background: #ffffff;
        }
        [data-testid="stExpander"] {
            border-radius: 12px;
            border-color: var(--qb-border);
            background: var(--qb-surface);
        }

        /* Custom building blocks */
        .qb-pill {
            display: inline-block;
            padding: .2rem .6rem;
            border-radius: 999px;
            background: var(--qb-green-soft);
            color: var(--qb-green);
            font-size: .74rem;
            font-weight: 700;
            letter-spacing: .04em;
        }
        .qb-muted { color: var(--qb-muted); }
        .qb-danger { color: var(--qb-danger); }
        .qb-page-head {
            margin: .2rem 0 1.4rem;
            padding-bottom: 1rem;
            border-bottom: 1px solid var(--qb-border);
        }
        .qb-page-head h1 {
            margin: .25rem 0 .35rem;
            font-size: clamp(1.65rem, 2.6vw, 2.2rem);
            line-height: 1.15;
        }
        .qb-page-head p {
            margin: 0;
            max-width: 70ch;
            color: var(--qb-muted);
            font-size: .95rem;
        }
        .qb-chat-head {
            display: flex;
            align-items: flex-end;
            justify-content: space-between;
            gap: 1rem;
            margin: .2rem 0 .3rem;
        }
        .qb-chat-head h1 {
            margin: .2rem 0 0;
            font-size: clamp(1.55rem, 2.5vw, 2.1rem);
            line-height: 1.15;
        }
        .qb-chat-sub {
            margin: 0 0 .9rem;
            max-width: 72ch;
            color: var(--qb-muted);
            font-size: .9rem;
        }
        .qb-eyebrow {
            color: var(--qb-green);
            font-size: .7rem;
            font-weight: 800;
            letter-spacing: .14em;
            text-transform: uppercase;
        }
        .qb-empty {
            text-align: center;
            padding: 2.4rem 1.2rem;
            margin: 1rem 0;
            border: 1px dashed #c3d5cc;
            border-radius: 16px;
            background: rgba(255, 255, 255, .6);
        }
        .qb-empty-icon {
            width: 3rem;
            height: 3rem;
            margin: 0 auto .8rem;
            display: grid;
            place-items: center;
            border-radius: 999px;
            background: var(--qb-green-soft);
            color: var(--qb-green);
        }
        .qb-empty h3 { margin: 0 0 .35rem; font-size: 1.02rem; }
        .qb-empty p { margin: 0 auto; max-width: 46ch; color: var(--qb-muted); font-size: .9rem; }
        .qb-brand {
            display: flex;
            align-items: center;
            gap: .75rem;
            padding: .2rem 0 .9rem;
        }
        .qb-brand-mark {
            width: 2.55rem;
            height: 2.55rem;
            display: grid;
            place-items: center;
            border-radius: 13px;
            background: rgba(255, 255, 255, .14);
            border: 1px solid rgba(255, 255, 255, .22);
            color: #f2faf5;
        }
        .qb-brand-name { font-size: 1.05rem; font-weight: 800; line-height: 1.15; }
        .qb-brand-sub { font-size: .68rem; opacity: .74; letter-spacing: .08em; text-transform: uppercase; }
        .qb-user {
            display: flex;
            align-items: center;
            gap: .65rem;
            background: rgba(255, 255, 255, .1);
            border: 1px solid rgba(255, 255, 255, .16);
            border-radius: 12px;
            padding: .6rem .7rem;
            margin: .35rem 0 .9rem;
            font-size: .85rem;
        }
        .qb-user-avatar {
            width: 2.1rem;
            height: 2.1rem;
            display: grid;
            place-items: center;
            border-radius: 999px;
            background: var(--qb-green-soft);
            color: var(--qb-green);
            font-weight: 800;
            font-size: .82rem;
            text-transform: uppercase;
        }
        .qb-user strong { display: block; font-size: .88rem; line-height: 1.2; }
        .qb-user span { opacity: .74; font-size: .72rem; }
        .qb-auth-hero {
            padding: 2.5rem 2.1rem;
            border-radius: 22px;
            background:
                radial-gradient(circle at 15% 15%, rgba(120, 200, 160, .28), transparent 45%),
                linear-gradient(145deg, #0f5132 0%, #0a3723 100%);
            color: #f4fbf7;
            min-height: 29rem;
            box-shadow: 0 18px 40px -28px rgba(10, 55, 35, .8);
        }
        .qb-auth-hero h1 { color: #ffffff; margin: .6rem 0 .6rem; font-size: clamp(1.8rem, 3vw, 2.55rem); line-height: 1.12; }
        .qb-auth-hero p { color: rgba(244, 251, 247, .8); max-width: 38ch; font-size: .95rem; }
        .qb-auth-list { margin: 1.5rem 0 0; padding: 0; list-style: none; }
        .qb-auth-list li {
            display: flex;
            align-items: center;
            gap: .55rem;
            margin: .6rem 0;
            font-size: .88rem;
            color: rgba(244, 251, 247, .92);
        }
        .qb-auth-list li svg { color: #9fe0bf; }
        .qb-section-title {
            margin: 1.7rem 0 .75rem;
            font-size: 1rem;
            font-weight: 800;
            color: var(--qb-ink);
        }
        .qb-section-title span { color: var(--qb-muted); font-weight: 500; font-size: .8rem; }
        .qb-chat-meta { color: var(--qb-muted); font-size: .72rem; margin-bottom: .25rem; letter-spacing: .01em; }
        .qb-status-note {
            display: inline-flex;
            align-items: center;
            gap: .4rem;
            padding: .28rem .65rem;
            border-radius: 999px;
            background: var(--qb-warning);
            color: #ffffff;
            font-size: .72rem;
            font-weight: 700;
            letter-spacing: .06em;
        }

        /* Accessibility */
        button:focus-visible, input:focus-visible, textarea:focus-visible,
        [role="radio"]:focus-visible, a:focus-visible, [data-baseweb="select"]:focus-visible {
            outline: 3px solid #7cc7a5 !important;
            outline-offset: 2px;
        }
        #MainMenu, footer { visibility: hidden; }
        [data-testid="stToolbarActionButton"],
        [data-testid="stAppDeployButton"] { display: none !important; }
        ::-webkit-scrollbar { width: 10px; height: 10px; }
        ::-webkit-scrollbar-thumb { background: #c6d6ce; border-radius: 999px; border: 2px solid var(--qb-bg); }

        @media (max-width: 760px) {
            .block-container { padding: 1rem .8rem 2rem; }
            [data-testid="stChatMessage"] { border-radius: 12px; }
            .qb-auth-hero { min-height: auto; padding: 1.5rem 1.25rem; }
            .qb-page-head { margin-bottom: 1rem; }
        }
        @media (prefers-reduced-motion: reduce) {
            *, *::before, *::after {
                transition: none !important;
                animation: none !important;
                scroll-behavior: auto !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _load_platform_secrets() -> None:
    """Expose Streamlit Cloud secrets as environment variables for config and auth.

    Streamlit only copies secrets into ``os.environ`` after ``st.secrets`` is
    first accessed, which would otherwise make the login gate and model config
    report missing settings on Streamlit Community Cloud.
    """
    try:
        if not st.secrets.load_if_toml_exists():
            return
        secrets = dict(st.secrets)
    except Exception:
        return
    for key, value in secrets.items():
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            os.environ.setdefault(str(key), str(value))


def _startup() -> tuple[Database, SqliteSaver]:
    """Initialize storage and fail closed if security state is unavailable."""
    st.set_page_config(
        page_title="QuickBasket Support",
        page_icon="🛒",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _inject_theme()
    try:
        database = _database(str(_db_path()))
        checkpointer = _checkpointer(str(_db_path()))
    except Exception:
        st.error(
            "Secure support storage is unavailable. The console cannot start safely."
        )
        st.stop()
    return database, checkpointer


def _query_token() -> str | None:
    """Read the session token from the URL query parameters."""
    raw = st.query_params.get("sid")
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    return raw if valid_session_token(raw) else None


def _set_query_token(token: str) -> None:
    """Persist the opaque session token in the URL."""
    st.query_params["sid"] = token


def _login(database: Database) -> None:
    """Render the staff login gate and stop unauthenticated requests."""
    hero, form_column = st.columns([1.05, 1], gap="large")
    check = _svg_icon("check", size=16)
    with hero:
        st.markdown(
            "<div class='qb-auth-hero'>"
            "<span class='qb-pill'>QUICKBASKET SUPPORT</span>"
            "<h1>Support that stays<br/>accountable.</h1>"
            "<p>A guarded AI console for orders, products, refunds, and tickets — "
            "with human approval before money moves.</p>"
            "<ul class='qb-auth-list'>"
            f"<li>{check} Five store tools with real order data</li>"
            f"<li>{check} Refunds paused for staff approval</li>"
            f"<li>{check} PII masking, leak protection, and audit trails</li>"
            "</ul>"
            "</div>",
            unsafe_allow_html=True,
        )

    with form_column:
        with st.container(border=True, key="auth-card"):
            st.markdown("<span class='qb-eyebrow'>STAFF ACCESS</span>", unsafe_allow_html=True)
            st.title("Staff sign in")
            st.caption("Authorized staff only. Customer data and refund actions are audited.")

            if not credentials_configured():
                st.error(
                    "Staff login is not configured. Set STAFF_USERNAME and "
                    "STAFF_PASSWORD_HASH in the environment before using this console."
                )
                st.stop()

            with st.form("staff_login"):
                username = st.text_input("Username", autocomplete="username")
                password = st.text_input(
                    "Password",
                    type="password",
                    autocomplete="current-password",
                )
                submitted = st.form_submit_button("Sign in securely", width="stretch")

            if submitted:
                allowed = login_rate_ok(database, username)
                if not allowed:
                    st.error("Too many sign-in attempts. Wait a few minutes and try again.")
                elif authenticate(username, password):
                    st.session_state.actor = username.strip()
                    record_staff_event(
                        database=database,
                        actor=st.session_state.actor,
                        action="login",
                        target="session",
                        log_path=LOG_PATH,
                    )
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

            st.caption("Need access? Ask the QuickBasket operations lead to configure staff credentials.")

    st.stop()


def _ensure_session(database: Database, actor: str) -> tuple[str, str]:
    """Bind the browser token to the authenticated user and return its thread."""
    token = _query_token()
    session = database.get_session(token) if token else None
    if session is None or session["username"] != actor:
        token = secrets.token_urlsafe(32)
        session = database.bind_session(token, actor)
        _set_query_token(token)

    thread_id = str(session["thread_id"])
    owner = database.thread_owner(thread_id)
    if owner is None:
        database.bind_thread_owner(thread_id, actor)
    elif owner != actor:
        thread_id = str(uuid4())
        database.set_current_thread(str(token), thread_id)
        database.bind_thread_owner(thread_id, actor)
    return str(token), thread_id


def _allow(database: Database, bucket: str, limit: int) -> bool:
    """Apply a rate limit, failing closed if storage is unavailable."""
    try:
        return database.allow_rate(bucket, limit, WINDOW_SECONDS)
    except Exception:
        return False


def _client_ip() -> str:
    """Read the Streamlit client IP address when the runtime exposes it."""
    try:
        value = st.context.ip_address
    except Exception:
        return ""
    return str(value).strip() if value else ""


def login_rate_ok(database: Database, username: str) -> bool:
    """Apply per-username and per-client-IP login limits, failing closed."""
    buckets = [f"login:{username.strip().lower()}"]
    ip_address = _client_ip()
    if ip_address:
        buckets.append(f"login-ip:{ip_address}")
    try:
        allowed = True
        for bucket in buckets:
            if not database.allow_rate(bucket, LOGIN_LIMIT, WINDOW_SECONDS):
                allowed = False
        return allowed
    except Exception:
        return False


def chat_rate_bucket(actor: str) -> str:
    """Return the per-user chat bucket, independent of the current thread."""
    return f"chat:{actor}"


def _get_agent(
    database: Database,
    checkpointer: SqliteSaver,
    actor: str,
    thread_id: str,
) -> Any:
    """Build one guarded agent per session thread with a persistent store."""
    key = f"agent:{actor}:{thread_id}"
    if key not in st.session_state:
        try:
            store = PersistentStore(
                database,
                session_id=thread_id,
                actor=actor,
            )
            st.session_state[key] = build_agent(
                _model(),
                store,
                checkpointer=checkpointer,
                log_path=str(LOG_PATH),
                require_order_verification=True,
            )
            st.session_state[f"store:{actor}:{thread_id}"] = store
        except ValueError as error:
            st.error(f"Model configuration error: {error}")
            st.stop()
        except Exception:
            st.error("The copilot could not start safely.")
            st.stop()
    return st.session_state[key]


def _stream_turn(
    agent: Any,
    payload: Any,
    thread_id: str,
    label: str,
) -> tuple[str, Any, bool, str]:
    """Run one guarded turn and render live tool progress.

    Returns `(final_text, interrupt, failed, error_reply)`. A failed turn keeps
    any pending approval intact and carries a safe staff-facing error reply.
    """
    try:
        with st.status(label, expanded=True) as status:
            final_text, interrupt, _ = consume_updates(
                agent.stream(
                    payload,
                    config={"configurable": {"thread_id": thread_id}},
                    stream_mode="updates",
                ),
                on_tool=lambda name: status.write(f"Running `{name}`"),
            )
            status.update(
                label="Waiting for staff approval" if interrupt else "Completed",
                state="complete" if not interrupt else "running",
            )
        return final_text, interrupt, False, ""
    except Exception as error:
        log_event(
            LOG_PATH,
            "error",
            level="ERROR",
            thread_id=thread_id,
            where="streamlit_chat",
            error=f"Chat turn failed ({type(error).__name__}).",
        )
        reply = friendly_turn_error(error)
        st.error(reply)
        return "", None, True, reply


def _save_assistant(thread_id: str, text: str) -> None:
    """Persist and log one guarded assistant reply."""
    reply = display_text(text or FALLBACK_REPLY)
    log_event(LOG_PATH, "message_out", thread_id=thread_id, text=reply)
    _database(str(_db_path())).insert_message(thread_id, "assistant", reply)


def _handle_chat(
    database: Database,
    agent: Any,
    actor: str,
    thread_id: str,
    message: str,
) -> None:
    """Validate, persist, and run one customer message."""
    if not _allow(database, chat_rate_bucket(actor), CHAT_LIMIT):
        st.warning(
            "Message limit reached for your account. Wait a few minutes and retry."
        )
        return

    log_event(
        LOG_PATH,
        "message_in",
        thread_id=thread_id,
        text=message,
        chars=len(message),
    )
    database.insert_message(thread_id, "user", display_text(message))

    final_text, interrupt, failed, error_reply = _stream_turn(
        agent,
        {"messages": [{"role": "user", "content": message}]},
        thread_id,
        "Thinking",
    )
    if failed:
        if error_reply:
            _save_assistant(thread_id, error_reply)
            st.rerun()
        return
    if interrupt:
        requests = pending_requests(interrupt)
        if requests:
            database.set_pending(thread_id, thread_id, requests)
        else:
            database.set_pending(thread_id, thread_id, [])
        st.rerun()
        return

    _save_assistant(thread_id, final_text)
    st.rerun()


def _render_thread(thread_id: str) -> int:
    """Render persisted messages for the active thread and return the count."""
    messages = _database(str(_db_path())).list_messages(thread_id)
    for message in messages:
        role = "user" if message["role"] == "user" else "assistant"
        speaker = "You" if role == "user" else "QuickBasket Copilot"
        with st.chat_message(role):
            st.markdown(
                "<div class='qb-chat-meta'>"
                f"{html.escape(speaker)} · {html.escape(format_timestamp(message['created_at']))}"
                "</div>",
                unsafe_allow_html=True,
            )
            st.markdown(display_text(message["content"]))
    return len(messages)


def _render_approval(
    database: Database,
    agent: Any,
    actor: str,
    token: str,
    thread_id: str,
    pending: dict[str, Any],
) -> None:
    """Render and validate a staff refund decision."""
    requests = pending.get("requests", [])
    with st.container(border=True, key="approval-card"):
        st.markdown(
            "<span class='qb-status-note'>"
            f"{_svg_icon('shield', size=14)} ACTION REQUIRED</span>",
            unsafe_allow_html=True,
        )
        st.subheader("Refund approval required")
        st.caption(
            "A staff decision is required before any money moves. "
            "The store revalidates every refund rule when approval is recorded."
        )
        if requests:
            store = st.session_state.get(f"store:{actor}:{thread_id}")
            for action in requests:
                arguments = action.get("args", {})
                amount_line = ""
                if store is not None:
                    try:
                        eligibility = store.check_refund(
                            str(arguments.get("order_id") or ""),
                            str(arguments.get("sku") or ""),
                            str(arguments.get("reason") or ""),
                        )
                    except Exception:
                        eligibility = None
                    if isinstance(eligibility, dict) and eligibility.get("eligible"):
                        amount_line = (
                            f"**Amount:** {format_currency(eligibility.get('amount', 0))}  \n"
                        )
                st.write(
                    f"**Order:** {display_text(arguments.get('order_id'))}  \n"
                    f"**SKU:** {display_text(arguments.get('sku'))}  \n"
                    f"**Reason:** {display_text(arguments.get('reason'))}  \n"
                    f"{amount_line}"
                )
        else:
            st.warning("The pending approval is malformed and cannot be authorized.")
            if st.button("Dismiss invalid approval", type="secondary"):
                database.clear_pending(thread_id)
                record_staff_event(
                    database=database,
                    actor=actor,
                    action="invalid_approval_dismissed",
                    target=thread_id,
                    log_path=LOG_PATH,
                )
                st.rerun()
            return

        with st.form("refund_decision"):
            decision = st.radio(
                "Decision",
                ["approve", "reject"],
                horizontal=True,
                captions=["Pay the refund", "Refuse the refund"],
            )
            reason = st.text_input("Reason (required)", max_chars=200)
            submitted = st.form_submit_button("Record decision", width="stretch")

        if submitted:
            if not _allow(database, f"approval:{actor}", APPROVAL_LIMIT):
                st.error("Approval limit reached. Wait a few minutes and retry.")
            else:
                try:
                    record_refund_decision(
                        database=database,
                        actor=actor,
                        session_id=thread_id,
                        requests=requests,
                        decision=decision,
                        reason=reason,
                        log_path=LOG_PATH,
                        session_owner=database.thread_owner(thread_id)
                        or database.session_owner(token),
                    )
                except ActionError as error:
                    record_staff_event(
                        database=database,
                        actor=actor,
                        action="refund_decision_failed",
                        target=thread_id,
                        log_path=LOG_PATH,
                        details={"error": str(error)},
                    )
                    st.error(str(error))
                else:
                    final_text, interrupt, failed, error_reply = _stream_turn(
                        agent,
                        Command(resume=approval_decisions(requests, decision, reason)),
                        thread_id,
                        "Applying decision",
                    )
                    if failed:
                        record_staff_event(
                            database=database,
                            actor=actor,
                            action="refund_resume_failed",
                            target=thread_id,
                            log_path=LOG_PATH,
                        )
                        if error_reply:
                            _save_assistant(thread_id, error_reply)
                    elif interrupt:
                        new_requests = pending_requests(interrupt)
                        database.set_pending(thread_id, thread_id, new_requests)
                    else:
                        database.clear_pending(thread_id)
                        _save_assistant(thread_id, final_text)
                    st.rerun()


def _render_dashboard(database: Database) -> None:
    """Render real support statistics and recent audit activity."""
    snapshot = dashboard_snapshot(database, LOG_PATH)
    logs = snapshot["logs"]
    _page_header(
        "OPERATIONS",
        "Support dashboard",
        "Live counts from persisted support records and privacy-safe logs.",
    )

    if snapshot["urgent_tickets"]:
        st.warning(
            f"{snapshot['urgent_tickets']} urgent ticket(s) need attention."
        )
    elif snapshot["pending_approvals"]:
        st.info(
            f"{snapshot['pending_approvals']} refund approval(s) are waiting for staff."
        )
    else:
        st.success("No urgent tickets or pending refund approvals right now.")

    st.markdown(
        "<div class='qb-section-title'>Support queue <span>· persisted records</span></div>",
        unsafe_allow_html=True,
    )
    first, second, third, fourth = st.columns(4)
    first.metric("Open tickets", snapshot["open_tickets"], help="Open and in-progress tickets")
    second.metric("Urgent tickets", snapshot["urgent_tickets"], help="Urgent tickets still open")
    third.metric("Refunds approved", snapshot["approved_refunds"], help="Issued refund transactions")
    fourth.metric(
        "Approved value",
        format_currency(snapshot["refund_amount"]),
        help="Total amount of approved refunds",
    )

    st.markdown(
        "<div class='qb-section-title'>Safety activity <span>· privacy-safe logs</span></div>",
        unsafe_allow_html=True,
    )
    fifth, sixth, seventh, eighth = st.columns(4)
    fifth.metric("Chat messages", snapshot["chat_messages"])
    sixth.metric("Blocked messages", logs["blocked"], help="Jailbreak and prompt-leak blocks")
    seventh.metric("Tool errors", logs["tool_errors"])
    eighth.metric("Pending approvals", snapshot["pending_approvals"])

    st.markdown(
        "<div class='qb-section-title'>Recent staff actions</div>",
        unsafe_allow_html=True,
    )
    audit = database.list_audit(10)
    if audit:
        st.dataframe(
            [
                {
                    "Time": format_timestamp(row["created_at"]),
                    "Actor": display_text(row["actor"]),
                    "Action": status_label(row["action"]),
                    "Target": display_text(row["target"]),
                }
                for row in audit
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        _empty_state(
            "receipt",
            "No staff actions yet",
            "Approvals, ticket updates, logins, and logouts will appear here.",
        )


def _render_tickets(database: Database, actor: str) -> None:
    """Render ticket search, filters, and status management."""
    _page_header(
        "QUEUE MANAGEMENT",
        "Tickets",
        "Search and manage support tickets created by the copilot.",
    )

    with st.container(border=True):
        search = st.text_input(
            "Search tickets",
            placeholder="Order, summary, or keyword",
            key="ticket_search",
        )
        filter_one, filter_two, filter_three = st.columns(3)
        category = filter_one.selectbox(
            "Category",
            ("All",) + TICKET_CATEGORIES,
            key="ticket_category",
        )
        priority = filter_two.selectbox(
            "Priority",
            ("All",) + TICKET_PRIORITIES,
            key="ticket_priority",
        )
        status = filter_three.selectbox(
            "Status",
            ("All",) + TICKET_STATUSES,
            key="ticket_status_filter",
        )

    rows = database.list_tickets(
        search=search,
        category=None if category == "All" else category,
        priority=None if priority == "All" else priority,
        status=None if status == "All" else status,
    )
    if not rows:
        _empty_state(
            "search",
            "No tickets match these filters",
            "Try a broader search or clear the category, priority, and status filters.",
        )
        if st.button("Clear ticket filters", type="secondary"):
            for key in (
                "ticket_search",
                "ticket_category",
                "ticket_priority",
                "ticket_status_filter",
            ):
                st.session_state.pop(key, None)
            st.rerun()
        return

    first, second, third = st.columns(3)
    first.metric("Tickets in view", len(rows))
    second.metric(
        "Open",
        sum(1 for row in rows if row["status"] in {"open", "in_progress"}),
    )
    third.metric(
        "Urgent",
        sum(1 for row in rows if row["priority"] == "urgent"),
    )

    st.dataframe(
        [
            {
                "Ticket": row["ticket_id"],
                "Summary": display_text(row["summary"]),
                "Category": status_label(row["category"]),
                "Priority": status_label(row["priority"]),
                "Order": display_text(row["order_id"]),
                "Status": status_label(row["status"]),
                "Created": format_timestamp(row["created_at"]),
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
    )

    with st.container(border=True):
        st.markdown(
            "<div class='qb-section-title'>Update ticket status</div>",
            unsafe_allow_html=True,
        )
        with st.form("ticket_status"):
            ticket_id = st.selectbox(
                "Ticket to update",
                options=[row["ticket_id"] for row in rows],
                format_func=lambda value: f"{value} — {next((display_text(row['summary']) for row in rows if row['ticket_id'] == value), '')}",
            )
            new_status = st.selectbox("New status", TICKET_STATUSES)
            submitted = st.form_submit_button("Update status", width="stretch")

    if submitted:
        if not _allow(database, f"ticket-action:{actor}", TICKET_ACTION_LIMIT):
            st.error("Ticket action limit reached. Wait a few minutes and retry.")
        else:
            try:
                update_ticket_status(
                    database=database,
                    actor=actor,
                    ticket_id=ticket_id,
                    status=new_status,
                    log_path=LOG_PATH,
                )
            except ActionError as error:
                record_staff_event(
                    database=database,
                    actor=actor,
                    action="ticket_status_failed",
                    target=ticket_id,
                    log_path=LOG_PATH,
                    details={"error": str(error)},
                )
                st.error(str(error))
            else:
                st.success(
                    f"{ticket_id} updated to {status_label(new_status)}."
                )
                st.rerun()


def _render_refunds(database: Database) -> None:
    """Render actual refund transactions with filters."""
    _page_header(
        "MONEY MOVEMENT",
        "Refunds",
        "Actual issued refunds and staff decisions. Every approval is audited.",
    )

    with st.container(border=True):
        search = st.text_input(
            "Search refunds",
            placeholder="Order, SKU, or reason",
            key="refund_search",
        )
        decision = st.selectbox(
            "Decision",
            ("All", "approve", "reject"),
            key="refund_decision",
        )

    rows = database.list_refunds(
        search=search,
        decision=None if decision == "All" else decision,
    )
    if not rows:
        _empty_state(
            "card",
            "No refunds match these filters",
            "Approved transactions appear here; rejected decisions remain visible in the Audit trail.",
        )
        if st.button("Clear refund filters", type="secondary"):
            for key in ("refund_search", "refund_decision"):
                st.session_state.pop(key, None)
            st.rerun()
        return

    approved_total = sum(row["amount"] for row in rows if row["decision"] == "approve")
    rejected_count = sum(1 for row in rows if row["decision"] == "reject")
    first, second, third = st.columns(3)
    first.metric("Transactions in view", len(rows))
    second.metric("Approved value", format_currency(approved_total))
    third.metric("Rejected decisions", rejected_count)

    st.dataframe(
        [
            {
                "Refund": row["refund_id"],
                "Order": display_text(row["order_id"]),
                "SKU": display_text(row["sku"]),
                "Reason": display_text(row["reason"]),
                "Amount": format_currency(row["amount"]),
                "Decision": status_label(row["decision"]),
                "Staff": display_text(row["actor"]),
                "Created": format_timestamp(row["created_at"]),
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
    )


def _render_audit(database: Database) -> None:
    """Render the persisted staff audit trail."""
    _page_header(
        "ACCOUNTABILITY",
        "Audit trail",
        "Sensitive staff actions recorded server-side with actor, target, and time.",
    )
    all_rows = database.list_audit(200)
    if not all_rows:
        _empty_state(
            "receipt",
            "No audit records yet",
            "Approvals, ticket updates, logins, and logouts will be recorded here.",
        )
        return

    actions = sorted({str(row["action"]) for row in all_rows})
    with st.container(border=True):
        search = st.text_input(
            "Search audit records",
            placeholder="Actor, action, target, or detail",
            key="audit_search",
        )
        action = st.selectbox(
            "Action",
            ("All",) + tuple(actions),
            key="audit_action",
        )

    needle = search.strip().casefold()
    rows = []
    for row in all_rows:
        serialized = json.dumps(row["details"], ensure_ascii=False)
        haystack = " ".join(
            (str(row["actor"]), str(row["action"]), str(row["target"]), serialized)
        ).casefold()
        if needle and needle not in haystack:
            continue
        if action != "All" and row["action"] != action:
            continue
        rows.append(row)

    if not rows:
        _empty_state(
            "search",
            "No audit records match these filters",
            "Try a broader search or select a different action.",
        )
        if st.button("Clear audit filters", type="secondary"):
            for key in ("audit_search", "audit_action"):
                st.session_state.pop(key, None)
            st.rerun()
        return

    first, second = st.columns(2)
    first.metric("Records in view", len(rows))
    second.metric("Distinct staff", len({str(row["actor"]) for row in rows}))
    st.dataframe(
        [
            {
                "Time": format_timestamp(row["created_at"]),
                "Actor": display_text(row["actor"]),
                "Action": status_label(row["action"]),
                "Target": display_text(row["target"]),
                "Details": display_text(json.dumps(row["details"], ensure_ascii=False)),
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
    )


def _render_chat(
    database: Database,
    agent: Any,
    actor: str,
    token: str,
    thread_id: str,
) -> None:
    """Render the customer support chat and approval workflow."""
    _render_chat_header(thread_id)

    message_count = _render_thread(thread_id)
    pending = database.get_pending(thread_id)
    if pending is not None:
        _render_approval(database, agent, actor, token, thread_id, pending)
        st.stop()

    if message_count == 0:
        _empty_state(
            "chat",
            "Start a conversation",
            "Ask about an order, product availability, delivery, refunds, or an unresolved issue.",
        )
        suggestion_one, suggestion_two, suggestion_three = st.columns(3)
        suggestions = (
            ("Order status", "Where is my order QB-1005?"),
            ("Product search", "Do you sell LED bulbs?"),
            ("Refund help", "Can I return the milk in order QB-1001?"),
        )
        for column, (label, text) in zip(
            (suggestion_one, suggestion_two, suggestion_three),
            suggestions,
            strict=True,
        ):
            if column.button(label, width="stretch", key=f"suggest-{label}"):
                _handle_chat(database, agent, actor, thread_id, text)
            column.caption(text)

    prompt = st.chat_input("Message the QuickBasket copilot")
    if prompt:
        _handle_chat(database, agent, actor, thread_id, prompt)


def _sidebar(
    database: Database,
    actor: str,
    token: str,
    thread_id: str,
) -> str:
    """Render navigation and session controls."""
    st.sidebar.markdown(
        "<div class='qb-brand'>"
        f"<div class='qb-brand-mark'>{_svg_icon('basket', size=22)}</div>"
        "<div>"
        "<div class='qb-brand-name'>QuickBasket</div>"
        "<div class='qb-brand-sub'>Support Operations</div>"
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )
    initials = html.escape((display_text(actor).strip() or "S")[:2].upper())
    st.sidebar.markdown(
        "<div class='qb-user'>"
        f"<div class='qb-user-avatar'>{initials}</div>"
        "<div>"
        "<strong>"
        f"{html.escape(display_text(actor))}"
        "</strong>"
        f"<span>Staff session · {html.escape(thread_id[:8])}</span>"
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )
    page = st.sidebar.radio(
        "Navigation",
        ("Chat", "Dashboard", "Tickets", "Refunds", "Audit"),
        label_visibility="collapsed",
    )
    st.sidebar.divider()
    if st.sidebar.button("New chat", width="stretch", type="primary"):
        new_thread = str(uuid4())
        database.set_current_thread(token, new_thread)
        database.bind_thread_owner(new_thread, actor)
        st.rerun()
    if st.sidebar.button("Sign out", width="stretch"):
        record_staff_event(
            database=database,
            actor=actor,
            action="logout",
            target="session",
            log_path=LOG_PATH,
        )
        database.delete_session(token)
        st.query_params.clear()
        st.session_state.clear()
        st.rerun()
    st.sidebar.caption("Secured staff session · actions are audited")
    return page


def main() -> None:
    """Render the authenticated production console."""
    _load_platform_secrets()
    database, checkpointer = _startup()

    if "actor" not in st.session_state:
        _login(database)
    actor = str(st.session_state.actor)
    token, thread_id = _ensure_session(database, actor)

    page = _sidebar(database, actor, token, thread_id)
    if page == "Chat":
        agent = _get_agent(database, checkpointer, actor, thread_id)
        _render_chat(database, agent, actor, token, thread_id)
    elif page == "Dashboard":
        _render_dashboard(database)
    elif page == "Tickets":
        _render_tickets(database, actor)
    elif page == "Refunds":
        _render_refunds(database)
    else:
        _render_audit(database)


if __name__ == "__main__":
    main()