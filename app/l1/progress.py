"""Real percent from completed business steps."""

from __future__ import annotations

from dataclasses import dataclass, replace

from app.l1.path import TaskPath, TaskPathStep

_RETRIEVE_BRANCHES = frozenset({"keyword", "vector"})
_REQUIRED_RETRIEVE_BRANCHES = ("keyword", "vector")


@dataclass(frozen=True)
class ParallelProgress:
    """In-step parallel branches (keyword and vector share one business step)."""

    group: str
    branches: dict[str, str]


def step_weight(step: TaskPathStep) -> float:
    if step.state in {"done", "skipped"}:
        return 1.0
    if step.state == "running":
        return 0.5
    return 0.0


def percent_for_path(path: TaskPath) -> int:
    if not path.steps:
        return 0
    weights = [step_weight(step) for step in path.steps]
    total = len(weights)
    if total == 0:
        return 0
    value = sum(weights) / total * 100.0
    if value >= 100:
        return 100
    return int(value)


def apply_step_state(path: TaskPath, step_id: str, state: str) -> TaskPath:
    updated: list[TaskPathStep] = []
    for step in path.steps:
        if step.id == step_id:
            updated.append(replace(step, state=state))  # type: ignore[arg-type]
        else:
            updated.append(step)
    return TaskPath(path.route, path.compound, tuple(updated))


def retrieve_branch_done(parallel: ParallelProgress, branch: str, state: str) -> ParallelProgress:
    branches = dict(parallel.branches)
    if branch in _RETRIEVE_BRANCHES:
        branches[branch] = state
    return ParallelProgress(parallel.group, branches)


def retrieve_step_state(parallel: ParallelProgress) -> str:
    """Map keyword/vector branch states onto the single ``retrieve`` step."""

    branches = parallel.branches
    if not branches:
        return "pending"
    if branches.get("keyword") == "failed":
        return "running"
    if any(state == "running" for state in branches.values()):
        return "running"
    for branch in _REQUIRED_RETRIEVE_BRANCHES:
        state = branches.get(branch)
        if branch == "keyword":
            if state != "done":
                return "running"
        elif state not in ("done", "failed"):
            return "running"
    return "done"


def progress_payload(
    *,
    link: str,
    milestone: str,
    percent: int,
    step_id: str,
    state: str,
    parallel: ParallelProgress | None = None,
) -> dict:
    body: dict = {
        "schema": "lng.local.task_progress/v0",
        "kind": "task_progress",
        "step_id": step_id,
        "state": state,
        "progress": {"link": link, "milestone": milestone, "percent": min(percent, 99)},
    }
    if parallel is not None and parallel.branches:
        body["parallel"] = {
            "group": parallel.group,
            "branches": dict(parallel.branches),
        }
    return body