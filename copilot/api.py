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

from fastapi import Depends, FastAPI, HTTPException, Header, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from copilot.config import get_embeddings, get_model, get_vector_client, store_today
from copilot.customer_agent import (
    CustomerContext,
    build_customer_agent,
    check_login,
    chat_once,
    load_customers,
)
from copilot.knowledge import HelpSearch
from copilot.logs import log_event
from copilot.store import Store
from copilot.tickets import REASONS, TicketDesk, detect_handover
from copilot.triage import TicketTriage, triage_message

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

    def __init__(self, max_messages: int, window_seconds: int = _LOGIN_WINDOW_SECONDS) -> None:
        self.max_messages = max_messages
        self.window_seconds = window_seconds
        self.sessions: dict[str, _Session] = {}
        self.token_to_customer: dict[str, str] = {}
        self.message_windows: dict[str, _RateWindow] = {}
        self.login_attempts: dict[str, deque] = {}
        self.login_locks: dict[str, float] = {}

    def create_session(self, customer_id: str) -> str:
        token = secrets.token_urlsafe(32)
        session = _Session(token=token, customer_id=customer_id, created_at=time.time())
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
    return {
        "db_path": os.getenv("DB_PATH", default_db),
        "log_path": os.getenv("QUICKBASKET_LOG", default_log),
        "frontend_origin": os.getenv("FRONTEND_ORIGIN", ""),
        "max_messages": int(os.getenv("MAX_MESSAGES_PER_10_MIN", "20")),
        "collection": os.getenv("PINECONE_NAMESPACE", "quickbasket_help"),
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
    resolved_frontend = frontend_origin or settings["frontend_origin"]
    resolved_max = max_messages if max_messages is not None else settings["max_messages"]

    auth = _Auth(max_messages=resolved_max)
    app = FastAPI(title="QuickBasket Customer Assistant")

    if resolved_frontend:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[resolved_frontend],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    def require_customer(authorization: str | None = Header(None)) -> str:
        customer_id = auth.resolve_token(authorization)
        if customer_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Wrong customer ID or digits.",
            )
        return customer_id

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/login")
    def login(request: LoginRequest) -> Any:
        customer_id = request.customer_id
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
                detail="Too many wrong attempts. Try again later.",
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
                detail="Wrong customer ID or digits.",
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
                detail="Too many messages. Wait a few minutes and try again.",
            )

        agent = build_customer_agent(
            model=model,
            store=store,
            desk=desk,
            search=search,
            customers=customers,
            log_path=resolved_log_path,
        )

        # T4: handover detection before the agent runs.
        handover_reason = detect_handover(request.message)
        handover_ticket: dict[str, Any] | None = None
        if handover_reason is not None:
            reason_priority = dict(REASONS)
            try:
                triage = triage_message(request.message, model)
                category = triage.category or "other"
                priority = triage.priority if triage.priority else reason_priority[handover_reason]
            except Exception:
                category = "other"
                priority = reason_priority[handover_reason]
            handover_ticket = desk.create(
                customer_id=customer_id,
                reason=handover_reason,
                summary=" ".join(request.message.split())[:200],
                category=category,
                priority=priority,
            )
            log_event(
                resolved_log_path,
                "escalated",
                level="INFO",
                customer_id=customer_id,
                reason=handover_reason,
                ticket_id=handover_ticket.get("ticket_id", ""),
            )

        result = chat_once(agent, customer_id, request.chat_id, request.message)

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

        log_event(
            resolved_log_path,
            "message_out",
            thread_id=f"{customer_id}:{request.chat_id}",
            customer_id=customer_id,
            text=reply,
        )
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
    from fastapi.responses import JSONResponse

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


try:
    app = create_app()
except Exception as exc:  # pragma: no cover - production needs real settings
    # Never leave `app` as None: Vercel reports FUNCTION_INVOCATION_FAILED.
    app = _config_error_app(
        "Server configuration incomplete. Set GOOGLE_API_KEY, PINECONE_API_KEY, "
        f"and related settings in the host environment ({type(exc).__name__})."
    )
