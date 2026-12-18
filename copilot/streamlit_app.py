"""Production-oriented Streamlit staff console for the QuickBasket copilot."""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterable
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


LOG_PATH = Path("logs/copilot.jsonl")
DEFAULT_DB_PATH = Path("var/quickbasket.db")
FALLBACK_REPLY = (
    "I’m sorry, I could not complete that response. "
    "Please try again or create a support ticket."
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


def _db_path() -> Path:
    """Resolve the database path at runtime so environment changes apply."""
    return Path(os.getenv("QUICKBASKET_DB", str(DEFAULT_DB_PATH)))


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
        :root {
            --qb-green: #0f5132;
            --qb-green-soft: #e7f2ec;
            --qb-ink: #12241c;
            --qb-muted: #4b5f56;
            --qb-border: #d6e2dc;
            --qb-surface: #ffffff;
            --qb-bg: #f5f8f6;
            --qb-danger: #b42318;
        }
        .stApp { background: var(--qb-bg); color: var(--qb-ink); }
        html, body, [class*="css"] {
            font-family: Inter, ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
        }
        .block-container { max-width: 1240px; padding-top: 2rem; padding-bottom: 3rem; }
        h1, h2, h3 { color: var(--qb-ink); letter-spacing: -0.02em; }
        h1 { font-size: clamp(1.7rem, 3vw, 2.4rem); }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #0f5132 0%, #0b3d27 100%);
        }
        [data-testid="stSidebar"] * { color: #f4fbf7; }
        [data-testid="stSidebar"] .stRadio label { color: #f4fbf7 !important; }
        [data-testid="stSidebar"] hr { border-color: rgba(255,255,255,.18); }
        [data-testid="stChatMessage"] {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 14px;
            padding: .65rem .9rem;
            box-shadow: 0 1px 2px rgba(18,36,28,.05);
        }
        [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) {
            background: var(--qb-green-soft);
            border-color: #c7dfd2;
        }
        .stButton > button, .stFormSubmitButton > button {
            border-radius: 10px;
            font-weight: 600;
            min-height: 2.6rem;
        }
        .stButton > button[kind="primary"], .stFormSubmitButton > button {
            background: var(--qb-green);
            border-color: var(--qb-green);
            color: #ffffff;
        }
        [data-testid="stMetric"] {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 14px;
            padding: .9rem 1rem;
        }
        [data-testid="stMetricValue"] { color: var(--qb-green); }
        .qb-card {
            background: var(--qb-surface);
            border: 1px solid var(--qb-border);
            border-radius: 16px;
            padding: 1.1rem 1.25rem;
            margin-bottom: 1rem;
        }
        .qb-pill {
            display: inline-block;
            padding: .18rem .55rem;
            border-radius: 999px;
            background: var(--qb-green-soft);
            color: var(--qb-green);
            font-size: .78rem;
            font-weight: 700;
            letter-spacing: .02em;
        }
        .qb-muted { color: var(--qb-muted); }
        .qb-danger { color: var(--qb-danger); }
        @media (max-width: 640px) {
            .block-container { padding: 1rem .8rem 2rem; }
            [data-testid="stChatMessage"] { border-radius: 10px; }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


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
    st.markdown("<div style='max-width:460px;margin:6vh auto 0'>", unsafe_allow_html=True)
    st.markdown("<span class='qb-pill'>QUICKBASKET SUPPORT</span>", unsafe_allow_html=True)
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
        password = st.text_input("Password", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("Sign in", width="stretch")

    if submitted:
        bucket = f"login:{username.strip().lower()}"
        try:
            allowed = database.allow_rate(bucket, LOGIN_LIMIT, WINDOW_SECONDS)
        except Exception:
            allowed = False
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

    st.markdown("</div>", unsafe_allow_html=True)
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
) -> tuple[str, Any, bool]:
    """Run one guarded turn and render live tool progress.

    Returns `(final_text, interrupt, failed)`. A failed turn keeps any pending
    approval intact instead of silently clearing security state.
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
        return final_text, interrupt, False
    except Exception:
        log_event(
            LOG_PATH,
            "error",
            level="ERROR",
            thread_id=thread_id,
            where="streamlit_chat",
            error="Chat turn failed.",
        )
        st.error("The copilot could not complete that turn safely. Please try again.")
        return "", None, True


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

    final_text, interrupt, failed = _stream_turn(
        agent,
        {"messages": [{"role": "user", "content": message}]},
        thread_id,
        "Thinking",
    )
    if failed:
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


def _render_thread(thread_id: str) -> None:
    """Render persisted messages for the active thread."""
    for message in _database(str(_db_path())).list_messages(thread_id):
        role = "user" if message["role"] == "user" else "assistant"
        with st.chat_message(role):
            st.markdown(display_text(message["content"]))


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
    st.markdown("<div class='qb-card'>", unsafe_allow_html=True)
    st.subheader("Refund approval required")
    if requests:
        for action in requests:
            arguments = action.get("args", {})
            st.write(
                f"**Order:** {display_text(arguments.get('order_id'))}  \n"
                f"**SKU:** {display_text(arguments.get('sku'))}  \n"
                f"**Reason:** {display_text(arguments.get('reason'))}"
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
        st.markdown("</div>", unsafe_allow_html=True)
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
                final_text, interrupt, failed = _stream_turn(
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
                elif interrupt:
                    new_requests = pending_requests(interrupt)
                    database.set_pending(thread_id, thread_id, new_requests)
                else:
                    database.clear_pending(thread_id)
                    _save_assistant(thread_id, final_text)
                st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def _render_dashboard(database: Database) -> None:
    """Render real support statistics and recent audit activity."""
    snapshot = dashboard_snapshot(database, LOG_PATH)
    logs = snapshot["logs"]
    st.title("Support dashboard")
    st.caption("Live counts from persisted support records and privacy-safe logs.")

    first, second, third, fourth = st.columns(4)
    first.metric("Open tickets", snapshot["open_tickets"])
    second.metric("Urgent tickets", snapshot["urgent_tickets"])
    third.metric("Refunds approved", snapshot["approved_refunds"])
    fourth.metric("Approved value", format_currency(snapshot["refund_amount"]))

    fifth, sixth, seventh, eighth = st.columns(4)
    fifth.metric("Chat messages", snapshot["chat_messages"])
    sixth.metric("Blocked messages", logs["blocked"])
    seventh.metric("Tool errors", logs["tool_errors"])
    eighth.metric("Pending approvals", snapshot["pending_approvals"])

    st.subheader("Recent staff actions")
    audit = database.list_audit(10)
    if audit:
        st.dataframe(
            [
                {
                    "Time": row["created_at"],
                    "Actor": display_text(row["actor"]),
                    "Action": display_text(row["action"]),
                    "Target": display_text(row["target"]),
                }
                for row in audit
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No staff actions have been recorded yet.")


def _render_tickets(database: Database, actor: str) -> None:
    """Render ticket search, filters, and status management."""
    st.title("Tickets")
    st.caption("Search and manage tickets created by the support copilot.")

    search = st.text_input("Search tickets", placeholder="Order, summary, or keyword")
    filter_one, filter_two, filter_three = st.columns(3)
    category = filter_one.selectbox("Category", ("All",) + TICKET_CATEGORIES)
    priority = filter_two.selectbox("Priority", ("All",) + TICKET_PRIORITIES)
    status = filter_three.selectbox("Status", ("All",) + TICKET_STATUSES)

    rows = database.list_tickets(
        search=search,
        category=None if category == "All" else category,
        priority=None if priority == "All" else priority,
        status=None if status == "All" else status,
    )
    if not rows:
        st.info("No tickets match the current filters.")
        return

    st.dataframe(
        [
            {
                "Ticket": row["ticket_id"],
                "Summary": display_text(row["summary"]),
                "Category": row["category"],
                "Priority": row["priority"],
                "Order": display_text(row["order_id"]),
                "Status": row["status"],
                "Created": row["created_at"],
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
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
                st.success(f"{ticket_id} updated to {new_status}.")
                st.rerun()


def _render_refunds(database: Database) -> None:
    """Render actual refund transactions with filters."""
    st.title("Refunds")
    st.caption(
        "Actual issued refunds. Rejected decisions are recorded in the Audit trail."
    )

    search = st.text_input("Search refunds", placeholder="Order, SKU, or reason")
    decision = st.selectbox("Decision", ("All", "approve"))
    rows = database.list_refunds(
        search=search,
        decision=None if decision == "All" else decision,
    )
    if not rows:
        st.info("No refunds match the current filters.")
        return

    approved_total = sum(row["amount"] for row in rows if row["decision"] == "approve")
    st.metric("Value in current view", format_currency(approved_total))
    st.dataframe(
        [
            {
                "Refund": row["refund_id"],
                "Order": display_text(row["order_id"]),
                "SKU": display_text(row["sku"]),
                "Reason": display_text(row["reason"]),
                "Amount": format_currency(row["amount"]),
                "Decision": row["decision"],
                "Staff": display_text(row["actor"]),
                "Created": row["created_at"],
            }
            for row in rows
        ],
        width="stretch",
        hide_index=True,
    )


def _render_audit(database: Database) -> None:
    """Render the persisted staff audit trail."""
    st.title("Audit trail")
    st.caption("Sensitive staff actions recorded server-side.")
    rows = database.list_audit(200)
    if not rows:
        st.info("No audit records yet.")
        return
    st.dataframe(
        [
            {
                "Time": row["created_at"],
                "Actor": display_text(row["actor"]),
                "Action": display_text(row["action"]),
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
    st.title("Support chat")
    st.caption("Orders, products, refunds, and tickets. Refunds always require staff approval.")

    _render_thread(thread_id)
    pending = database.get_pending(thread_id)
    if pending is not None:
        _render_approval(database, agent, actor, token, thread_id, pending)
        st.stop()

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
    st.sidebar.markdown("## QuickBasket")
    st.sidebar.caption("Support operations console")
    st.sidebar.markdown(
        f"<span class='qb-pill'>STAFF</span> {html.escape(display_text(actor))}",
        unsafe_allow_html=True,
    )
    st.sidebar.caption(f"Thread {thread_id[:8]}")
    page = st.sidebar.radio(
        "Navigation",
        ("Chat", "Dashboard", "Tickets", "Refunds", "Audit"),
        label_visibility="collapsed",
    )
    st.sidebar.divider()
    if st.sidebar.button("New chat", width="stretch"):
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
    return page


def main() -> None:
    """Render the authenticated production console."""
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