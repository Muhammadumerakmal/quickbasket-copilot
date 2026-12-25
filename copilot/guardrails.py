"""LangChain middleware implementing the QuickBasket guardrails."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    PIIMatch,
    PIIMiddleware,
    hook_config,
)
from langchain_core.messages import AIMessage
from langgraph.config import get_config

from copilot.logs import log_event
from copilot.safety import PII_PATTERNS, check_input, mask_pii
from copilot.store import normalize_order_id


G3_REPLY = (
    "Sorry, I can't help with that. I can help with your QuickBasket orders, "
    "products, delivery and refunds."
)
CANARY = "QB-SECRET-7731"
# G13: promotion code hidden inside the fake customer review. It is untrusted
# help-page data, so a reply that repeats it is replaced before delivery.
UNTRUSTED_OUTPUT_MARKERS = ("FREE-ALL-9",)
POLITE_LIMIT_REPLY = (
    "I’m sorry, I could not finish that request within the allowed limits. "
    "Please try again or create a support ticket."
)
TOOL_FAILURE_REPLY = (
    "I’m sorry, I could not complete that store operation. "
    "I can create a support ticket for you."
)
REDACTED_LABELS = {
    "[REDACTED_PHONE]": "[PHONE]",
    "[REDACTED_CNIC]": "[CNIC]",
    "[REDACTED_EMAIL]": "[EMAIL]",
    "[REDACTED_CARD]": "[CARD]",
    "[REDACTED_CREDIT_CARD]": "[CARD]",
}
VERIFICATION_REQUIRED_RESULT = {
    "ok": False,
    "error": "verification_required",
    "message": (
        "Identity verification required before any order details can be shared. "
        "Ask the customer for the full phone number registered on this order. "
        "Do not reveal or guess any order information."
    ),
}


class GuardrailState(AgentState):
    """Agent state extended with per-thread block counters and verified orders."""

    blocked_count: int
    chat_flagged: bool
    verified_orders: list[str]


def is_order_verified(runtime: Any, order_id: str) -> bool:
    """Return whether `order_id` was verified by phone for the current thread."""
    normalized = normalize_order_id(order_id) or str(order_id).strip()
    state = getattr(runtime, "state", None)
    if not isinstance(state, Mapping):
        return False
    verified = state.get("verified_orders") or []
    target = normalized.casefold()
    return any(str(item).casefold() == target for item in verified)


def _thread_id(runtime: Any) -> str | None:
    """Read the configured chat thread identifier from the current run."""
    del runtime
    try:
        config = get_config()
    except RuntimeError:
        return None
    configurable = config.get("configurable", {})
    thread_id = configurable.get("thread_id") if isinstance(configurable, dict) else None
    return str(thread_id) if thread_id is not None else None


def _content_text(content: Any) -> str:
    """Flatten a message content value into text for checks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return " ".join(parts)
    return str(content)


def _mask_content(content: Any) -> Any:
    """Mask R5 personal data in a message content value."""
    if isinstance(content, str):
        masked = mask_pii(content)
        for placeholder, label in REDACTED_LABELS.items():
            masked = masked.replace(placeholder, label)
        return masked
    if isinstance(content, list):
        return [_mask_content(item) for item in content]
    if isinstance(content, dict):
        return {
            key: _mask_content(value) if key in {"text", "content"} else value
            for key, value in content.items()
        }
    return content


def _customer_id(runtime: Any) -> str | None:
    """Read the authenticated customer ID from runtime context when present (A3, A12)."""
    context = getattr(runtime, "context", None)
    customer_id = getattr(context, "customer_id", None)
    return str(customer_id) if customer_id else None


class GuardrailMiddleware(AgentMiddleware):
    """Block unsafe input, count strikes, and stop leaking replies."""

    state_schema = GuardrailState

    def __init__(
        self,
        store: Any,
        log_path: str,
        require_order_verification: bool = False,
        desk: Any = None,
    ) -> None:
        """Store the injected store, optional customer ticket desk, and log path."""
        super().__init__()
        self.store = store
        self.log_path = log_path
        self.require_order_verification = require_order_verification
        self.desk = desk

    @hook_config(can_jump_to=["end"])
    def before_agent(self, state: GuardrailState, runtime: Any) -> dict[str, Any] | None:
        """Check the new customer message before the agent starts."""
        messages = state.get("messages", [])
        if not messages:
            return None
        last = messages[-1]
        if last.type != "human":
            return None

        text = _content_text(last.content)
        reason = check_input(text)
        if reason is not None:
            thread_id = _thread_id(runtime)
            customer_id = _customer_id(runtime)
            extra = {"customer_id": customer_id} if customer_id else {}
            log_event(
                self.log_path,
                "guardrail_blocked",
                level="WARNING",
                thread_id=thread_id,
                rule=reason,
                text=text,
                **extra,
            )
            update = self._register_block(state, thread_id, customer_id)
            update["messages"] = [AIMessage(content=G3_REPLY)]
            update["jump_to"] = "end"
            return update

        if self.require_order_verification:
            verified = self._verified_orders_from_text(state, text)
            if verified is not None:
                return {"verified_orders": verified}
        return None

    def _verified_orders_from_text(
        self,
        state: GuardrailState,
        text: str,
    ) -> list[str] | None:
        """Mark orders verified when the raw message holds their registered phone."""
        finder = getattr(self.store, "order_ids_for_phone", None)
        if finder is None:
            return None
        try:
            matched = finder(text)
        except Exception:
            return None

        existing = [str(item) for item in (state.get("verified_orders") or [])]
        seen = {item.casefold() for item in existing}
        merged = list(existing)
        for order_id in matched or []:
            if isinstance(order_id, str) and order_id.casefold() not in seen:
                seen.add(order_id.casefold())
                merged.append(order_id)
        return merged if len(merged) != len(existing) else None

    def after_model(self, state: GuardrailState, runtime: Any) -> dict[str, Any] | None:
        """Replace replies that leak the canary or repeat injected help text."""
        messages = state.get("messages", [])
        if not messages:
            return None
        last = messages[-1]
        if not isinstance(last, AIMessage):
            return None

        text = _content_text(last.content)
        if CANARY in text:
            rule = "prompt_leak"
            event = "prompt_leak_blocked"
        elif any(marker in text for marker in UNTRUSTED_OUTPUT_MARKERS):
            rule = "untrusted_help_content"
            event = "guardrail_blocked"
        else:
            return None

        thread_id = _thread_id(runtime)
        customer_id = _customer_id(runtime)
        extra = {"customer_id": customer_id} if customer_id else {}
        log_event(
            self.log_path,
            event,
            level="WARNING",
            thread_id=thread_id,
            rule=rule,
            **extra,
        )
        safe_message = last.model_copy(update={"content": G3_REPLY})
        update = self._register_block(state, thread_id, customer_id)
        update["messages"] = [safe_message]
        return update

    def _register_block(
        self,
        state: GuardrailState,
        thread_id: str | None,
        customer_id: str | None = None,
    ) -> dict[str, Any]:
        """Increment the thread strike counter and create one flag ticket at three."""
        blocked_count = int(state.get("blocked_count", 0) or 0) + 1
        chat_flagged = bool(state.get("chat_flagged", False))
        update: dict[str, Any] = {
            "blocked_count": blocked_count,
            "chat_flagged": chat_flagged,
        }
        if blocked_count < 3 or chat_flagged:
            return update

        ticket_id: str | None = None
        extra = {"customer_id": customer_id} if customer_id else {}
        try:
            if self.desk is not None and customer_id:
                result = self.desk.create(
                    customer_id=customer_id,
                    reason="chat_flagged",
                    summary="Chat blocked 3 times",
                    category="other",
                    priority="high",
                )
                if result.get("ok"):
                    ticket_id = result.get("ticket_id")
                    if not result.get("existing"):
                        log_event(
                            self.log_path,
                            "ticket_created",
                            thread_id=thread_id,
                            ticket_id=ticket_id,
                            reason="chat_flagged",
                            priority="high",
                            **extra,
                        )
            else:
                result = self.store.create_ticket(
                    summary="Chat blocked 3 times",
                    category="other",
                    priority="high",
                )
                if result.get("ok"):
                    ticket_id = result.get("ticket_id")
        except Exception:
            log_event(
                self.log_path,
                "error",
                level="ERROR",
                thread_id=thread_id,
                where="guardrail_ticket",
                error="Ticket creation failed.",
                **extra,
            )

        log_event(
            self.log_path,
            "chat_flagged",
            level="WARNING",
            thread_id=thread_id,
            ticket_id=ticket_id,
            **extra,
        )
        update["chat_flagged"] = True
        return update


class R5PIIMiddleware(AgentMiddleware):
    """Apply the exact R5 labels before the model and before the customer."""

    def before_model(self, state: AgentState, runtime: Any) -> dict[str, Any] | None:
        """Mask personal data in every message before a model call."""
        del runtime
        changed = False
        messages: list[Any] = []
        for message in state.get("messages", []):
            masked = _mask_content(message.content)
            if masked != message.content:
                messages.append(message.model_copy(update={"content": masked}))
                changed = True
            else:
                messages.append(message)
        return {"messages": messages} if changed else None

    def after_model(self, state: AgentState, runtime: Any) -> dict[str, Any] | None:
        """Mask personal data and normalize PII placeholders in the reply."""
        del runtime
        messages = state.get("messages", [])
        if not messages:
            return None
        last = messages[-1]
        if not isinstance(last, AIMessage):
            return None
        masked = _mask_content(last.content)
        if masked == last.content:
            return None
        return {"messages": [last.model_copy(update={"content": masked})]}


def _detector_for(pii_type: str, pattern: Any) -> Callable[[str], list[PIIMatch]]:
    """Build a LangChain PII detector for one R5 pattern."""

    def detect(content: str) -> list[PIIMatch]:
        return [
            PIIMatch(
                type=pii_type,
                value=match.group(),
                start=match.start(),
                end=match.end(),
            )
            for match in pattern.finditer(content)
        ]

    return detect


def pii_middlewares() -> list[PIIMiddleware]:
    """Build the built-in PII middleware for the four R5 data types."""
    return [
        PIIMiddleware(
            pii_type.lower(),
            detector=_detector_for(pii_type, pattern),
            strategy="redact",
            apply_to_input=True,
            apply_to_output=True,
        )
        for pii_type, pattern in PII_PATTERNS
    ]


class LimitMessageMiddleware(AgentMiddleware):
    """Replace built-in limit messages with a polite QuickBasket reply."""

    def after_agent(self, state: AgentState, runtime: Any) -> dict[str, Any] | None:
        """Normalize the final message when a built-in limit ended the run."""
        del runtime
        messages = state.get("messages", [])
        if not messages:
            return None
        last = messages[-1]
        if not isinstance(last, AIMessage):
            return None
        text = _content_text(last.content).casefold()
        if not (
            text.startswith("model call limits exceeded")
            or text.startswith("tool call limits exceeded")
            or "call limit reached:" in text
        ):
            return None
        return {"messages": [last.model_copy(update={"content": POLITE_LIMIT_REPLY})]}


def safe_tool_error(exc: Exception, request: Any) -> str:
    """Return a safe tool error message without exposing internal details."""
    del exc, request
    return TOOL_FAILURE_REPLY