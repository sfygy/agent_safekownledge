"""HTTP client for the phase-one A2A acceptance.

The client speaks HTTP+JSON and SSE to one published interface URL. It does
not subscribe to a task and it does not call the knowledge base.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

import httpx


def worker_message(
    message_id: str,
    question: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    trace_id: str = "trace-001",
    question_type: str = "条款规定类",
) -> dict[str, Any]:
    """One user message carrying the station worker input."""

    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.worker.input/v1",
                    "trace_id": trace_id,
                    "actor": {"user_id": "user-001", "role": "main_operator"},
                    "contract": {"intent": "knowledge_qa"},
                    "step_input": {
                        "mode": "answer",
                        "question": question,
                        "question_type": question_type,
                    },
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
    """Call the five phase-one routes. Subscribe is not a method.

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

        return self.http.get("/.well-known/agent-card.json")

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
        *,
        return_immediately: bool | None = None,
    ) -> Iterator[httpx.Response]:
        headers = {**self.task_headers(), "Accept": "text/event-stream"}
        with self.http.stream(
            "POST",
            "/message:stream",
            json=_body(message, return_immediately),
            headers=headers,
        ) as response:
            yield response

    @staticmethod
    def iter_frames(response: httpx.Response) -> Iterator[dict[str, Any]]:
        for line in response.iter_lines():
            if line.startswith("data: "):
                yield json.loads(line.removeprefix("data: "))

    def get_task(self, task_id: str, *, history_length: int | None = None) -> httpx.Response:
        params = {} if history_length is None else {"historyLength": history_length}
        return self.http.get(f"/tasks/{task_id}", headers=self.task_headers(), params=params)

    def cancel(self, task_id: str) -> httpx.Response:
        return self.http.post(
            f"/tasks/{task_id}:cancel",
            json={},
            headers=self.task_headers(),
        )


def _body(message: Mapping[str, Any], return_immediately: bool | None) -> dict[str, Any]:
    body: dict[str, Any] = {"message": dict(message)}
    if return_immediately is not None:
        body["configuration"] = {"returnImmediately": return_immediately}
    return body
