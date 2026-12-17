"""Messages for tests of the station channel HTTP profile."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from typing import Any

from starlette.types import ASGIApp


def channel_message(
    message_id: str,
    question: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str = "test-session",
    user_id: str = "user-001",
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [{
            "mediaType": "application/json",
            "data": {
                "schema": "lng.station.channel.input/v1",
                "session_id": session_id,
                "task_id": business_task_id,
                "user_id": user_id,
                "text": question,
            },
        }],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return message


def text_output(content: str) -> dict[str, Any]:
    return {
        "schema": "lng.station.channel.output/v1",
        "task_id": None,
        "blocks": [{"type": "text", "style": "body", "content": content}],
    }


def disconnect_stream(
    app: ASGIApp,
    payload: dict,
    *,
    after: Callable[[dict], bool],
) -> list[dict]:
    """Observe a live ASGI response and disconnect once a frame matches."""

    async def exercise() -> list[dict]:
        disconnect = asyncio.Event()
        read_body = False
        frames = []

        async def receive() -> dict:
            nonlocal read_body
            if not read_body:
                read_body = True
                return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message: dict) -> None:
            if disconnect.is_set():
                return
            if message["type"] == "http.response.start":
                assert message["status"] == 200, message
            elif body := message.get("body"):
                frame = json.loads(body.decode().removeprefix("data: "))
                frames.append(frame)
                if after(frame):
                    disconnect.set()
                    await asyncio.sleep(0)

        path = "/message:stream"
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "root_path": "",
            "headers": [(b"content-type", b"application/json"), (b"a2a-version", b"1.0")],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
        }
        await asyncio.wait_for(app(scope, receive, send), timeout=5)
        assert disconnect.is_set(), frames
        return frames

    return asyncio.run(exercise())
