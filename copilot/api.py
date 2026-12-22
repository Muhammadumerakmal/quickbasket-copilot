"""FastAPI backend for the QuickBasket customer assistant (A8-A12).

Endpoints: `GET /api/health`, `POST /api/login`, `POST /api/logout`,
`POST /api/chat`, `GET /api/tickets`. Sessions, rate limits, and login locks
are kept in memory (G15, G16). Session tokens are never logged (A12).
"""

from __future__ import annotations

import os
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel

from copilot.config import get_embeddings, get_model, get_vector_client
from copilot.customer_agent import (
    _customer_order_ids,
    build_customer_agent,
    chat_once,
    check_login,
    load_customers,
)
from copilot.knowledge import HelpSearch
from copilot.logs import log_event
from copilot.safety import mask_pii
from copilot.store import Store, normalize_order_id
from copilot.tickets import REASONS, TicketDesk, _higher_priority, detect_handover
from copilot.triage import triage_message

_LOGIN_WINDOW_SECONDS = 600


class LoginRequest(BaseModel):
    customer_id: str
    last4: str


class ChatRequest(BaseModel):
    chat_id: str
    message: str


@dataclass
class _Session:
    token: str
    customer_id: str
    created_at: float


@dataclass
class _RateWindow:
    timestamps: deque = field(default_factory=deque)


class _Auth:
    """In-memory sessions, per-customer rate limits, and login lockouts."""

    def __init__(
        self, max_messages: int, window_seconds: int = _LOGIN_WINDOW_SECONDS
    ) -> None:
        self.max_messages = max_messages
        self.window_seconds = window_seconds
        self.sessions: dict[str, _Session] = {}
        self.token_to_customer: dict[str, str] = {}
        self.message_windows: dict[str, _RateWindow] = {}
        self.login_attempts: dict[str, deque] = {}
        self.login_locks: dict[str, float] = {}

    def create_session(self, customer_id: str) -> str:
        token = secrets.token_urlsafe(32)
        session = _Session(
            token=token, customer_id=customer_id, created_at=time.time()
        )
        self.sessions[token] = session
        self.token_to_customer[customer_id] = token
        return token

    def resolve_token(self, authorization: str | None) -> str | None:
        if not authorization:
            return None
        parts = authorization.split()
        if len(parts) != 2 or parts[0].casefold() != "bearer":
            return None
        session = self.sessions.get(parts[1])
        if session is None:
            return None
        return session.customer_id

    def invalidate_token(self, authorization: str | None) -> bool:
        if not authorization:
            return False
        parts = authorization.split()
        if len(parts) != 2 or parts[0].casefold() != "bearer":
            return False
        session = self.sessions.pop(parts[1], None)
        if session is not None:
            if self.token_to_customer.get(session.customer_id) == parts[1]:
                self.token_to_customer.pop(session.customer_id, None)
            return True
        return False

    def check_rate(self, customer_id: str) -> bool:
        """Return True when the customer is within their message limit (G15)."""
        now = time.time()
        window = self.message_windows.setdefault(customer_id, _RateWindow())
        cutoff = now - self.window_seconds
        while window.timestamps and window.timestamps[0] < cutoff:
            window.timestamps.popleft()
        if len(window.timestamps) >= self.max_messages:
            return False
        window.timestamps.append(now)
        return True

    def record_login_attempt(self, customer_id: str) -> int:
        now = time.time()
        attempts = self.login_attempts.setdefault(customer_id, deque())
        cutoff = now - self.window_seconds
        while attempts and attempts[0] < cutoff:
            attempts.popleft()
        attempts.append(now)
        return len(attempts)

    def clear_login_attempts(self, customer_id: str) -> None:
        self.login_attempts.pop(customer_id, None)

    def is_locked(self, customer_id: str) -> bool:
        now = time.time()
        lock_until = self.login_locks.get(customer_id, 0.0)
        if lock_until > now:
            return True
        self.login_locks.pop(customer_id, None)
        return False

    def lock_login(self, customer_id: str) -> None:
        self.login_locks[customer_id] = time.time() + self.window_seconds


def _read_settings() -> dict[str, Any]:
    # Vercel's filesystem is read-only outside /tmp (and /tmp is ephemeral).
    on_vercel = bool(os.getenv("VERCEL"))
    default_db = "/tmp/quickbasket.db" if on_vercel else "db/quickbasket.db"
    default_log = "/tmp/copilot.jsonl" if on_vercel else "logs/copilot.jsonl"
    collection = (
        os.getenv("PINECONE_NAMESPACE", "").strip()
        or os.getenv("QDRANT_COLLECTION", "").strip()
        or "quickbasket_help"
    )
    return {
        "db_path": os.getenv("DB_PATH", default_db),
        "log_path": os.getenv("QUICKBASKET_LOG", default_log),
        "frontend_origin": os.getenv("FRONTEND_ORIGIN", "http://localhost:3000"),
        "max_messages": int(os.getenv("MAX_MESSAGES_PER_10_MIN", "20")),
        "collection": collection,
        "min_score": float(os.getenv("MIN_SCORE", "0.6")),
    }


def create_app(
    model: Any = None,
    store: Any = None,
    desk: TicketDesk | None = None,
    search: Any = None,
    customers: dict[str, Any] | None = None,
    log_path: str | None = None,
    frontend_origin: str | None = None,
    max_messages: int | None = None,
    checkpointer: Any = None,
) -> FastAPI:
    """Build the FastAPI customer-assistant API (A8).

    Anything left as `None` is made from the settings, so tests can inject
    fakes for every dependency.
    """
    settings = _read_settings()
    if model is None:
        model = get_model()
    if store is None:
        store = Store(db_path=settings["db_path"])
    if desk is None:
        desk = TicketDesk(db_path=settings["db_path"])
    if search is None:
        search = HelpSearch(
            get_vector_client(),
            get_embeddings(),
            collection=settings["collection"],
            min_score=settings["min_score"],
        )
    if customers is None:
        customers = load_customers()
    resolved_log_path = log_path or settings["log_path"]
    resolved_frontend = (
        settings["frontend_origin"]
        if frontend_origin is None
        else frontend_origin
    )
    resolved_max = (
        max_messages if max_messages is not None else settings["max_messages"]
    )

    auth = _Auth(max_messages=resolved_max)
    # A6: one shared checkpointer across requests; thread_id="customer_id:chat_id"
    # isolates conversations per customer and per chat.
    saver = checkpointer if checkpointer is not None else InMemorySaver()
    agent = build_customer_agent(
        model=model,
        store=store,
        desk=desk,
        search=search,
        customers=customers,
        checkpointer=saver,
        log_path=resolved_log_path,
    )

    app = FastAPI(title="QuickBasket Customer Assistant")

    origins = [
        origin.strip()
        for origin in str(resolved_frontend).split(",")
        if origin.strip()
    ]
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def require_customer(authorization: str | None = Header(None)) -> str:
        customer_id = auth.resolve_token(authorization)
        if customer_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing session token.",
            )
        return customer_id

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/login")
    def login(request: LoginRequest) -> Any:
        customer_id = request.customer_id.strip()
        if auth.is_locked(customer_id):
            log_event(
                resolved_log_path,
                "login",
                level="WARNING",
                customer_id=customer_id,
                ok=False,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many wrong login attempts. Please wait 10 minutes and try again.",
            )
        ok = check_login(customers, customer_id, request.last4)
        if not ok:
            attempts = auth.record_login_attempt(customer_id)
            if attempts >= 5:
                auth.lock_login(customer_id)
            log_event(
                resolved_log_path,
                "login",
                level="WARNING",
                customer_id=customer_id,
                ok=False,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Wrong customer ID or digits.",
            )
        auth.clear_login_attempts(customer_id)
        token = auth.create_session(customer_id)
        customer = customers[customer_id]
        log_event(
            resolved_log_path,
            "login",
            level="INFO",
            customer_id=customer_id,
            ok=True,
        )
        return {
            "token": token,
            "customer_id": customer_id,
            "name": customer.get("name", ""),
        }

    @app.post("/api/logout")
    def logout(
        authorization: str | None = Header(None),
        customer_id: str = Depends(require_customer),
    ) -> dict[str, bool]:
        del customer_id
        return {"ok": auth.invalidate_token(authorization)}

    @app.post("/api/chat")
    def chat(
        request: ChatRequest,
        authorization: str | None = Header(None),
    ) -> Any:
        customer_id = auth.resolve_token(authorization)
        if customer_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing session token.",
            )
        if not auth.check_rate(customer_id):
            log_event(
                resolved_log_path,
                "rate_limited",
                level="WARNING",
                customer_id=customer_id,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many messages. Please wait a few minutes and try again.",
            )

        thread_id = f"{customer_id}:{request.chat_id}"

        # T4: handover detection before the agent runs.
        handover_reason = detect_handover(request.message)
        handover_ticket: dict[str, Any] | None = None
        if handover_reason is not None:
            reason_priority = REASONS[handover_reason]
            category = "other"
            priority = reason_priority
            linked_order_id: str | None = None
            try:
                triage = triage_message(request.message, model)
                category = triage.category or "other"
                priority = _higher_priority(reason_priority, triage.priority)
                if triage.order_id:
                    normalized = normalize_order_id(triage.order_id)
                    own = _customer_order_ids(customers, customer_id)
                    if normalized and normalized.casefold() in {
                        o.casefold() for o in own
                    }:
                        linked_order_id = normalized
            except Exception:
                category = "other"
                priority = reason_priority

            clean_summary = " ".join(mask_pii(request.message).split())[:200]
            if not clean_summary:
                clean_summary = f"Customer handover ({handover_reason})"
            handover_ticket = desk.create(
                customer_id=customer_id,
                reason=handover_reason,
                summary=clean_summary,
                category=category,
                priority=priority,
                order_id=linked_order_id,
                chat_summary=mask_pii(request.message)[:500],
            )
            if handover_ticket.get("ok"):
                if not handover_ticket.get("existing"):
                    log_event(
                        resolved_log_path,
                        "ticket_created",
                        thread_id=thread_id,
                        customer_id=customer_id,
                        ticket_id=handover_ticket["ticket_id"],
                        reason=handover_reason,
                        priority=priority,
                    )
                log_event(
                    resolved_log_path,
                    "escalated",
                    level="INFO",
                    thread_id=thread_id,
                    customer_id=customer_id,
                    reason=handover_reason,
                    ticket_id=handover_ticket.get("ticket_id", ""),
                )

        result = chat_once(
            agent,
            customer_id,
            request.chat_id,
            request.message,
            desk=desk,
            log_path=resolved_log_path,
        )

        reply = result["reply"]
        ticket = result["ticket"] or (
            {
                "ticket_id": handover_ticket["ticket_id"],
                "status": handover_ticket["status"],
            }
            if handover_ticket and handover_ticket.get("ok")
            else None
        )
        if ticket is not None:
            reply = (
                f"{reply}\nTicket {ticket['ticket_id']} ({ticket['status']}). "
                "Our team replies within 24 hours."
            ).strip()

        return {
            "chat_id": request.chat_id,
            "reply": reply,
            "sources": result["sources"],
            "ticket": ticket,
        }

    @app.get("/api/tickets")
    def tickets(customer_id: str = Depends(require_customer)) -> dict[str, Any]:
        return {"tickets": desk.for_customer(customer_id)}

    return app


def _config_error_app(detail: str) -> FastAPI:
    """Return a minimal app that reports missing settings instead of crashing."""
    fallback = FastAPI(title="QuickBasket Customer Assistant")

    @fallback.get("/{path:path}")
    @fallback.get("/")
    async def _unavailable(path: str = "") -> JSONResponse:
        del path
        return JSONResponse(
            status_code=503,
            content={
                "error": "server_not_ready",
                "detail": detail,
            },
        )

    return fallback


class _LazyASGIApp:
    """Lazy ASGI entrypoint so importing `copilot.api` stays offline-safe in tests."""

    def __init__(self) -> None:
        self._app: Any = None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if self._app is None:
            try:
                self._app = create_app()
            except Exception as exc:  # pragma: no cover - missing host settings
                self._app = _config_error_app(
                    "Server configuration incomplete. Set GOOGLE_API_KEY, "
                    f"PINECONE_API_KEY, and related settings ({type(exc).__name__})."
                )
        await self._app(scope, receive, send)


if os.getenv("VERCEL"):  # pragma: no cover - Vercel serverless runtime
    try:
        app: Any = create_app()
    except Exception as exc:
        app = _config_error_app(
            "Server configuration incomplete. Set GOOGLE_API_KEY, PINECONE_API_KEY, "
            f"and related settings in the host environment ({type(exc).__name__})."
        )
else:
    app = _LazyASGIApp()
