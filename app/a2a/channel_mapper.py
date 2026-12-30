"""Map the station channel profile to and from the knowledge-base worker."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from app.a2a.citation_display import InvalidCitation, citation_line
from app.a2a.constants import (
    CHANNEL_OUTPUT_SCHEMA,
    INTERIM_WORKER_STATUS,
    TASK_PROGRESS_SCHEMA,
    WORKER_INPUT_SCHEMA,
    WORKER_OUTPUT_SCHEMA,
)
from app.a2a.models import ChannelInput, ChannelOutput, QuoteBlock, TextBlock
from app.citations import answer_notices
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
    """Read the unresolved question and all subsequent clarification turns.

    Long-lived sessions keep every answered round in one task. Once a round
    has published a channel answer artifact, the next message is a fresh
    question and must not inherit stale context. Only a pending clarification
    or delegation carries the previous user question forward.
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

    # Only consecutive unresolved rounds belong to this clarification chain.
    followups: list[str] = []
    for payload in reversed(history.get("artifacts") or []):
        if not isinstance(payload, dict):
            continue
        status = payload.get("status")
        if payload.get("schema") == "lng.station.channel.output/v1" or status in {"completed", "failed"}:
            break
        if status == "need_delegate":
            followups.append(delegate_text)
        elif status == "need_clarify":
            speech = payload.get("speech")
            followups.append(speech.strip() if isinstance(speech, str) and speech.strip() else clarify_fallback)
    if not followups:
        return None
    followups.reverse()
    pending = users[-len(followups):]
    return {
        "question": pending[0],
        "user_texts": pending,
        "followup": followups[-1] if followups else "",
        "followups": followups,
    }


def _answer_blocks(worker: Mapping[str, Any]) -> list[TextBlock | QuoteBlock]:
    output = worker.get("output") or {}
    citations = output.get("citations") or []
    speech = worker["speech"]
    if not citations:
        return [TextBlock(type="text", style="body", content=speech)]

    conclusion = (output.get("conclusion") or "").strip()
    if not conclusion:
        logging.getLogger("app.a2a").warning(
            "missing_conclusion trace_id=%s citations=%d", worker.get("trace_id"), len(citations)
        )
    blocks: list[TextBlock | QuoteBlock] = []
    summary = "\n".join(dict.fromkeys(filter(None, [conclusion, *answer_notices(speech)])))
    if summary:
        blocks.append(TextBlock(type="text", style="body", content=summary))

    for index, item in enumerate(citations, start=1):
        if not isinstance(item, Mapping):
            raise InvalidCitation(f"第 {index} 条引用格式错误，应为对象。")
        for field in ("quote", "doc_name", "locator"):
            if field == "locator" and item.get("has_v4_map"):
                continue
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise InvalidCitation(f"第 {index} 条引用的 {field} 缺失或不是非空字符串。")
        blocks.append(QuoteBlock(
            type="quote",
            content=item["quote"],
            citation=citation_line(item),
        ))
    return blocks


def channel_answer(worker: Mapping[str, Any], *, business_task_id: str | None) -> ChannelOutput:
    """Keep the legacy speech field separate from structured display blocks."""

    speech = worker["speech"]
    return ChannelOutput(
        schema=CHANNEL_OUTPUT_SCHEMA,
        task_id=business_task_id,
        text=speech if business_task_id is not None else None,
        blocks=_answer_blocks(worker),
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
