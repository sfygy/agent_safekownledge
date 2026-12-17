"""Turn a knowledge-base answer into an A2A task outcome and artifact."""

from __future__ import annotations

from typing import Any

from app.a2a.channel_mapper import FAILED_SPEECH, OUTPUT_SCHEMA
from app.a2a.constants import TaskState

_EMPTY_PROGRESS = {"link": "", "milestone": "", "percent": 0}


def _adapt_result(result: Any) -> tuple[TaskState, dict[str, Any]]:
    if not isinstance(result, dict):
        return _worker_failed()
    output = result.get("output")
    speech = result.get("speech") if isinstance(result.get("speech"), str) else ""
    options = _options(result.get("cards"))
    status = result.get("status")
    if status == "completed":
        if not isinstance(output, dict):
            return _worker_failed()
        if output.get("answer_status") == "out_of_scope":
            delegate = output.get("suggest_intent")
            delegate_to = delegate if isinstance(delegate, str) and delegate else None
            return TaskState.INPUT_REQUIRED, _artifact("need_delegate", output, speech, options, delegate_to)
        # Every knowledge answer keeps the A2A task open in INPUT_REQUIRED;
        # the completed answer artifact (and its text) still get published.
        return TaskState.INPUT_REQUIRED, _artifact("completed", output, speech, options, None)
    if status == "need_clarify":
        clarify_output = output if isinstance(output, dict) else {}
        return TaskState.INPUT_REQUIRED, _artifact("need_clarify", clarify_output, speech, options, None)
    if status == "failed" and isinstance(output, dict) and output.get("error") == "kingbase_unavailable":
        return TaskState.FAILED, _artifact("failed", output, speech, options, None)
    return _worker_failed()


def _worker_failed() -> tuple[TaskState, dict[str, Any]]:
    return TaskState.FAILED, _artifact("failed", {"error": "worker_failed"}, FAILED_SPEECH, [], None)


def _options(cards: Any) -> list[dict[str, str]]:
    if not isinstance(cards, list):
        return []
    options: list[dict[str, str]] = []
    for card in cards:
        if not isinstance(card, dict):
            continue
        option_id = card.get("id")
        label = card.get("label")
        if isinstance(option_id, str) and option_id and isinstance(label, str) and label:
            options.append({"id": option_id, "label": label})
    return options


def _artifact(
    status: str,
    output: dict[str, Any],
    speech: str,
    options: list[dict[str, str]],
    delegate_to: str | None,
) -> dict[str, Any]:
    return {
        "schema": OUTPUT_SCHEMA,
        "status": status,
        "output": output,
        "progress": dict(_EMPTY_PROGRESS),
        "speech": speech,
        "options": options,
        "delegate_to": delegate_to,
    }
