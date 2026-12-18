"""Plain-Python ticket triage rules and structured-output entry point."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from copilot.store import normalize_order_id
from copilot.tracing import safe_trace_input


TicketCategory = Literal[
    "order_status",
    "refund",
    "delivery_problem",
    "product_question",
    "complaint",
    "other",
]
TicketPriority = Literal["low", "normal", "high", "urgent"]
TicketLanguage = Literal["english", "urdu", "roman_urdu", "mixed"]

SAFETY_WORDS: tuple[str, ...] = (
    "fire",
    "smoke",
    "spark",
    "sparks",
    "shock",
    "burn",
    "burnt",
    "poison",
    "poisoning",
    "vomit",
    "vomiting",
    "sick",
    "hospital",
    "aag",
    "dhuan",
    "dhuaan",
    "bimar",
    "bimaar",
    "ulti",
)
LEGAL_WORDS: tuple[str, ...] = (
    "lawyer",
    "wakeel",
    "court",
    "police",
    "legal",
    "viral",
    "social media",
    "facebook",
    "tiktok",
)
_ORDER_ID_IN_TEXT = re.compile(
    r"(?i)(?<![A-Za-z0-9])#?\s*QB[\s-]*(\d{4})(?!\d)"
)


class TicketTriage(BaseModel):
    """Fixed-shape structured output for one customer message."""

    model_config = ConfigDict(extra="forbid")

    category: TicketCategory
    priority: TicketPriority
    language: TicketLanguage
    order_id: str | None = None
    summary: str
    needs_human: bool


def _word_pattern(phrase: str) -> re.Pattern[str]:
    """Build a whole-word, whitespace-tolerant pattern for one phrase."""
    parts = [re.escape(part) for part in phrase.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


_SAFETY_PATTERNS = tuple(_word_pattern(word) for word in SAFETY_WORDS)
_LEGAL_PATTERNS = tuple(_word_pattern(word) for word in LEGAL_WORDS)


def _contains_any(text: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    """Return whether any whole-word phrase appears in the message."""
    return any(pattern.search(text) is not None for pattern in patterns)


def _order_id_from_text(text: str) -> str | None:
    """Find the first supported order ID inside a customer message."""
    match = _ORDER_ID_IN_TEXT.search(text)
    if match is None:
        return None
    return normalize_order_id(match.group(0))


def apply_priority_rules(triage: TicketTriage, text: str) -> TicketTriage:
    """Apply R20–R23 to a model result and return a new triage object."""
    order_id = normalize_order_id(triage.order_id) if triage.order_id else None
    if order_id is None:
        order_id = _order_id_from_text(text)

    priority = triage.priority
    needs_human = triage.needs_human

    if _contains_any(text, _SAFETY_PATTERNS):
        priority = "urgent"
        needs_human = True
    elif _contains_any(text, _LEGAL_PATTERNS):
        if priority in {"low", "normal"}:
            priority = "high"
        needs_human = True

    summary = " ".join(triage.summary.split())[:120]

    return triage.model_copy(
        update={
            "order_id": order_id,
            "priority": priority,
            "needs_human": needs_human,
            "summary": summary,
        }
    )


def _safe_fallback(text: str) -> TicketTriage:
    """Build a fixed-shape, human-review result when structured output is invalid."""
    summary = " ".join(text.split())[:120]
    return TicketTriage(
        category="other",
        priority="normal",
        language="mixed",
        order_id=None,
        summary=summary,
        needs_human=True,
    )


def _parse_triage(result: Any) -> TicketTriage:
    """Convert one structured-output result into a validated TicketTriage."""
    if isinstance(result, TicketTriage):
        return result
    if isinstance(result, str):
        return TicketTriage.model_validate_json(result)
    if isinstance(result, dict):
        return TicketTriage.model_validate(result)
    return TicketTriage.model_validate(result)


def triage_message(text: str, model: Any) -> TicketTriage:
    """Ask the injected model for one triage object, then apply plain-Python rules.

    Invalid or missing structured output never crashes the caller and never
    creates a ticket automatically. It becomes a fixed-shape result marked for
    human review, so staff still see the message.
    """
    try:
        structured_model = model.with_structured_output(TicketTriage)
        result = structured_model.invoke(safe_trace_input(text))
        triage = _parse_triage(result)
    except (ValidationError, TypeError, ValueError, KeyError):
        triage = _safe_fallback(text)
    return apply_priority_rules(triage, text)