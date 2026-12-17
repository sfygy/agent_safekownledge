"""A2A protocol vocabulary: wire names, schema ids, and task states.

These stay in Python on purpose. They are the wire contract and the values
stored in the task tables, so they are not editable configuration.
``machine.py`` and ``models.py`` re-export them for existing imports.
"""

from __future__ import annotations

from enum import StrEnum

JSON_MEDIA_TYPE = "application/json"
CHANNEL_INPUT_SCHEMA = "lng.station.channel.input/v1"
CHANNEL_OUTPUT_SCHEMA = "lng.station.channel.output/v1"
WORKER_INPUT_SCHEMA = "lng.station.worker.input/v1"
WORKER_OUTPUT_SCHEMA = "lng.station.worker.output/v1"
TASK_PATH_SCHEMA = "lng.local.task_path/v0"
TASK_PROGRESS_SCHEMA = "lng.local.task_progress/v0"

# Artifact schemas and worker statuses accepted while a task stays WORKING.
INTERIM_SCHEMAS = frozenset({TASK_PATH_SCHEMA, TASK_PROGRESS_SCHEMA})
INTERIM_WORKER_STATUS = frozenset({"task_path", "progress"})


class TaskState(StrEnum):
    """A2A 1.0 task states. ``AUTH_REQUIRED`` is recognized and not entered."""

    SUBMITTED = "TASK_STATE_SUBMITTED"
    WORKING = "TASK_STATE_WORKING"
    INPUT_REQUIRED = "TASK_STATE_INPUT_REQUIRED"
    COMPLETED = "TASK_STATE_COMPLETED"
    FAILED = "TASK_STATE_FAILED"
    CANCELED = "TASK_STATE_CANCELED"
    REJECTED = "TASK_STATE_REJECTED"
    AUTH_REQUIRED = "TASK_STATE_AUTH_REQUIRED"


TERMINAL_STATES = frozenset(
    {TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELED, TaskState.REJECTED}
)
CANCELABLE_STATES = frozenset(
    {TaskState.SUBMITTED, TaskState.WORKING, TaskState.INPUT_REQUIRED}
)
# Artifact status values allowed for each state a task can finish in.
OUTCOME_STATUS = {
    TaskState.COMPLETED: {"completed", "need_clarify"},
    TaskState.FAILED: {"failed"},
    # A completed answer round stays open for the next question in the same
    # session, so TASK_STATE_INPUT_REQUIRED accepts the completed artifact too.
    TaskState.INPUT_REQUIRED: {"completed", "need_clarify", "need_delegate"},
}

# Appended when a task is still submitted or working after a restart.
RESTART_ARTIFACT = {
    "schema": WORKER_OUTPUT_SCHEMA,
    "status": "failed",
    "output": {"error": "interrupted_by_restart"},
    "progress": {"link": "", "milestone": "", "percent": 0},
    "speech": "任务因服务重启中断",
    "options": [],
    "delegate_to": None,
}
