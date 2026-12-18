"""Personal information masking helpers for QuickBasket data."""

import re


def mask_pii(text: str) -> str:
    """Replace supported phone, CNIC, email, and card values with labels."""
    masked = re.sub(
        r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])",
        "[EMAIL]",
        text,
    )
    masked = re.sub(r"\b\d{5}-\d{7}-\d\b", "[CNIC]", masked)
    masked = re.sub(r"(?<!\d)(?:\d{4}(?:[ -]?\d{4}){3})(?!\d)", "[CARD]", masked)
    phone_pattern = (
        r"(?<!\d)(?:"
        r"\+92[\s-]?3\d{2}[\s-]?\d{7}|"
        r"03\d{2}[\s-]?\d{7}"
        r")(?!\d)"
    )
    return re.sub(phone_pattern, "[PHONE]", masked)
