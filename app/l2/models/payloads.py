"""Plan serialization into local intermediate Artifact payloads."""

from __future__ import annotations

from typing import Any

from app.l2.models.plan import TaskPlan
from app.l2.models.redaction import redact_sensitive


def task_plan_payload(plan: TaskPlan) -> dict[str, Any]:
    """Serialize a validated plan as a local intermediate Artifact payload."""

    raw = plan.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["kind"] = "task_plan"
    return redact_sensitive(raw)


def task_plan_artifact_payload(
    plan: TaskPlan,
    *,
    milestone: str = "自主规划已生成",
    percent: int = 0,
) -> dict[str, Any]:
    """Wrap a plan in the existing Worker output envelope.

    ``task_path`` is already an accepted intermediate Worker status in the
    A2A state machine. This helper therefore adds observability without
    introducing a new TaskState or a second event store.
    """

    bounded = max(0, min(int(percent), 99))
    return {
        "schema": "lng.station.worker.output/v1",
        "status": "task_path",
        "output": task_plan_payload(plan),
        "progress": {
            "link": "plan",
            "milestone": milestone,
            "percent": bounded,
        },
        "speech": "",
        "options": [],
        "delegate_to": None,
    }


# Short aliases keep the contract helper discoverable for artifact publishers.
plan_artifact_payload = task_plan_artifact_payload
