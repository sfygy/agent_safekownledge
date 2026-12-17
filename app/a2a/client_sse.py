"""SSE frame decoding and the per-round stream result for the A2A client."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.a2a.models import StreamEvent, Task

ROUND_END_STATES = frozenset({
    "TASK_STATE_COMPLETED",
    "TASK_STATE_FAILED",
    "TASK_STATE_REJECTED",
    "TASK_STATE_CANCELED",
    "TASK_STATE_INPUT_REQUIRED",
    "TASK_STATE_AUTH_REQUIRED",
})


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
