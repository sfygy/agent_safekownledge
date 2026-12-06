"""Publish L1 path and progress artifacts."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from app.l1.path import TaskPath, build_task_path, task_path_payload
from app.l1.progress import (
    ParallelProgress,
    apply_step_state,
    percent_for_path,
    progress_payload,
    retrieve_branch_done,
    retrieve_step_state,
)
from app.question_pipeline import QuestionPlan
from app.l2.models import TaskPlan, task_plan_artifact_payload

Publish = Callable[[dict[str, Any]], None]


class L1Reporter(Protocol):
    def bind_plan(self, plan: QuestionPlan) -> None: ...

    def bind_l2_plan(self, plan: TaskPlan) -> None: ...

    def publish_l2_replan(self, plan: TaskPlan) -> None: ...

    def on_step_start(self, step_id: str, milestone: str) -> None: ...

    def on_step_end(self, step_id: str, milestone: str) -> None: ...

    def on_parallel(self, branch: str, state: str) -> None: ...


class NullL1Reporter:
    def bind_plan(self, plan: QuestionPlan) -> None:
        return

    def bind_l2_plan(self, plan: TaskPlan) -> None:
        return

    def publish_l2_replan(self, plan: TaskPlan) -> None:
        return

    def on_step_start(self, step_id: str, milestone: str) -> None:
        return

    def on_step_end(self, step_id: str, milestone: str) -> None:
        return

    def on_parallel(self, branch: str, state: str) -> None:
        return


class PublishingL1Reporter:
    """Write real events through ``append_working``."""

    def __init__(self, publish: Publish) -> None:
        self._publish = publish
        self._path: TaskPath | None = None
        self._live: TaskPath | None = None
        self._parallel = ParallelProgress("retrieve", {})
        self._last_link = ""
        self._last_milestone = ""
        self._last_percent = 0

    def bind_plan(self, plan: QuestionPlan) -> None:
        path = build_task_path(plan)
        self._path = path
        self._live = path
        self._publish(task_path_payload(path))

    def bind_l2_plan(self, plan: TaskPlan) -> None:
        """Publish the L2 plan before the first L1 retrieval progress event."""

        self._publish(task_plan_artifact_payload(plan))

    def publish_l2_replan(self, plan: TaskPlan) -> None:
        """Publish one supplemental plan without moving progress backward."""

        self._publish(
            task_plan_artifact_payload(
                plan,
                milestone="证据不足，已生成补充计划",
                percent=self._last_percent,
            )
        )

    def on_step_start(self, step_id: str, milestone: str) -> None:
        if not self._has_step(step_id):
            return
        self._live = self._apply(step_id, "running")
        self._emit(step_id, milestone, "running")

    def on_step_end(self, step_id: str, milestone: str) -> None:
        if not self._has_step(step_id):
            return
        self._live = self._apply(step_id, "done")
        self._emit(step_id, milestone, "done")

    def on_parallel(self, branch: str, state: str) -> None:
        if not self._has_step("retrieve"):
            return
        prev = retrieve_step_state(self._parallel)
        self._parallel = retrieve_branch_done(self._parallel, branch, state)
        retrieve_state = retrieve_step_state(self._parallel)
        if self._live is not None:
            self._live = apply_step_state(self._live, "retrieve", retrieve_state)
        milestone = "关键词与向量检索"
        if branch == "keyword":
            if state == "done":
                milestone = "关键词检索已完成"
            elif state == "failed":
                milestone = "关键词检索失败"
            else:
                milestone = "关键词检索进行中"
        elif branch == "vector":
            if state == "done":
                milestone = "向量检索已完成"
            elif state == "failed":
                milestone = "向量检索失败"
            else:
                milestone = "向量检索进行中"
        if self._parallel.branches.get("keyword") == "failed":
            milestone = "关键词检索失败"
        elif retrieve_state == "done" and prev != "done":
            milestone = "关键词与向量检索已完成"
        self._emit("retrieve", milestone, retrieve_state, parallel=self._parallel)

    def _has_step(self, step_id: str) -> bool:
        path = self._live or self._path
        if path is None:
            return False
        return any(step.id == step_id for step in path.steps)

    def _apply(self, step_id: str, state: str) -> TaskPath | None:
        if self._live is None:
            return None
        return apply_step_state(self._live, step_id, state)

    def _emit(
        self,
        step_id: str,
        milestone: str,
        state: str,
        *,
        parallel: ParallelProgress | None = None,
    ) -> None:
        path = self._live or self._path
        percent = percent_for_path(path) if path is not None else 0
        link = step_id if step_id != "retrieve" or parallel is None else "retrieve"
        body = progress_payload(
            link=link,
            milestone=milestone,
            percent=percent,
            step_id=step_id,
            state=state,
            parallel=parallel,
        )
        clipped = min(percent, 99)
        clipped = max(clipped, self._last_percent)
        body["progress"]["percent"] = clipped
        self._publish(body)
        self._last_link = link
        self._last_milestone = milestone
        self._last_percent = clipped

    def terminal_progress(self, *, success: bool) -> dict[str, Any]:
        """Final worker artifact progress. Failures keep the last real percent."""

        if success:
            link = self._last_link or "answer"
            milestone = self._last_milestone or "答案生成"
            return {"link": link, "milestone": milestone, "percent": 100}
        return {
            "link": self._last_link,
            "milestone": self._last_milestone,
            "percent": self._last_percent,
        }


def reporter_or_null(value: L1Reporter | None) -> L1Reporter:
    return value if value is not None else NullL1Reporter()
