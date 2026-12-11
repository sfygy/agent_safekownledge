"""HTTP+JSON and SSE client for the station channel profile."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from app.a2a.models import CHANNEL_INPUT_SCHEMA, JSON_MEDIA_TYPE, StreamEvent, Task

ROUND_END_STATES = frozenset({
    "TASK_STATE_COMPLETED",
    "TASK_STATE_FAILED",
    "TASK_STATE_REJECTED",
    "TASK_STATE_CANCELED",
    "TASK_STATE_INPUT_REQUIRED",
    "TASK_STATE_AUTH_REQUIRED",
})


def channel_message(
    message_id: str,
    question: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str = "",
    user_id: str = "user-001",
) -> dict[str, Any]:
    """Build a text request. ``task_id`` is the A2A handle used for continuation."""

    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": JSON_MEDIA_TYPE,
                "data": {
                    "schema": CHANNEL_INPUT_SCHEMA,
                    "session_id": session_id,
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


def _sse_lines(chunks: Iterable[str]) -> Iterator[str]:
    tail = ""
    for chunk in chunks:
        buffered = tail + chunk
        # Defer a trailing CR until the next chunk distinguishes CR from CRLF.
        trailing_cr = buffered.endswith("\r")
        if trailing_cr:
            buffered = buffered[:-1]
        lines = re.split(r"\r\n|[\r\n]", buffered)
        tail = lines.pop() + ("\r" if trailing_cr else "")
        yield from lines
    if tail.endswith("\r"):
        yield tail[:-1]


def iter_sse_frames(chunks: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Decode complete SSE events, joining multiline data before reading JSON."""
    data: list[str] = []
    for index, line in enumerate(_sse_lines(chunks)):
        if index == 0:
            line = line.removeprefix("\ufeff")
        if not line:
            if data:
                frame = json.loads("\n".join(data))
                if not isinstance(frame, dict):
                    raise ValueError("SSE data must be a JSON object")
                yield frame
                data.clear()
            continue
        name, _, value = line.partition(":")
        if name == "data":
            data.append(value.removeprefix(" "))


@dataclass
class StreamResult:
    """The Task snapshot and the actual frames received in this round."""

    task_id: str | None
    context_id: str | None
    task: dict[str, Any] | None = None
    frames: list[dict[str, Any]] = field(default_factory=list)
    recovered: bool = False
    recovery_error: httpx.HTTPError | ValueError | None = None

    @property
    def round_ended(self) -> bool:
        return self.task is not None and self.task["status"]["state"] in ROUND_END_STATES

    def _check_identity(self, task_id: str, context_id: str) -> None:
        if (self.task_id not in (None, task_id)) or (self.context_id not in (None, context_id)):
            raise ValueError("A2A response refers to a different Task or Context")

    def _snapshot(self, task: dict[str, Any]) -> None:
        Task.model_validate(task)
        self._check_identity(task["id"], task["contextId"])
        self.task_id = task["id"]
        self.context_id = task["contextId"]
        artifacts = self._merge_artifacts(task.get("artifacts", []))
        self.task = {**task, "artifacts": artifacts}

    def _merge_artifacts(self, incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
        previous = self.task["artifacts"] if self.task is not None else []
        by_id = {artifact["artifactId"]: artifact for artifact in previous}
        for artifact in incoming:
            by_id[artifact["artifactId"]] = artifact
        return list(by_id.values())

    def apply_frame(self, frame: dict[str, Any]) -> None:
        event = StreamEvent.model_validate(frame)
        if event.task is not None:
            self._snapshot(frame["task"])
        elif self.task is None:
            raise ValueError("The first SSE frame must contain a Task")
        elif event.statusUpdate is not None:
            update = frame["statusUpdate"]
            self._check_identity(update["taskId"], update["contextId"])
            self.task["status"] = update["status"]
        else:
            update = frame["artifactUpdate"]
            self._check_identity(update["taskId"], update["contextId"])
            if "append" in update or "lastChunk" in update:
                raise ValueError("The channel profile requires full Artifact updates")
            self.task["artifacts"] = self._merge_artifacts([update["artifact"]])
        self.frames.append(frame)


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


def _stream_unavailable(response: httpx.Response, message: Mapping[str, Any]) -> bool:
    if response.status_code not in (400, 405):
        return False
    # A non-null business ID can receive UNSUPPORTED_OPERATION for its missing template.
    parts = message.get("parts")
    if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict):
        return False
    data = parts[0].get("data")
    if not isinstance(data, dict) or "task_id" not in data or data["task_id"] is not None:
        return False
    if response.status_code == 405:
        return True
    try:
        details = response.json()["error"]["details"]
        return any(
            isinstance(detail, dict) and detail.get("reason") == "UNSUPPORTED_OPERATION"
            for detail in details
        )
    except (KeyError, TypeError, ValueError):
        return False
