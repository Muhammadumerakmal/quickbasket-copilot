"""Privacy-preserving JSON Lines event logging for the support copilot."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.safety import mask_pii


_API_KEY_PATTERN = re.compile(
    r"(?i)(?:"
    r"AIza[0-9A-Za-z_-]{20,}"
    r"|lsv2_[0-9A-Za-z_-]{10,}"
    r"|pcsk_[0-9A-Za-z_-]{10,}"
    r"|[A-Za-z0-9_]*API_KEY\s*=\s*[^\s,;]+"
    r")"
)
_BEARER_PATTERN = re.compile(r"(?i)Bearer\s+[A-Za-z0-9._~-]+")
_EVENT_LEVELS = {
    "message_in": "INFO",
    "message_out": "INFO",
    "tool_call": "INFO",
    "approval": "INFO",
    "guardrail_blocked": "WARNING",
    "prompt_leak_blocked": "WARNING",
    "chat_flagged": "WARNING",
    "error": "ERROR",
}


def _mask_value(value: Any) -> Any:
    """Mask personal data and credentials recursively without changing other types."""
    if isinstance(value, str):
        return _BEARER_PATTERN.sub("[REDACTED]", _API_KEY_PATTERN.sub("[REDACTED]", mask_pii(value)))
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for key, nested in value.items():
            if any(marker in str(key).casefold() for marker in ("api_key", "api-key", "authorization")):
                masked[str(key)] = "[REDACTED]"
            else:
                masked[str(key)] = _mask_value(nested)
        return masked
    if isinstance(value, list):
        return [_mask_value(item) for item in value]
    if isinstance(value, tuple):
        return [_mask_value(item) for item in value]
    return value


def mask_data(value: Any) -> Any:
    """Return a copy with personal data and credentials masked recursively."""
    return _mask_value(value)


def log_event(path: str | Path, event: str, level: str = "INFO", **fields: Any) -> dict[str, Any]:
    """Append one masked JSON event to `path` and return the logged record."""
    if event == "message_in" and "chars" not in fields and isinstance(fields.get("text"), str):
        fields["chars"] = len(fields["text"])
    record: dict[str, Any] = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "level": _EVENT_LEVELS.get(event, level),
        "event": event,
    }
    record.update(_mask_value(fields))
    if isinstance(record.get("text"), str):
        limit = 200 if event == "guardrail_blocked" else 500
        record["text"] = record["text"][:limit]

    log_path = Path(path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", newline="\n") as log_file:
        log_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _zero_summary() -> dict[str, int]:
    """Return the exact summary shape with every counter set to zero."""
    return {
        "messages_in": 0,
        "messages_out": 0,
        "tool_calls": 0,
        "tool_errors": 0,
        "blocked": 0,
        "refunds_approved": 0,
        "refunds_rejected": 0,
        "errors": 0,
    }


def summarize_logs(path: str | Path) -> dict[str, int]:
    """Count the required event categories in a JSON Lines log."""
    summary = _zero_summary()
    log_path = Path(path)
    if not log_path.exists():
        return summary

    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return summary

    for line in lines:
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(record, dict):
            continue
        event = record.get("event")
        if event == "message_in":
            summary["messages_in"] += 1
        elif event == "message_out":
            summary["messages_out"] += 1
        elif event == "tool_call":
            summary["tool_calls"] += 1
            if record.get("ok") is False:
                summary["tool_errors"] += 1
        elif event in {"guardrail_blocked", "prompt_leak_blocked"}:
            summary["blocked"] += 1
        elif event == "approval" and record.get("tool") == "issue_refund":
            if record.get("decision") in {"approve", "auto"}:
                summary["refunds_approved"] += 1
            elif record.get("decision") == "reject":
                summary["refunds_rejected"] += 1
        if record.get("level") == "ERROR":
            summary["errors"] += 1
    return summary
