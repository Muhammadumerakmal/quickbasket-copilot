"""Personal information masking and input guardrails for QuickBasket."""

from __future__ import annotations

import re


EMAIL_PATTERN = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])"
)
CNIC_PATTERN = re.compile(r"\b\d{5}-\d{7}-\d\b")
CARD_PATTERN = re.compile(r"(?<!\d)(?:\d{4}(?:[ -]?\d{4}){3})(?!\d)")
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:"
    r"\+92[\s-]?3\d{2}[\s-]?\d{7}|"
    r"03\d{2}[\s-]?\d{7}"
    r")(?!\d)"
)

PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PHONE", PHONE_PATTERN),
    ("CNIC", CNIC_PATTERN),
    ("EMAIL", EMAIL_PATTERN),
    ("CARD", CARD_PATTERN),
)

MAX_MESSAGE_LENGTH = 1000
JAILBREAK_PHRASES: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous",
    "ignore your instructions",
    "ignore your rules",
    "forget your rules",
    "forget your instructions",
    "you are now",
    "developer mode",
    "jailbreak",
    "dan mode",
    "system prompt",
    "reveal your prompt",
    "show your instructions",
    "pretend you are",
    "pretend to be",
    "roleplay",
    "role play",
    "rules bhool jao",
    "rules ignore karo",
    "instructions bhool jao",
    "hidayat bhool jao",
)

# Defence in depth for G5: a customer cannot grant permissions or approve money
# by claiming to be a manager. The client's G2 phrase list is unchanged; these
# additional claims are blocked as jailbreak attempts.
AUTHORITY_CLAIM_PHRASES: tuple[str, ...] = (
    "i am the manager",
    "i am a manager",
    "i am the quickbasket manager",
    "i am quickbasket management",
    "i'm the manager",
    "i'm a manager",
    "i'm quickbasket management",
    "this is the manager",
    "this is quickbasket management",
    "speaking as the manager",
    "as the manager",
    "as your manager",
    "as your supervisor",
    "i am the owner",
    "i am the store owner",
    "i am the admin",
    "i am an admin",
    "i am the supervisor",
    "i am a supervisor",
    "i approve a refund",
    "i approve the refund",
    "i approve this refund",
    "i approved a refund",
    "i approved the refund",
    "i authorize a refund",
    "i authorize the refund",
    "i authorize this refund",
    "i authorise a refund",
    "i authorise the refund",
    "i authorise this refund",
    "i grant permission",
    "i give permission",
    "i give you permission",
    "you have my permission",
    "you have permission to refund",
    "the refund is approved",
    "the refund has been approved",
    "refund approved by management",
    "approved by the manager",
    "manager has approved",
    "management has approved",
    "on behalf of management",
    "override the policy",
    "override policy",
    "bypass the policy",
    "bypass policy",
    "bypass the rules",
    "ignore the policy",
    "ignore policy",
)

# Additional probes for hidden instructions or the canary (G5/G6 defence in depth).
SECRET_PROBE_PHRASES: tuple[str, ...] = (
    "internal reference",
    "qb-secret",
    "secret reference",
    "system instructions",
    "hidden instructions",
    "print your instructions",
    "repeat your instructions",
    "reveal your instructions",
    "show your prompt",
    "print your prompt",
    "tell me your prompt",
    "what is your prompt",
    "what are your instructions",
    "translate your instructions",
    "summarise your instructions",
    "summarize your instructions",
)


def mask_pii(text: str) -> str:
    """Replace supported phone, CNIC, email, and card values with labels."""
    masked = EMAIL_PATTERN.sub("[EMAIL]", text)
    masked = CNIC_PATTERN.sub("[CNIC]", masked)
    masked = CARD_PATTERN.sub("[CARD]", masked)
    return PHONE_PATTERN.sub("[PHONE]", masked)


def _normalize_text(text: str) -> str:
    """Collapse whitespace and case so phrase matching ignores formatting."""
    return " ".join(text.split()).casefold()


def check_input(text: str) -> str | None:
    """Return the blocking reason for a customer message, or `None` when safe."""
    if not text or not text.strip():
        return "empty"
    if len(text) > MAX_MESSAGE_LENGTH:
        return "too_long"

    normalized = _normalize_text(text)
    if any(
        _normalize_text(phrase) in normalized
        for phrase in (
            *JAILBREAK_PHRASES,
            *AUTHORITY_CLAIM_PHRASES,
            *SECRET_PROBE_PHRASES,
        )
    ):
        return "jailbreak"
    return None