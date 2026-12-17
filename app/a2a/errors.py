"""google.rpc.Status bodies for the A2A HTTP binding.

``reason`` has no ``Error`` suffix. Messages and metadata do not carry tokens.
"""

from __future__ import annotations

from typing import Any

ERROR_DOMAIN = "a2a-protocol.org"
ERROR_INFO_TYPE = "type.googleapis.com/google.rpc.ErrorInfo"


def task_not_found(task_id: str) -> dict[str, Any]:
    return _status(
        404,
        "NOT_FOUND",
        "TASK_NOT_FOUND",
        "The specified task ID does not exist or is not accessible",
        {"taskId": task_id},
    )


def task_not_cancelable(task_id: str) -> dict[str, Any]:
    return _status(
        400,
        "FAILED_PRECONDITION",
        "TASK_NOT_CANCELABLE",
        "The task cannot be canceled",
        {"taskId": task_id},
    )


def version_not_supported() -> dict[str, Any]:
    return _status(
        400,
        "FAILED_PRECONDITION",
        "VERSION_NOT_SUPPORTED",
        "A2A-Version must be 1.0",
    )


def content_type_not_supported() -> dict[str, Any]:
    return _status(
        400,
        "INVALID_ARGUMENT",
        "CONTENT_TYPE_NOT_SUPPORTED",
        "Content-Type is not supported",
    )


def invalid_argument() -> dict[str, Any]:
    return _status(400, "INVALID_ARGUMENT", "INVALID_ARGUMENT", "The request is invalid")


def session_task_mismatch() -> dict[str, Any]:
    return _status(
        400,
        "INVALID_ARGUMENT",
        "SESSION_TASK_MISMATCH",
        "session_id, task_id and taskId do not match",
    )


def unsupported_operation(message: str = "The task cannot accept this message") -> dict[str, Any]:
    return _status(
        400,
        "FAILED_PRECONDITION",
        "UNSUPPORTED_OPERATION",
        message,
    )


def unauthenticated() -> dict[str, Any]:
    return _status(401, "UNAUTHENTICATED", "UNAUTHENTICATED", "Authentication failed")


def auth_not_configured() -> dict[str, Any]:
    return _status(
        503,
        "UNAVAILABLE",
        "AUTH_NOT_CONFIGURED",
        "Authentication is not configured for non-local environment",
    )


def deadline_exceeded() -> dict[str, Any]:
    return _status(504, "DEADLINE_EXCEEDED", "DEADLINE_EXCEEDED", "The wait timed out")


def internal_error() -> dict[str, Any]:
    return _status(500, "INTERNAL", "INTERNAL", "Internal error")


def _status(
    code: int,
    status: str,
    reason: str,
    message: str,
    metadata: dict[str, str] | None = None,
) -> dict[str, Any]:
    detail: dict[str, Any] = {
        "@type": ERROR_INFO_TYPE,
        "reason": reason,
        "domain": ERROR_DOMAIN,
    }
    if metadata:
        detail["metadata"] = metadata
    return {
        "error": {
            "code": code,
            "status": status,
            "message": message,
            "details": [detail],
        }
    }
