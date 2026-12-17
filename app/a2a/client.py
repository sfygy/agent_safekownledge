"""HTTP+JSON and SSE client for the station channel profile.

SSE frame decoding and the per-round result live in ``client_sse``.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any
from urllib.parse import quote

import httpx

from app.a2a.client_sse import (
    ROUND_END_STATES,
    StreamResult,
    _stream_unavailable,
    iter_sse_frames,
)
from app.a2a.constants import CHANNEL_INPUT_SCHEMA, JSON_MEDIA_TYPE

# Re-exported so ``from app.a2a.client import ...`` keeps working.
__all__ = [
    "ROUND_END_STATES",
    "A2AClient",
    "StreamResult",
    "channel_message",
    "iter_sse_frames",
]


def channel_message(
    message_id: str,
    question: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str | None = None,
    user_id: str = "user-001",
) -> dict[str, Any]:
    """Build a text request. ``task_id`` is the A2A handle used for continuation."""

    if task_id is not None and not (session_id or "").strip():
        raise ValueError("Continuation requires the original session_id")
    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": JSON_MEDIA_TYPE,
                "data": {
                    "schema": CHANNEL_INPUT_SCHEMA,
                    "session_id": session_id if session_id is not None else message_id,
                    "task_id": business_task_id,
                    "user_id": user_id,
                    "text": question,
                    "file": [],
                },
            }
        ],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return message


class A2AClient:
    """Call the five station A2A routes.

    Pass ``base_url`` for a live server. Pass an existing ``httpx.Client`` when
    the caller already owns the connection, including an in-process test client.
    """

    def __init__(
        self,
        base_url: str = "",
        *,
        token: str = "",
        http: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.token = token
        self._owns_http = http is None
        self.http = http or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)
        self.base_url = str(self.http.base_url).rstrip("/")

    def close(self) -> None:
        if self._owns_http:
            self.http.close()

    def __enter__(self) -> A2AClient:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def task_headers(self) -> dict[str, str]:
        headers = {"A2A-Version": "1.0"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def agent_card(self) -> httpx.Response:
        """Fetch the card without a version header or a bearer token."""

        return self.http.get("/.well-known/agent-card.json", headers={"Cache-Control": "no-store"})

    def send(
        self,
        message: Mapping[str, Any],
        *,
        return_immediately: bool | None = None,
    ) -> httpx.Response:
        return self.http.post(
            "/message:send",
            json=_body(message, return_immediately),
            headers=self.task_headers(),
        )

    @contextmanager
    def open_stream(
        self,
        message: Mapping[str, Any],
    ) -> Iterator[httpx.Response]:
        headers = {**self.task_headers(), "Accept": "text/event-stream"}
        with self.http.stream(
            "POST",
            "/message:stream",
            json={"message": dict(message)},
            headers=headers,
        ) as response:
            yield response

    @staticmethod
    def iter_frames(response: httpx.Response) -> Iterator[dict[str, Any]]:
        return iter_sse_frames(response.iter_text())

    def stream_task(self, message: Mapping[str, Any]) -> StreamResult:
        """Read one round and recover a known Task with Get if the stream ends early.

        A failed Get returns the last observed snapshot and its error. The
        caller can schedule another Get while the Task is still open.
        """
        result = StreamResult(message.get("taskId"), message.get("contextId"))
        try:
            with self.open_stream(message) as response:
                if not response.is_success:
                    response.read()
                fallback = _stream_unavailable(response, message)
                if not fallback:
                    response.raise_for_status()
                    media_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                    if media_type != "text/event-stream":
                        raise ValueError("The stream response must be text/event-stream")
                    for frame in self.iter_frames(response):
                        result.apply_frame(frame)
                        if result.round_ended:
                            return result
            if fallback:
                accepted = self.send(message, return_immediately=True).raise_for_status().json()
                task = accepted.get("task") if isinstance(accepted, dict) else None
                if not isinstance(task, dict):
                    raise ValueError("The Send response must contain a Task")
                result._snapshot(task)
        except (httpx.TransportError, ValueError):
            if not result.task_id:
                raise

        if not result.task_id:
            raise ValueError("The stream ended before a Task handle was received")
        try:
            snapshot = self.get_task(result.task_id, history_length=0).raise_for_status().json()
            result._snapshot(snapshot)
            result.recovered = True
        except (httpx.HTTPError, ValueError) as exc:
            result.recovery_error = exc
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 404:
                result.task_id = result.context_id = None
        return result

    def get_task(self, task_id: str, *, history_length: int | None = None) -> httpx.Response:
        params = {} if history_length is None else {"historyLength": history_length}
        return self.http.get(f"/tasks/{quote(task_id, safe='')}", headers=self.task_headers(), params=params)

    def cancel(self, task_id: str) -> httpx.Response:
        return self.http.post(
            f"/tasks/{quote(task_id, safe='')}:cancel",
            json={},
            headers=self.task_headers(),
        )


def _body(message: Mapping[str, Any], return_immediately: bool | None) -> dict[str, Any]:
    body: dict[str, Any] = {"message": dict(message)}
    if return_immediately is not None:
        body["configuration"] = {"returnImmediately": return_immediately}
    return body
