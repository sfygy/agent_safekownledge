"""Persisted record helpers: secrets, message bodies, and history text.

The database does not keep ``Authorization`` or Bearer values.
"""

from __future__ import annotations

import copy
from datetime import datetime, timezone

from app.a2a.constants import CHANNEL_INPUT_SCHEMA
from app.a2a.task_types import MachineError, _Task

_SECRET_KEYS = {"authorization", "bearer"}
_CANCEL_TEXT = "任务已取消"
WORKING_TEXT = "正在检索安全经验知识。"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _reject_secrets(value: object) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in _SECRET_KEYS:
                raise ValueError("不能保存 Authorization 或 Bearer")
            _reject_secrets(item)
    elif isinstance(value, list):
        for item in value:
            _reject_secrets(item)


def _cancel_message(task: _Task, message_id: str) -> dict:
    return {
        "messageId": message_id,
        "role": "ROLE_AGENT",
        "taskId": task.id,
        "contextId": task.context_id,
        "parts": [{"text": _CANCEL_TEXT}],
    }


def _history_text(message: dict | None) -> str:
    channel = _channel_data(message)
    if channel is not None:
        text = channel.get("text")
        return text.strip() if isinstance(text, str) else ""
    if not isinstance(message, dict):
        return ""
    parts = message.get("parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    return text.strip()
    return ""


def _history_payload(artifact: dict) -> dict | None:
    if not isinstance(artifact, dict):
        return None
    parts = artifact.get("parts")
    if isinstance(parts, list):
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("data"), dict):
                return part["data"]
        return None
    if isinstance(artifact.get("schema"), str) or isinstance(artifact.get("status"), str):
        return artifact
    return None


def _channel_data(message: dict | None) -> dict | None:
    if message is None:
        return None
    parts = message.get("parts")
    if not isinstance(parts, list) or len(parts) != 1 or not isinstance(parts[0], dict):
        return None
    data = parts[0].get("data")
    if isinstance(data, dict) and data.get("schema") == CHANNEL_INPUT_SCHEMA:
        return data
    return None


def _message_body(task: _Task, message_id: str, message: dict | None) -> tuple[str, dict]:
    if message is None:
        body = {
            "messageId": message_id,
            "role": "ROLE_USER",
            "taskId": task.id,
            "contextId": task.context_id,
        }
    else:
        _reject_secrets(message)
        body = copy.deepcopy(message)
        if "messageId" in body and body["messageId"] != message_id:
            raise MachineError("invalid_state")
        body["messageId"] = message_id
        if _channel_data(body) is None:
            body.setdefault("taskId", task.id)
        body.setdefault("contextId", task.context_id)
    role = body.get("role")
    if not isinstance(role, str) or role == "":
        role = "ROLE_USER"
        body["role"] = role
    return role, body
