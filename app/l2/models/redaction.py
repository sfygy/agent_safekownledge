"""Credential redaction shared by the plan, fact, and payload models."""

from __future__ import annotations

import re
from typing import Any, Mapping

_SENSITIVE_KEY = re.compile(
    r"(?:authorization|bearer|password|passwd|secret|api[_-]?key|access[_-]?token|credential|connection[_-]?string|dsn)",
    re.IGNORECASE,
)
_SENSITIVE_TEXT = re.compile(
    r"(?i)\b(?:bearer|authorization|password|passwd|api[_-]?key|access[_-]?token)\s*[:=]\s*[^\s,;]+"
)


def _redact_text(value: str) -> str:
    return _SENSITIVE_TEXT.sub("[REDACTED]", value)


def redact_sensitive(value: Any) -> Any:
    """Remove secret-bearing mapping keys and redact inline credential text."""

    if isinstance(value, Mapping):
        return {
            str(key): redact_sensitive(item)
            for key, item in value.items()
            if not _SENSITIVE_KEY.search(str(key))
        }
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, tuple):
        return [redact_sensitive(item) for item in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value
