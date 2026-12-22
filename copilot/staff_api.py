"""FastAPI backend for the guarded QuickBasket support copilot.

The API is a thin transport layer: it reuses the existing agent, middleware,
store rules, persistent records, audit service, and JSON Lines logging. It does
not reimplement refund or ticket business rules.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain_core.messages import AIMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from copilot import config
from copilot.agent import build_agent
from copilot.auth import authenticate, credentials_configured
from copilot.database import Database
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


THREAD_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
FALLBACK_REPLY = (
    "I’m sorry, I could not complete that response. "
    "Please try again or create a support ticket."
)
TICKET_CATEGORIES = (
    "order_status",
    "refund",
    "delivery_problem",
    "product_question",
    "complaint",
    "other",
)
TICKET_PRIORITIES = ("low", "normal", "high", "urgent")
DEFAULT_LOG_PATH = Path("logs/copilot.jsonl")
DEFAULT_DB_PATH = Path("var/quickbasket.db")
AUTH_SCHEME = "bearer"

if os.getenv("VERCEL"):
    # Serverless filesystems are read-only outside /tmp.
    DEFAULT_LOG_PATH = Path("/tmp/copilot.jsonl")
    DEFAULT_DB_PATH = Path("/tmp/quickbasket.db")


def _usable_text(value: str) -> str | None:
    """Drop empty or underscore-only content blocks some models emit as filler."""
    cleaned = value.strip()
    if not cleaned or set(cleaned) <= {"_"}:
        return None
    return cleaned


class ChatRequest(BaseModel):
    """One customer message inside an explicit conversation thread."""

    thread_id: str = Field(min_length=1, max_length=128, pattern=THREAD_PATTERN.pattern)
    message: str = Field(max_length=10_000)


class LoginRequest(BaseModel):
    """Staff credentials for a short-lived opaque API session."""

    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=500)


class LoginResponse(BaseModel):
    """Opaque token to send in `Authorization: Bearer <token>`."""

    token: str
    username: str


class ApprovalRequest(BaseModel):
    """Staff decision for the pending refund of one thread."""

    thread_id: str = Field(min_length=1, max_length=128, pattern=THREAD_PATTERN.pattern)
    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=1, max_length=500)


class ApprovalRequestOut(BaseModel):
    """A pending refund request safe to show to staff."""

    name: str
    args: dict[str, Any]


class ApprovalOut(BaseModel):
    """The pending refund details for a thread."""

    thread_id: str
    requests: list[ApprovalRequestOut]


class ChatResponse(BaseModel):
    """Either a guarded reply or a refund waiting for staff."""

    thread_id: str
    status: Literal["reply", "approval_required"]
    reply: str | None = None
    approval: ApprovalOut | None = None


class TicketOut(BaseModel):
    """A persisted ticket record without internal session identifiers."""

    ticket_id: str
    summary: str
    category: str
    priority: str
    order_id: str | None
    status: str
    created_at: str


class RefundOut(BaseModel):
    """A persisted refund record without internal session identifiers."""

    refund_id: str
    order_id: str
    sku: str
    reason: str
    amount: int
    decision: str
    actor: str
    created_at: str


class RefundDecisionOut(BaseModel):
    """One audited staff refund decision, including rejections."""

    id: int
    created_at: str
    actor: str
    decision: Literal["approve", "reject"]
    thread_id: str
    requests: list[dict[str, Any]]


class TicketStatusRequest(BaseModel):
    """A validated ticket status change."""

    status: Literal["open", "in_progress", "resolved", "closed"]


class MessageOut(BaseModel):
    """One stored chat message, masked for display."""

    id: int
    role: str
    content: str
    created_at: str


class AuditOut(BaseModel):
    """One staff audit record."""

    id: int
    created_at: str
    actor: str
    action: str
    target: str
    details: dict[str, Any]


class LogSummaryOut(BaseModel):
    """The exact log summary counters."""

    messages_in: int
    messages_out: int
    tool_calls: int
    tool_errors: int
    blocked: int
    refunds_approved: int
    refunds_rejected: int
    errors: int


class HealthOut(BaseModel):
    """Liveness response with no configuration secrets."""

    status: str
    service: str


@dataclass
class _ThreadContext:
    """A guarded agent and persistent store for one conversation."""

    store: PersistentStore
    agent: Any


@dataclass
class _Limits:
    """Server-side rate limits for API actions."""

    chat: int = 20
    approval: int = 10
    ticket: int = 20
    login: int = 5
    window_seconds: int = 300


def _int_env(name: str, default: int) -> int:
    """Read a positive integer setting, falling back safely."""
    try:
        value = int(os.getenv(name, "").strip())
    except ValueError:
        return default
    return value if value > 0 else default


def _mask(value: Any) -> str:
    """Mask personal data in any value before it is displayed or stored."""
    return mask_pii("" if value is None else str(value))


def _message_text(content: Any) -> str:
    """Flatten LangChain message content into displayable text."""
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


def _final_reply(messages: list[Any]) -> str:
    """Return the last non-empty assistant text reply."""
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            text = _message_text(message.content).strip()
            if text:
                return mask_pii(text)
    return FALLBACK_REPLY


def _pending_requests(interrupts: Any) -> list[dict[str, Any]]:
    """Extract only well-formed refund requests from an interrupt."""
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
                requests.append(
                    {
                        "name": "issue_refund",
                        "args": {
                            key: _mask(arg) if isinstance(arg, str) else arg
                            for key, arg in action["args"].items()
                        },
                    }
                )
    return requests


def _public_ticket(row: dict[str, Any]) -> dict[str, Any]:
    """Return a ticket without internal session identifiers or raw PII."""
    return {
        "ticket_id": row["ticket_id"],
        "summary": _mask(row.get("summary")),
        "category": row.get("category"),
        "priority": row.get("priority"),
        "order_id": _mask(row.get("order_id")) if row.get("order_id") else None,
        "status": row.get("status"),
        "created_at": row.get("created_at"),
    }


def _public_refund(row: dict[str, Any]) -> dict[str, Any]:
    """Return a refund without internal session identifiers or raw PII."""
    return {
        "refund_id": row["refund_id"],
        "order_id": _mask(row.get("order_id")),
        "sku": _mask(row.get("sku")),
        "reason": _mask(row.get("reason")),
        "amount": int(row.get("amount", 0)),
        "decision": row.get("decision"),
        "actor": _mask(row.get("actor")),
        "created_at": row.get("created_at"),
    }


def _sqlite_checkpointer(path: Path) -> Any:
    """Create a persistent LangGraph checkpointer sharing the app database."""
    from langgraph.checkpoint.sqlite import SqliteSaver

    connection = sqlite3.connect(str(path), check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return saver


def _token_from_request(request: Request) -> str | None:
    """Read an opaque staff token from either supported header."""
    token = request.headers.get("x-staff-token")
    if token:
        return token.strip()
    authorization = request.headers.get("authorization", "")
    scheme, _, value = authorization.partition(" ")
    if scheme.casefold() == AUTH_SCHEME and value.strip():
        return value.strip()
    return None


def _optional_actor(request: Request) -> str | None:
    """Return an authenticated actor, or `None` when no token was supplied."""
    token = _token_from_request(request)
    if token is None:
        return None
    owner = request.app.state.database.session_owner(token)
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired staff session.",
        )
    return owner


def require_staff(request: Request) -> str:
    """Dependency: reject requests without a valid staff session."""
    actor = _optional_actor(request)
    if actor is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Staff authentication is required.",
        )
    return actor


def _allow(db: Database, bucket: str, limit: int, window: int) -> None:
    """Apply a rolling-window limit, failing closed with HTTP 429."""
    try:
        allowed = db.allow_rate(bucket, limit=limit, window_seconds=window)
    except Exception:
        allowed = False
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit reached. Wait a few minutes and try again.",
            headers={"Retry-After": str(window)},
        )


def _context(
    request: Request,
    thread_id: str,
    actor: str | None,
) -> _ThreadContext:
    """Return or build the isolated agent/store context for one thread."""
    state = request.app.state
    with state.contexts_lock:
        context = state.contexts.get(thread_id)
        if context is None:
            store = PersistentStore(
                state.database,
                session_id=thread_id,
                actor=actor or "api",
            )
            try:
                model = state.model_factory()
                agent = build_agent(
                    model,
                    store,
                    checkpointer=state.checkpointer,
                    log_path=str(state.log_path),
                    require_order_verification=True,
                )
            except ValueError:
                log_event(
                    state.log_path,
                    "error",
                    level="ERROR",
                    where="api:model",
                    error="Model configuration is invalid.",
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="The copilot model is not configured.",
                ) from None
            except Exception:
                log_event(
                    state.log_path,
                    "error",
                    level="ERROR",
                    where="api:agent",
                    error="Agent construction failed.",
                )
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="The copilot is temporarily unavailable.",
                ) from None
            context = _ThreadContext(store=store, agent=agent)
            state.contexts[thread_id] = context
        if actor:
            context.store.actor = actor
        return context


def _invoke(
    request: Request,
    context: _ThreadContext,
    payload: Any,
    thread_id: str,
) -> dict[str, Any]:
    """Run one guarded turn, returning a safe error if it fails."""
    try:
        with request.app.state.invoke_lock:
            result = context.agent.invoke(
                payload,
                config={"configurable": {"thread_id": thread_id}},
            )
    except Exception as error:
        log_event(
            request.app.state.log_path,
            "error",
            level="ERROR",
            thread_id=thread_id,
            where="api:chat",
            error=f"Guarded turn failed ({type(error).__name__}).",
        )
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
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "The AI service is temporarily rate-limited. "
                    "Please retry in a few minutes."
                ),
            ) from None
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The copilot could not complete that request safely.",
        ) from None
    if not isinstance(result, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The copilot returned an unexpected result.",
        )
    return result


def _rate_key(request: Request, actor: str | None, prefix: str) -> str:
    """Build an isolation-aware rate-limit bucket key."""
    identity = actor or (
        request.client.host if request.client is not None else "unknown"
    )
    return f"{prefix}:{identity}"


def _anonymous_client_key(request: Request) -> str:
    """Hash the caller host and user agent to bind anonymous chat threads."""
    host = request.client.host if request.client is not None else "unknown"
    user_agent = request.headers.get("user-agent", "")
    return hashlib.sha256(f"{host}\0{user_agent}".encode("utf-8")).hexdigest()


def create_app(
    *,
    model: Any | None = None,
    model_factory: Callable[[], Any] | None = None,
    database: Database | None = None,
    db_path: str | Path | None = None,
    checkpointer: Any | None = None,
    log_path: str | Path | None = None,
) -> FastAPI:
    """Build the API with injectable model, database, checkpointer, and log path."""
    database = database or Database(
        db_path or os.getenv("QUICKBASKET_DB", str(DEFAULT_DB_PATH))
    )
    database.initialize()
    resolved_log = Path(
        log_path or os.getenv("QUICKBASKET_LOG", str(DEFAULT_LOG_PATH))
    )

    if checkpointer is None:
        checkpointer = _sqlite_checkpointer(database.path)

    shared_model = model

    def default_model_factory() -> Any:
        nonlocal shared_model
        if shared_model is None:
            shared_model = config.get_model()
        return shared_model

    app = FastAPI(
        title="QuickBasket Support Copilot API",
        version="0.1.0",
        description=(
            "Guarded support backend. Refunds always require authenticated staff "
            "approval, and store rules are re-checked server-side."
        ),
    )
    app.state.database = database
    app.state.checkpointer = checkpointer
    app.state.log_path = resolved_log
    app.state.contexts = {}
    app.state.contexts_lock = threading.RLock()
    app.state.invoke_lock = threading.RLock()
    app.state.model_factory = model_factory or default_model_factory
    app.state.limits = _Limits(
        chat=_int_env("API_CHAT_LIMIT", 20),
        approval=_int_env("API_APPROVAL_LIMIT", 10),
        ticket=_int_env("API_TICKET_LIMIT", 20),
        login=_int_env("API_LOGIN_LIMIT", 5),
        window_seconds=_int_env("API_RATE_WINDOW_SECONDS", 300),
    )

    origins = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "").split(",")
        if origin.strip()
    ]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH"],
            allow_headers=["Authorization", "Content-Type", "X-Staff-Token"],
        )

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Callable[..., Any]) -> Any:
        """Add conservative browser security headers to every response."""
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(ActionError)
    async def action_error(_: Request, exc: ActionError) -> JSONResponse:
        """Return safe validation errors for staff actions."""
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": str(exc)},
        )

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
        """Log a safe marker and never expose an internal traceback."""
        log_event(
            resolved_log,
            "error",
            level="ERROR",
            where=f"api:{request.url.path}",
            error=f"Unhandled {type(exc).__name__}.",
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    @app.get("/health", response_model=HealthOut, tags=["system"])
    def health() -> dict[str, str]:
        """Report that the API process is alive without leaking configuration."""
        return {"status": "ok", "service": "quickbasket-copilot"}

    @app.post("/auth/login", response_model=LoginResponse, tags=["staff"])
    def login(payload: LoginRequest, request: Request) -> dict[str, str]:
        """Authenticate a staff member and issue an opaque API token."""
        if not credentials_configured():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Staff authentication is not configured.",
            )
        limits: _Limits = request.app.state.limits
        _allow(
            database,
            f"login:{payload.username.strip().casefold()}",
            limits.login,
            limits.window_seconds,
        )
        _allow(
            database,
            _rate_key(request, None, "login-ip"),
            limits.login,
            limits.window_seconds,
        )
        if not authenticate(payload.username, payload.password):
            log_event(
                resolved_log,
                "staff_action",
                actor=_mask(payload.username),
                action="login_failed",
                target="session",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )
        actor = payload.username.strip()
        token = secrets.token_urlsafe(32)
        database.bind_session(token, actor)
        record_staff_event(
            database=database,
            actor=actor,
            action="login",
            target="session",
            log_path=resolved_log,
        )
        return {"token": token, "username": actor}

    @app.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["staff"])
    def logout(request: Request, actor: str = Depends(require_staff)) -> None:
        """Invalidate the current opaque token and audit the action."""
        token = _token_from_request(request)
        if token:
            database.delete_session(token)
        record_staff_event(
            database=database,
            actor=actor,
            action="logout",
            target="session",
            log_path=resolved_log,
        )

    @app.post("/chat", response_model=ChatResponse, tags=["chat"])
    def chat(payload: ChatRequest, request: Request) -> dict[str, Any]:
        """Run one guarded customer message in an isolated thread."""
        if THREAD_PATTERN.fullmatch(payload.thread_id) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="thread_id contains unsupported characters.",
            )
        actor = _optional_actor(request)
        owner = database.thread_owner(payload.thread_id)
        if owner is not None and owner != actor:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This thread belongs to another staff session.",
            )
        if actor is not None:
            try:
                database.bind_thread_owner(payload.thread_id, actor)
            except ValueError as error:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
                ) from error
        else:
            try:
                database.bind_thread_client(
                    payload.thread_id, _anonymous_client_key(request)
                )
            except ValueError as error:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
                ) from error

        limits: _Limits = request.app.state.limits
        _allow(
            database,
            _rate_key(request, actor, "chat"),
            limits.chat,
            limits.window_seconds,
        )
        log_event(
            resolved_log,
            "message_in",
            thread_id=payload.thread_id,
            text=payload.message,
            chars=len(payload.message),
        )
        database.insert_message(payload.thread_id, "user", mask_pii(payload.message))

        context = _context(request, payload.thread_id, actor)
        result = _invoke(
            request,
            context,
            {"messages": [{"role": "user", "content": payload.message}]},
            payload.thread_id,
        )
        interrupts = result.get("__interrupt__")
        if interrupts:
            requests = _pending_requests(interrupts)
            if not requests:
                database.clear_pending(payload.thread_id)
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="The approval request was malformed and cannot be authorized.",
                )
            database.set_pending(payload.thread_id, payload.thread_id, requests)
            return {
                "thread_id": payload.thread_id,
                "status": "approval_required",
                "reply": None,
                "approval": {"thread_id": payload.thread_id, "requests": requests},
            }

        reply = _final_reply(result.get("messages", []))
        database.clear_pending(payload.thread_id)
        log_event(
            resolved_log,
            "message_out",
            thread_id=payload.thread_id,
            text=reply,
        )
        database.insert_message(payload.thread_id, "assistant", reply)
        return {
            "thread_id": payload.thread_id,
            "status": "reply",
            "reply": reply,
            "approval": None,
        }

    @app.get(
        "/approvals/{thread_id}",
        response_model=ApprovalOut,
        tags=["staff"],
    )
    def get_approval(
        thread_id: str,
        request: Request,
        actor: str = Depends(require_staff),
    ) -> dict[str, Any]:
        """Return the pending refund for a thread, if one exists."""
        owner = database.thread_owner(thread_id)
        if owner is not None and owner != actor:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This thread belongs to another staff session.",
            )
        pending = database.get_pending(thread_id)
        if pending is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No pending refund approval for this thread.",
            )
        requests = _pending_requests(
            [{"value": {"action_requests": pending.get("requests", [])}}]
        )
        if not requests:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The pending approval is malformed and cannot be authorized.",
            )
        return {"thread_id": thread_id, "requests": requests}

    @app.post("/approve", response_model=ChatResponse, tags=["staff"])
    def approve(
        payload: ApprovalRequest,
        request: Request,
        actor: str = Depends(require_staff),
    ) -> dict[str, Any]:
        """Apply an authenticated staff decision and resume the same thread."""
        owner = database.thread_owner(payload.thread_id)
        if owner is not None and owner != actor:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This thread belongs to another staff session.",
            )
        if owner is None:
            try:
                database.bind_thread_owner(payload.thread_id, actor)
            except ValueError as error:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN, detail=str(error)
                ) from error

        pending = database.get_pending(payload.thread_id)
        if pending is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No refund is waiting for approval in this thread.",
            )
        requests = pending.get("requests", [])
        if not isinstance(requests, list) or not requests:
            database.clear_pending(payload.thread_id)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The pending approval is malformed and cannot be authorized.",
            )

        limits: _Limits = request.app.state.limits
        _allow(
            database,
            _rate_key(request, actor, "approval"),
            limits.approval,
            limits.window_seconds,
        )
        try:
            record_refund_decision(
                database=database,
                actor=actor,
                session_id=payload.thread_id,
                requests=requests,
                decision=payload.decision,
                reason=payload.reason,
                log_path=resolved_log,
                session_owner=owner,
            )
        except ActionError as error:
            record_staff_event(
                database=database,
                actor=actor,
                action="refund_decision_failed",
                target=payload.thread_id,
                log_path=resolved_log,
                details={"error": str(error)},
            )
            raise

        context = _context(request, payload.thread_id, actor)
        decisions = [
            {"type": "approve"}
            if payload.decision == "approve"
            else {"type": "reject", "message": payload.reason.strip()}
            for _ in requests
        ]
        result = _invoke(
            request,
            context,
            Command(resume={"decisions": decisions}),
            payload.thread_id,
        )
        interrupts = result.get("__interrupt__")
        if interrupts:
            new_requests = _pending_requests(interrupts)
            if new_requests:
                database.set_pending(
                    payload.thread_id, payload.thread_id, new_requests
                )
                return {
                    "thread_id": payload.thread_id,
                    "status": "approval_required",
                    "reply": None,
                    "approval": {
                        "thread_id": payload.thread_id,
                        "requests": new_requests,
                    },
                }
            database.clear_pending(payload.thread_id)

        reply = _final_reply(result.get("messages", []))
        database.clear_pending(payload.thread_id)
        log_event(
            resolved_log,
            "message_out",
            thread_id=payload.thread_id,
            text=reply,
        )
        database.insert_message(payload.thread_id, "assistant", reply)
        return {
            "thread_id": payload.thread_id,
            "status": "reply",
            "reply": reply,
            "approval": None,
        }

    @app.get("/tickets", response_model=list[TicketOut], tags=["staff"])
    def list_tickets(
        actor: str = Depends(require_staff),
        search: str = Query(default="", max_length=200),
        category: Literal[
            "order_status",
            "refund",
            "delivery_problem",
            "product_question",
            "complaint",
            "other",
        ]
        | None = None,
        priority: Literal["low", "normal", "high", "urgent"] | None = None,
        status_filter: Literal["open", "in_progress", "resolved", "closed"] | None = Query(
            default=None, alias="status"
        ),
    ) -> list[dict[str, Any]]:
        """List persisted tickets with search and filters."""
        del actor
        rows = database.list_tickets(
            search=search,
            category=category,
            priority=priority,
            status=status_filter,
        )
        return [_public_ticket(row) for row in rows]

    @app.get("/tickets/{ticket_id}", response_model=TicketOut, tags=["staff"])
    def get_ticket(
        ticket_id: str,
        actor: str = Depends(require_staff),
    ) -> dict[str, Any]:
        """Return one persisted ticket."""
        del actor
        row = database.get_ticket(ticket_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
            )
        return _public_ticket(row)

    @app.patch("/tickets/{ticket_id}", response_model=TicketOut, tags=["staff"])
    def patch_ticket(
        ticket_id: str,
        payload: TicketStatusRequest,
        request: Request,
        actor: str = Depends(require_staff),
    ) -> dict[str, Any]:
        """Validate, persist, and audit a ticket status change."""
        limits: _Limits = request.app.state.limits
        _allow(
            database,
            _rate_key(request, actor, "ticket"),
            limits.ticket,
            limits.window_seconds,
        )
        update_ticket_status(
            database=database,
            actor=actor,
            ticket_id=ticket_id,
            status=payload.status,
            log_path=resolved_log,
        )
        row = database.get_ticket(ticket_id)
        if row is None:  # pragma: no cover - guarded by the service
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found."
            )
        return _public_ticket(row)

    @app.get("/refunds", response_model=list[RefundOut], tags=["staff"])
    def list_refunds(
        actor: str = Depends(require_staff),
        search: str = Query(default="", max_length=200),
        decision: Literal["approve", "reject"] | None = None,
    ) -> list[dict[str, Any]]:
        """List persisted refund transactions with filters."""
        del actor
        rows = database.list_refunds(search=search, decision=decision)
        return [_public_refund(row) for row in rows]

    @app.get("/refunds/{refund_id}", response_model=RefundOut, tags=["staff"])
    def get_refund(
        refund_id: str,
        actor: str = Depends(require_staff),
    ) -> dict[str, Any]:
        """Return one persisted refund transaction."""
        del actor
        row = database.get_refund(refund_id)
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Refund not found."
            )
        return _public_refund(row)

    @app.get(
        "/refund-decisions",
        response_model=list[RefundDecisionOut],
        tags=["staff"],
    )
    def refund_decisions(
        actor: str = Depends(require_staff),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        """List audited approve/reject decisions, including rejected refunds."""
        del actor
        decisions: list[dict[str, Any]] = []
        for record in database.list_audit(limit):
            action = str(record.get("action", ""))
            if action not in {"refund_approve", "refund_reject"}:
                continue
            details = record.get("details", {})
            requests = details.get("requests", []) if isinstance(details, dict) else []
            decisions.append(
                {
                    "id": record["id"],
                    "created_at": record["created_at"],
                    "actor": _mask(record.get("actor")),
                    "decision": action.removeprefix("refund_"),
                    "thread_id": record.get("target"),
                    "requests": requests if isinstance(requests, list) else [],
                }
            )
        return decisions

    @app.get("/logs/summary", response_model=LogSummaryOut, tags=["staff"])
    def logs_summary(actor: str = Depends(require_staff)) -> dict[str, int]:
        """Return the privacy-safe JSON Lines summary counters."""
        del actor
        return summarize_logs(resolved_log)

    @app.get("/dashboard", tags=["staff"])
    def dashboard(actor: str = Depends(require_staff)) -> dict[str, Any]:
        """Return real persisted statistics combined with log counters."""
        del actor
        return dashboard_snapshot(database, resolved_log)

    @app.get(
        "/threads/{thread_id}/messages",
        response_model=list[MessageOut],
        tags=["staff"],
    )
    def thread_messages(
        thread_id: str,
        actor: str = Depends(require_staff),
    ) -> list[dict[str, Any]]:
        """Return the masked stored chat for one thread."""
        owner = database.thread_owner(thread_id)
        if owner is not None and owner != actor:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This thread belongs to another staff session.",
            )
        return [
            {
                "id": row["id"],
                "role": row["role"],
                "content": _mask(row["content"]),
                "created_at": row["created_at"],
            }
            for row in database.list_messages(thread_id)
        ]

    @app.get("/audit", response_model=list[AuditOut], tags=["staff"])
    def audit_trail(
        actor: str = Depends(require_staff),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        """Return the newest staff audit records."""
        del actor
        return database.list_audit(limit)

    return app


# Convenience ASGI app for `uvicorn copilot.staff_api:app`. Tests should use
# `create_app(...)` so they can inject a fake model, temporary database, and
# in-memory checkpointer.
try:
    app = create_app()
except Exception as exc:  # pragma: no cover - never leave app unset on hosts
    from fastapi.responses import JSONResponse

    app = FastAPI(title="QuickBasket Support Copilot API")

    @app.get("/{path:path}")
    @app.get("/")
    async def _staff_unavailable(path: str = "") -> JSONResponse:
        del path
        return JSONResponse(
            status_code=503,
            content={
                "error": "server_not_ready",
                "detail": (
                    "Staff API configuration incomplete "
                    f"({type(exc).__name__}). Set required environment variables."
                ),
            },
        )