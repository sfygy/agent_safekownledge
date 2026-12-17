"""Business-level task paths derived from ``QuestionPlan``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from app.question_pipeline import QuestionPlan

StepState = Literal["pending", "running", "done", "skipped"]


@dataclass(frozen=True)
class TaskPathStep:
    id: str
    name: str
    order: int
    parallel_group: str | None = None
    state: StepState = "pending"


@dataclass(frozen=True)
class TaskPath:
    route: str
    compound: bool
    steps: tuple[TaskPathStep, ...]


def _step(
    step_id: str,
    name: str,
    order: int,
    *,
    parallel_group: str | None = None,
    state: StepState = "pending",
) -> TaskPathStep:
    return TaskPathStep(step_id, name, order, parallel_group, state)


def build_task_path(plan: QuestionPlan) -> TaskPath:
    """Turn a reading plan into outward business steps."""

    if plan.route == "clarify":
        return TaskPath(
            "clarify",
            False,
            (
                _step("understand", "任务理解", 1, state="done"),
                _step("clarify", "识别缺失信息", 2),
            ),
        )
    if plan.route == "emergency":
        return TaskPath(
            "emergency",
            False,
            (
                _step("understand", "任务理解", 1, state="done"),
                _step("scope", "范围判断", 2),
            ),
        )
    if plan.route == "realtime_query":
        return TaskPath(
            "realtime_query",
            False,
            (
                _step("understand", "任务理解", 1, state="done"),
                _step("scope", "范围判断", 2),
            ),
        )
    if plan.route != "knowledge":
        return TaskPath(plan.route, False, (_step("understand", "任务理解", 1, state="done"),))

    demands = plan.demands
    if len(demands) > 1:
        steps: list[TaskPathStep] = [
            _step("understand", "任务理解", 1, state="done"),
            _step("split", "子问拆分", 2, state="done"),
        ]
        order = 3
        for index, demand in enumerate(demands):
            label = demand.text.strip()
            if len(label) > 24:
                label = label[:24] + "…"
            steps.append(
                _step(
                    f"sub_retrieve:{index}",
                    f"子问检索 · {label}",
                    order,
                )
            )
            order += 1
        steps.append(_step("merge", "合并证据与答案", order))
        steps.append(_step("answer", "答案生成", order + 1))
        return TaskPath("knowledge", True, tuple(steps))

    return TaskPath(
        "knowledge",
        False,
        (
            _step("understand", "任务理解", 1, state="done"),
            _step("retrieve", "关键词与向量检索", 2, parallel_group="retrieve"),
            _step("evidence", "证据汇总", 3),
            _step("answer", "答案生成", 4),
        ),
    )


def task_path_payload(path: TaskPath) -> dict[str, Any]:
    """Serialize for ``lng.local.task_path/v0`` artifacts."""

    return {
        "schema": "lng.local.task_path/v0",
        "kind": "task_path",
        "route": path.route,
        "compound": path.compound,
        "steps": [
            {
                "id": item.id,
                "name": item.name,
                "order": item.order,
                "state": item.state,
                "parallel_group": item.parallel_group,
            }
            for item in path.steps
        ],
    }