"""Adapt the station channel to the knowledge-base worker.

The worker still receives its own data object and returns worker output plus
the task state. The A2A service owns the envelope and task identifiers.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.a2a.machine import TaskState
from app.a2a.models import CHANNEL_OUTPUT_SCHEMA, ChannelInput, ChannelOutput, TextBlock
from app.agent_invoke import StepInput


INPUT_SCHEMA = "lng.station.worker.input/v1"
OUTPUT_SCHEMA = "lng.station.worker.output/v1"
FAILED_SPEECH = "这一步没有完成。"
_EMPTY_PROGRESS = {"link": "", "milestone": "", "percent": 0}


class WorkerInputError(ValueError):
    """The worker payload cannot be executed."""


class ChannelFileNotSupported(WorkerInputError):
    """The knowledge-base endpoint has no attachment consumer."""


@dataclass(frozen=True)
class WorkerAdaptation:
    """One finished worker step and the A2A 1.0 task state it enters."""

    task_outcome: TaskState
    artifact_data: dict[str, Any]
    trace_id: str | None
    actor: dict[str, Any]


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


def validate_worker_input(data: Mapping[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """Validate the internal inputs before storing a task."""

    _step, trace_id, actor = _validated_input(data)
    return trace_id, actor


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
    if schema != "lng.local.task_progress/v0" and (
        schema != OUTPUT_SCHEMA or data.get("status") not in ("task_path", "progress")
    ):
        return None
    progress = data.get("progress")
    milestone = progress.get("milestone") if isinstance(progress, dict) else None
    return milestone if isinstance(milestone, str) and milestone.strip() else None


Publish = Callable[[dict[str, Any]], None]


def adapt_worker(data: Mapping[str, Any], *, answer: Any = None) -> WorkerAdaptation:
    """Validate ``data`` and answer its question.

    Invalid input raises ``WorkerInputError`` before the answer runs. A failed
    or unexpected answer becomes ``TASK_STATE_FAILED``. ``need_clarify`` becomes
    ``TASK_STATE_INPUT_REQUIRED`` with artifact status ``need_clarify``.
    """

    step, trace_id, actor = _validated_input(data)
    reporter = _l1_reporter_from_data(data)
    l2_settings = _l2_settings_from_data(data)
    try:
        result = _answer(step, answer, l1=reporter, l2_settings=l2_settings)
    except Exception:
        return WorkerAdaptation(
            task_outcome=TaskState.FAILED,
            artifact_data=_artifact("failed", {"error": "worker_failed"}, "", [], None),
            trace_id=trace_id,
            actor=actor,
        )
    outcome, artifact = _adapt_result(result)
    artifact = _stamp_terminal_progress(artifact, outcome, reporter)
    return WorkerAdaptation(outcome, artifact, trace_id, actor)


def _l1_reporter_from_data(data: Mapping[str, Any]) -> Any:
    publish = _l1_publish_from_data(data)
    if publish is None:
        return None
    from app.l1.reporter import PublishingL1Reporter

    reporter = PublishingL1Reporter(publish)
    abort = _configurable_value(data, "l2_abort")
    if callable(abort):
        reporter.l2_abort = abort
    return reporter


def _l1_publish_from_data(data: Mapping[str, Any]) -> Publish | None:
    publish = _configurable_value(data, "l1_publish")
    return publish if callable(publish) else None


def _configurable_value(data: Mapping[str, Any], key: str) -> Any:
    config = data.get("config")
    if not isinstance(config, dict):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        return None
    return configurable.get(key)


def _l2_settings_from_data(data: Mapping[str, Any]) -> Any:
    config = data.get("config")
    if not isinstance(config, dict):
        return None
    configurable = config.get("configurable")
    if not isinstance(configurable, dict):
        return None
    return configurable.get("l2_settings")


def _stamp_terminal_progress(artifact: dict[str, Any], outcome: TaskState, reporter: Any) -> dict[str, Any]:
    from app.l1.reporter import PublishingL1Reporter

    if reporter is None or not isinstance(reporter, PublishingL1Reporter):
        return artifact
    status = artifact.get("status")
    success = outcome in {TaskState.COMPLETED, TaskState.INPUT_REQUIRED} and status in {
        "completed",
        "need_clarify",
        "need_delegate",
    }
    stamped = dict(artifact)
    stamped["progress"] = reporter.terminal_progress(success=success)
    return stamped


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


def _answer(
    step: StepInput,
    answer: Any,
    *,
    l1: Any = None,
    l2_settings: Any = None,
) -> Any:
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
            l1=l1,
            l2_settings=l2_settings,
            prior_turn=step.prior_turn,
        )
    kwargs: dict[str, Any] = {
        "ontology_pack": pack,
        "object_ids": object_ids,
        "l1": l1,
    }
    if step.prior_turn and _accepts_keyword(answer, "prior_turn"):
        kwargs["prior_turn"] = step.prior_turn
    if l2_settings is not None and _accepts_keyword(answer, "l2_settings"):
        kwargs["l2_settings"] = l2_settings
    return answer(step.question, **kwargs)


def _accepts_keyword(answer: Any, name: str) -> bool:
    try:
        signature = inspect.signature(answer)
    except (TypeError, ValueError):
        return False
    return name in signature.parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in signature.parameters.values()
    )


def _accepts_l2_settings(answer: Any) -> bool:
    return _accepts_keyword(answer, "l2_settings")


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
