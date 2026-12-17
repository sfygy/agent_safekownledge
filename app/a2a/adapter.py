"""Adapt the station channel to the knowledge-base worker.

The worker still receives its own data object and returns worker output plus
the task state. The A2A service owns the envelope and task identifiers.
Input checks, channel mapping, and result mapping live in ``worker_input``,
``channel_mapper``, and ``worker_result``; this module runs the answer.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from app.a2a.channel_mapper import (
    FAILED_SPEECH,
    INPUT_SCHEMA,
    OUTPUT_SCHEMA,
    channel_answer,
    channel_to_worker,
    prior_turn_from_history,
    worker_progress_text,
)
from app.a2a.constants import TaskState
from app.a2a.worker_input import (
    ChannelFileNotSupported,
    WorkerInputError,
    validate_worker_input,
    _validated_input,
)
from app.a2a.worker_result import _adapt_result, _artifact
from app.agent_invoke import StepInput

# Re-exported so ``from app.a2a.adapter import ...`` keeps working.
__all__ = [
    "FAILED_SPEECH",
    "INPUT_SCHEMA",
    "OUTPUT_SCHEMA",
    "ChannelFileNotSupported",
    "Publish",
    "WorkerAdaptation",
    "WorkerInputError",
    "adapt_worker",
    "channel_answer",
    "channel_to_worker",
    "prior_turn_from_history",
    "validate_worker_input",
    "worker_progress_text",
]

Publish = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class WorkerAdaptation:
    """One finished worker step and the A2A 1.0 task state it enters."""

    task_outcome: TaskState
    artifact_data: dict[str, Any]
    trace_id: str | None
    actor: dict[str, Any]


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
    return _configurable_value(data, "l2_settings")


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
