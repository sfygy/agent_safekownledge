"""Map a station worker payload onto one knowledge-base answer.

The A2A envelope and task identifiers stay outside this module. Callers pass
the worker ``data`` object and receive worker output plus the A2A 1.0 task
state that output enters.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.a2a.machine import TaskState
from app.agent_invoke import StepInput


INPUT_SCHEMA = "lng.station.worker.input/v1"
OUTPUT_SCHEMA = "lng.station.worker.output/v1"
FAILED_SPEECH = "这一步没有完成。"
_EMPTY_PROGRESS = {"link": "", "milestone": "", "percent": 0}


class WorkerInputError(ValueError):
    """The worker payload cannot be executed."""


@dataclass(frozen=True)
class WorkerAdaptation:
    """One finished worker step and the A2A 1.0 task state it enters."""

    task_outcome: TaskState
    artifact_data: dict[str, Any]
    trace_id: str | None
    actor: dict[str, Any]


def validate_worker_input(data: Mapping[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Raise ``WorkerInputError`` before a task is stored. This does not answer."""

    _step, trace_id, actor = _validated_input(data)
    return trace_id, actor


def adapt_worker(data: Mapping[str, Any], *, answer: Any = None) -> WorkerAdaptation:
    """Validate ``data`` and answer its question.

    Invalid input raises ``WorkerInputError`` before the answer runs. A failed
    or unexpected answer becomes ``TASK_STATE_FAILED``. ``need_clarify`` becomes
    ``TASK_STATE_INPUT_REQUIRED`` with artifact status ``need_clarify``.
    """

    step, trace_id, actor = _validated_input(data)
    try:
        result = _answer(step, answer)
    except Exception:
        return WorkerAdaptation(
            task_outcome=TaskState.FAILED,
            artifact_data=_artifact("failed", {"error": "worker_failed"}, "", [], None),
            trace_id=trace_id,
            actor=actor,
        )
    outcome, artifact = _adapt_result(result)
    return WorkerAdaptation(outcome, artifact, trace_id, actor)


def _validated_input(data: Any) -> tuple[StepInput, str | None, dict[str, Any]]:
    if not isinstance(data, Mapping):
        raise WorkerInputError("data 必须是对象")
    if "card_reply" in data:
        raise WorkerInputError("card_reply 不能发给本智能体")
    if data.get("schema") != INPUT_SCHEMA:
        raise WorkerInputError("schema 必须是 lng.station.worker.input/v1")
    trace_id = data.get("trace_id")
    if trace_id is not None and not isinstance(trace_id, str):
        raise WorkerInputError("trace_id 必须是字符串")
    if not isinstance(data.get("contract"), dict):
        raise WorkerInputError("contract 必须是对象")
    actor = _actor(data.get("actor"))
    raw_step = data.get("step_input")
    if not isinstance(raw_step, dict):
        raise WorkerInputError("step_input 必须是对象")
    if "card_reply" in raw_step:
        raise WorkerInputError("card_reply 不能发给本智能体")
    try:
        step = StepInput.model_validate(raw_step)
    except ValidationError as exc:
        raise WorkerInputError("step_input 不符合安全经验知识问答契约") from exc
    return step, trace_id, actor


def _actor(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise WorkerInputError("actor 必须是对象")
    user_id = value.get("user_id")
    if not isinstance(user_id, str) or user_id == "":
        raise WorkerInputError("actor.user_id 必须是非空字符串")
    actor = {"user_id": user_id}
    for key in ("role", "org"):
        if key in value:
            actor[key] = value[key]
    return actor


def _answer(step: StepInput, answer: Any) -> Any:
    pack = step.ontology_pack.model_dump()
    object_ids = list(step.entities.object_ids)
    if answer is None:
        from app.conclude import configured_conclude
        from app.query import answer_question

        return answer_question(
            step.question,
            ontology_pack=pack,
            object_ids=object_ids,
            conclude=configured_conclude(),
        )
    return answer(step.question, ontology_pack=pack, object_ids=object_ids)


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
            return TaskState.COMPLETED, _artifact("need_delegate", output, speech, options, delegate_to)
        return TaskState.COMPLETED, _artifact("completed", output, speech, options, None)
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
