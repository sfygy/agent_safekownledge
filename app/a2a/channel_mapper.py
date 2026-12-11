"""Map the station channel profile to and from the knowledge-base worker."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.a2a.constants import (
    CHANNEL_OUTPUT_SCHEMA,
    INTERIM_WORKER_STATUS,
    TASK_PROGRESS_SCHEMA,
    WORKER_INPUT_SCHEMA,
    WORKER_OUTPUT_SCHEMA,
)
from app.a2a.models import ChannelInput, ChannelOutput, TextBlock
from app.a2a.worker_input import ChannelFileNotSupported, WorkerInputError

# Kept under their old names for existing imports.
INPUT_SCHEMA = WORKER_INPUT_SCHEMA
OUTPUT_SCHEMA = WORKER_OUTPUT_SCHEMA
FAILED_SPEECH = "这一步没有完成。"


def channel_to_worker(channel: ChannelInput, *, trace_id: str) -> dict[str, Any]:
    """Translate only the current user's supported input to the worker."""

    if channel.file:
        raise ChannelFileNotSupported("安全经验知识问答不支持附件")
    if channel.text is None or not channel.text.strip():
        raise WorkerInputError("text 必须包含问句")
    if not channel.user_id.strip() or (channel.task_id is not None and not channel.task_id.strip()):
        raise WorkerInputError("user_id 和非空 task_id 必须包含有效字符")
    return {
        "schema": INPUT_SCHEMA,
        "trace_id": trace_id,
        "actor": {"user_id": channel.user_id},
        "contract": {},
        "step_input": {"mode": "answer", "question": channel.text},
    }


def prior_turn_from_history(
    history: Mapping[str, Any],
    *,
    current_message_id: str,
    delegate_text: str,
    clarify_fallback: str = "请补充问题信息。",
) -> dict[str, Any] | None:
    """Read earlier user questions and the prompts that asked for them.

    The message now being answered is omitted. A task with no earlier user
    text returns None, so a newly created task does not gain a prior turn.
    """

    users: list[str] = []
    for item in history.get("messages") or []:
        if not isinstance(item, dict) or item.get("message_id") == current_message_id:
            continue
        role = str(item.get("role") or "ROLE_USER").upper()
        if "USER" not in role:
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            users.append(text.strip())
    if not users:
        return None
    followups: list[str] = []
    for payload in history.get("artifacts") or []:
        if not isinstance(payload, dict):
            continue
        status = payload.get("status")
        speech = payload.get("speech")
        spoken = speech.strip() if isinstance(speech, str) else ""
        if status == "need_delegate":
            followups.append(delegate_text)
        elif status == "need_clarify":
            followups.append(spoken or clarify_fallback)
    return {
        "question": users[0],
        "user_texts": users,
        "followup": followups[-1] if followups else "",
        "followups": followups,
    }


def channel_answer(worker: Mapping[str, Any], *, business_task_id: str | None) -> ChannelOutput:
    """Use the worker's rendered answer, including its verified source lines."""

    speech = worker["speech"]
    return ChannelOutput(
        schema=CHANNEL_OUTPUT_SCHEMA,
        task_id=business_task_id,
        text=speech if business_task_id is not None else None,
        blocks=[TextBlock(type="text", style="body", content=speech)],
    )


def worker_progress_text(data: Mapping[str, Any]) -> str | None:
    """Use existing progress milestones for process messages."""

    schema = data.get("schema")
    if schema != TASK_PROGRESS_SCHEMA and (
        schema != OUTPUT_SCHEMA or data.get("status") not in INTERIM_WORKER_STATUS
    ):
        return None
    progress = data.get("progress")
    milestone = progress.get("milestone") if isinstance(progress, dict) else None
    return milestone if isinstance(milestone, str) and milestone.strip() else None
