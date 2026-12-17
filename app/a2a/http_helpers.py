"""Request checks, error conversion, and the blocking send path.

Used by ``router.py`` so the route definitions stay readable.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping

import anyio
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from app.a2a.auth import check_bearer_auth
from app.a2a.constants import TaskState
from app.a2a.errors import (
    auth_not_configured,
    content_type_not_supported,
    deadline_exceeded,
    internal_error,
    invalid_argument,
    session_task_mismatch,
    task_not_cancelable,
    task_not_found,
    unauthenticated,
    unsupported_operation,
    version_not_supported,
)
from app.a2a.models import SendMessageRequest, SendMessageResponse
from app.a2a.service import ServiceError, TaskService
from app.config import Settings

logger = logging.getLogger("app.a2a")

_SETTLED = {
    TaskState.COMPLETED,
    TaskState.FAILED,
    TaskState.CANCELED,
    TaskState.REJECTED,
    TaskState.INPUT_REQUIRED,
}


def _complete_send(service: TaskService, parsed: SendMessageRequest) -> Response:
    """Wait outside the event loop. The knowledge step keeps running after a timeout."""

    submission, failure = _submit(service, parsed)
    if submission is None:
        return failure or _json(internal_error())
    immediate = (
        parsed.configuration is not None and parsed.configuration.returnImmediately is True
    )
    try:
        if submission.execute:
            service.spawn(submission.view.id, submission.data)
            view = submission.view if immediate else service.wait_for(submission.view.id)
        elif immediate or submission.view.state in _SETTLED:
            view = submission.view
        else:
            view = service.wait_for(submission.view.id)
        body = SendMessageResponse(task=service.as_task(view)).wire()
    except ServiceError as exc:
        return _failure(exc)
    except Exception:
        logger.exception("a2a internal")
        return _json(internal_error())
    return JSONResponse(content=body)


def _submit(service: TaskService, parsed: SendMessageRequest):
    try:
        return service.submit(parsed), None
    except ServiceError as exc:
        return None, _failure(exc)
    except Exception:
        logger.exception("a2a internal")
        return None, _json(internal_error())


async def _read_send(
    request: Request,
    settings: Settings,
) -> tuple[SendMessageRequest | None, JSONResponse | None]:
    error = _gate(request, settings, require_json=True)
    if error is not None:
        return None, error
    try:
        payload = await request.json()
    except Exception:
        return None, _json(invalid_argument())
    try:
        return SendMessageRequest.model_validate(payload), None
    except Exception:
        return None, _json(invalid_argument())


def _gate(request: Request, settings: Settings, *, require_json: bool) -> JSONResponse | None:
    if request.headers.get("a2a-version") != "1.0":
        return _json(version_not_supported())
    if require_json and not _is_json(request.headers.get("content-type")):
        return _json(content_type_not_supported())
    auth_state = check_bearer_auth(
        request.headers.get("authorization"),
        settings.a2a_bearer_token,
        app_env=settings.app_env,
    )
    if auth_state == "misconfigured":
        return _json(auth_not_configured())
    if auth_state == "unauthenticated":
        return _json(unauthenticated())
    return None


def _history_length(request: Request) -> tuple[int | None, JSONResponse | None]:
    raw = request.query_params.get("historyLength")
    if raw is None or raw == "":
        return None, None
    if not (raw.isascii() and raw.isdigit()):
        return None, _json(invalid_argument())
    return int(raw), None


def _is_json(value: str | None) -> bool:
    if not value:
        return False
    return value.split(";", 1)[0].strip().lower() == "application/json"


def _failure(exc: ServiceError) -> JSONResponse:
    if exc.code == "not_found":
        return _json(task_not_found(exc.task_id or ""))
    if exc.code == "not_cancelable":
        return _json(task_not_cancelable(exc.task_id or ""))
    if exc.code in {"busy", "closed"}:
        return _json(unsupported_operation())
    if exc.code == "business_template_required":
        return _json(unsupported_operation("This business task requires a registered task-view template"))
    if exc.code == "content_type_not_supported":
        return _json(content_type_not_supported())
    if exc.code == "deadline":
        return _json(deadline_exceeded())
    if exc.code == "session_mismatch":
        return _json(session_task_mismatch())
    if exc.code in {"context_mismatch", "message_conflict", "business_task_mismatch", "invalid_argument"}:
        return _json(invalid_argument())
    return _json(internal_error())


def _json(body: Mapping[str, object]) -> JSONResponse:
    code = int(body["error"]["code"])  # type: ignore[index]
    return JSONResponse(status_code=code, content=dict(body))
