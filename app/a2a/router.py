"""Five A2A HTTP routes. Execution is supplied by ``TaskService``."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from urllib.parse import urlparse

import anyio
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from app.a2a.auth import check_bearer_auth
from app.a2a.card import CARD_CACHE_CONTROL, build_agent_card
from app.a2a.errors import (
    auth_not_configured,
    content_type_not_supported,
    deadline_exceeded,
    internal_error,
    invalid_argument,
    task_not_cancelable,
    task_not_found,
    unauthenticated,
    unsupported_operation,
    version_not_supported,
)
from app.a2a.events import encode_sse
from app.a2a.machine import TaskState
from app.a2a.models import SendMessageRequest, SendMessageResponse
from app.a2a.service import (
    ServiceError,
    TaskService,
    knowledge_executor,
)
from app.a2a.store import PostgresTaskStore, SqliteTaskStore, TaskStore
from app.config import Settings, resolve_a2a_store_backend

logger = logging.getLogger("app.a2a")

_SETTLED = {
    TaskState.COMPLETED,
    TaskState.FAILED,
    TaskState.CANCELED,
    TaskState.REJECTED,
    TaskState.INPUT_REQUIRED,
}


def mount_prefix(public_url: str) -> str:
    path = urlparse(public_url.strip()).path
    if path in {"", "/"}:
        return ""
    return path.rstrip("/")


def build_store(settings: Settings) -> TaskStore:
    """Open SQLite, or PostgreSQL when the backend switch and DSN say so."""

    if resolve_a2a_store_backend(settings) == "postgres":
        return PostgresTaskStore(settings.a2a_postgres_dsn)
    return SqliteTaskStore(settings.a2a_sqlite_path)


def _close_store_when_app_stops(app: FastAPI, store: TaskStore) -> None:
    """Close a store this process opened. An injected store is left to its caller."""

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with previous(app):
            try:
                yield
            finally:
                store.close()

    app.router.lifespan_context = lifespan


def mount_a2a(
    app: FastAPI,
    settings: Settings,
    *,
    store: TaskStore | None = None,
    executor: Callable | None = None,
) -> TaskService:
    """Open the task store, recover interrupted tasks, and mount the five routes."""

    owns_store = store is None
    opened = store if store is not None else build_store(settings)
    if owns_store:
        app.state.a2a_owned_store = opened
        _close_store_when_app_stops(app, opened)
    opened.recover_interrupted(channel_only=True)
    service = TaskService(
        opened,
        executor=executor or knowledge_executor,
        wait_seconds=settings.a2a_send_wait_seconds,
        sse_timeout_seconds=settings.a2a_sse_timeout_seconds,
        settings=settings,
    )
    app.include_router(build_router(service, settings))
    return service


def build_router(service: TaskService, settings: Settings) -> APIRouter:
    prefix = mount_prefix(settings.a2a_public_url)
    router = APIRouter(prefix=prefix)

    if prefix:
        @router.get("/health", include_in_schema=False)
        def prefixed_health() -> dict[str, str]:
            """Mirror the site health check under the deployment prefix.

            The workbench is served at ``/a2a`` and builds its status request
            from the same prefix as the five A2A routes.
            """

            return {"status": "ok", "service": settings.app_name}

    @router.get("/.well-known/agent-card.json")
    def agent_card() -> JSONResponse:
        return JSONResponse(
            content=build_agent_card(settings).wire(),
            headers={"Cache-Control": CARD_CACHE_CONTROL},
        )

    @router.post("/message:stream")
    async def message_stream(request: Request) -> Response:
        parsed, error = await _read_send(request, settings)
        if parsed is None:
            return error or _json(internal_error())
        submission, failure = await anyio.to_thread.run_sync(_submit, service, parsed)
        if submission is None:
            return failure or _json(internal_error())
        if submission.execute:
            service.spawn(submission.view.id, submission.data)

        async def generate():
            try:
                async for event in service.watch(submission):
                    yield encode_sse(event)
            except Exception:
                logger.exception("a2a internal")

        return StreamingResponse(generate(), media_type="text/event-stream")

    @router.post("/message:send")
    async def message_send(request: Request) -> Response:
        parsed, error = await _read_send(request, settings)
        if parsed is None:
            return error or _json(internal_error())
        return await anyio.to_thread.run_sync(_complete_send, service, parsed)

    @router.get("/tasks/{task_id}")
    def get_task(task_id: str, request: Request) -> Response:
        error = _gate(request, settings, require_json=False)
        if error is not None:
            return error
        length, error = _history_length(request)
        if error is not None:
            return error
        try:
            view = service.get(task_id)
            payload = service.as_task(view).wire(history_length=length)
        except ServiceError as exc:
            return _failure(exc)
        except ValueError:
            return _json(invalid_argument())
        except Exception:
            logger.exception("a2a internal")
            return _json(internal_error())
        return JSONResponse(content=payload)

    @router.post("/tasks/{task_id}:cancel")
    async def cancel_task(task_id: str, request: Request) -> Response:
        error = _gate(request, settings, require_json=False)
        if error is not None:
            return error
        raw = await request.body()
        if raw.strip():
            if not _is_json(request.headers.get("content-type")):
                return _json(content_type_not_supported())
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return _json(invalid_argument())
            if not isinstance(parsed, dict):
                return _json(invalid_argument())
        try:
            view = await anyio.to_thread.run_sync(service.cancel, task_id)
            payload = service.as_task(view).wire()
        except ServiceError as exc:
            return _failure(exc)
        except Exception:
            logger.exception("a2a internal")
            return _json(internal_error())
        return JSONResponse(content=payload)

    return router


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
    if exc.code in {"context_mismatch", "message_conflict", "business_task_mismatch", "invalid_argument"}:
        return _json(invalid_argument())
    return _json(internal_error())


def _json(body: Mapping[str, object]) -> JSONResponse:
    code = int(body["error"]["code"])  # type: ignore[index]
    return JSONResponse(status_code=code, content=dict(body))
