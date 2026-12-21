"""Task outcomes: finish, interim append, cancel, and restart recovery.

Mixed into ``_RelationalTaskStore``; uses its ``_exec``, ``_transaction``,
``_ids``, ``_load``, ``_view``, ``_insert_artifact``, and ``_save_task``.
"""

from __future__ import annotations

from collections.abc import Callable

from app.a2a.constants import TaskState
from app.a2a.models import ChannelOutput, status_message, wire_dump
from app.a2a.store.protocol import SaveTurn, _Stored
from app.a2a.store.records import _CANCEL_TEXT, _cancel_message, _now, _reject_secrets
from app.a2a.task_types import MachineError, Step, TaskView
from app.a2a.transitions import apply_append, apply_cancel, apply_finish, fail_if_interrupted


class _TaskOutcomes:
    """Leave WORKING, record an interim artifact, or recover after a restart."""

    def finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        *,
        channel_output: ChannelOutput | None = None,
        expected_message_id: str | None = None,
        status_text: str | None = None,
        save_turn: SaveTurn | None = None,
    ) -> Step:
        _reject_secrets(artifact)

        def finish_round() -> tuple[Step, Callable[[], None] | None]:
            step = self._finish(task_id, outcome, artifact, channel_output, status_text, expected_message_id)
            update_cache = save_turn() if step.effect == "finished" and save_turn else None
            return step, update_cache

        with self._lock:
            step, update_cache = self._transaction(finish_round, write=True)
            if update_cache:
                update_cache()
            return step

    def append_working(
        self,
        task_id: str,
        artifact: dict | ChannelOutput,
        *,
        expected_message_id: str | None = None,
        status_text: str | None = None,
    ) -> Step:
        if isinstance(artifact, dict):
            _reject_secrets(artifact)
        with self._lock:
            return self._transaction(
                lambda: self._append_working(task_id, artifact, status_text, expected_message_id), write=True
            )

    def cancel(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._cancel(task_id), write=True)

    def recover_interrupted(self, *, channel_only: bool = False) -> tuple[TaskView, ...]:
        with self._lock:
            rows = self._exec(
                "SELECT id FROM {tasks} WHERE state IN (?, ?) ORDER BY created_at, id",
                (TaskState.SUBMITTED.value, TaskState.WORKING.value),
            ).fetchall()
            task_ids = [row["id"] for row in rows]
        changed: list[TaskView] = []
        for task_id in task_ids:
            view = self._recover_one(task_id, channel_only=channel_only)
            if view is not None:
                changed.append(view)
        return tuple(changed)

    def _recover_one(self, task_id: str, *, channel_only: bool) -> TaskView | None:
        with self._lock:
            return self._transaction(lambda: self._recover(task_id, channel_only), write=True)

    def _finish(
        self,
        task_id: str,
        outcome: TaskState,
        artifact: dict,
        channel_output: ChannelOutput | None,
        status_text: str | None,
        expected_message_id: str | None,
    ) -> Step:
        stored = self._required(task_id, lock=True)
        if expected_message_id is not None and stored.task.message_ids[-1] != expected_message_id:
            return Step("discarded", self._view(stored))
        before = len(stored.task.artifacts)
        effect = apply_finish(stored.task, outcome, artifact)
        if effect == "finished":
            answered_round = (
                outcome in {TaskState.COMPLETED, TaskState.INPUT_REQUIRED}
                and artifact.get("status") == "completed"
            )
            if stored.channel is not None and answered_round and channel_output is None:
                raise MachineError("invalid_state")
            if channel_output is not None:
                self._require_channel_output(stored, channel_output)
                if not answered_round:
                    raise MachineError("invalid_state")
                stored.task.artifacts.append(channel_output.wire())
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            if stored.channel is not None:
                stored.status_message = None
                if status_text is not None:
                    self._set_channel_status(stored, status_text)
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _append_working(
        self, task_id: str, artifact: dict | ChannelOutput, status_text: str | None,
        expected_message_id: str | None,
    ) -> Step:
        stored = self._required(task_id, lock=True)
        if expected_message_id is not None and stored.task.message_ids[-1] != expected_message_id:
            return Step("discarded", self._view(stored))
        is_output = isinstance(artifact, ChannelOutput)
        if is_output:
            self._require_channel_output(stored, artifact)
            artifact = artifact.wire()
        before = len(stored.task.artifacts)
        effect = apply_append(stored.task, artifact, channel_output=is_output)
        if effect == "appended":
            stored.task.artifacts[before:] = [
                self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
            ]
            if stored.channel is not None and status_text is not None:
                message_id = stored.task.artifacts[-1]["artifactId"]
                self._set_channel_status(stored, status_text, message_id=message_id)
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    @staticmethod
    def _require_channel_output(stored: _Stored, output: ChannelOutput) -> None:
        if stored.channel is None or stored.channel["task_id"] != output.task_id:
            raise MachineError("invalid_state")

    def _set_channel_status(
        self, stored: _Stored, text: str, *, message_id: str | None = None
    ) -> None:
        business_task_id = stored.channel["task_id"] if stored.channel is not None else None
        stored.status_message = wire_dump(status_message(
            message_id=message_id or self._ids(),
            task_id=stored.task.id,
            context_id=stored.task.context_id,
            state=stored.task.state,
            text=text,
            business_task_id=business_task_id,
        ))

    def _cancel(self, task_id: str) -> Step:
        stored = self._required(task_id, lock=True)
        effect = apply_cancel(stored.task)
        if effect == "canceled":
            stored.cancel_requested = True
            if stored.channel is not None:
                self._set_channel_status(stored, _CANCEL_TEXT)
            else:
                stored.status_message = _cancel_message(stored.task, self._ids())
            stored.updated_at = _now()
            self._save_task(stored)
        return Step(effect, self._view(stored))

    def _recover(self, task_id: str, channel_only: bool) -> TaskView | None:
        stored = self._load(task_id, lock=True)
        if stored is None or (channel_only and stored.channel is None):
            return None
        if not fail_if_interrupted(stored.task):
            return None
        before = len(stored.task.artifacts) - 1
        if stored.channel is not None:
            self._set_channel_status(stored, stored.task.artifacts[-1]["speech"])
        stored.task.artifacts[before:] = [
            self._insert_artifact(stored.task.id, item) for item in stored.task.artifacts[before:]
        ]
        stored.updated_at = _now()
        self._save_task(stored)
        return self._view(stored)
