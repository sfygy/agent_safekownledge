"""Task intake: create, replay, continue, and start.

Mixed into ``_RelationalTaskStore``; uses its ``_exec``, ``_transaction``,
``_ids``, ``_load``, ``_view``, ``_message_row``, ``_insert_task``,
``_insert_message``, and ``_save_task``.
"""

from __future__ import annotations

import json
from typing import Any

from app.a2a.store.protocol import _Stored
from app.a2a.store.records import WORKING_TEXT, _channel_data, _message_body, _now
from app.a2a.task_types import MachineError, Step
from app.a2a.transitions import bind_message, mark_started, new_submitted_task


class _TaskIntake:
    """Accept a message, replay a duplicate, and move a task to WORKING."""

    def begin(
        self,
        message_id: str,
        *,
        task_id: str | None = None,
        context_id: str | None = None,
        agent_id: str | None = None,
        trace_id: str | None = None,
        message: dict | None = None,
    ) -> Step:
        with self._lock:
            try:
                return self._transaction(
                    lambda: self._begin(
                        message_id,
                        task_id=task_id,
                        context_id=context_id,
                        agent_id=agent_id,
                        trace_id=trace_id,
                        message=message,
                    ),
                    write=True,
                )
            except self._integrity_errors():
                replayed = self._transaction(
                    lambda: self._replay_if_present(message_id, task_id, context_id, message),
                    write=False,
                )
                if replayed is None:
                    raise
                return replayed

    def start(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._start(task_id), write=True)

    def _begin(
        self,
        message_id: str,
        *,
        task_id: str | None,
        context_id: str | None,
        agent_id: str | None,
        trace_id: str | None,
        message: dict | None,
    ) -> Step:
        existing = self._message_row(message_id)
        if existing is not None:
            return self._replay(existing, task_id, context_id, message)
        channel = _channel_data(message)
        if not task_id:
            task = new_submitted_task(self._ids, message_id, context_id)
            now = _now()
            self._insert_task(task, agent_id, trace_id, now)
            self._insert_message(task, message_id, message)
            stored = _Stored(task, None, agent_id, trace_id, False, None, now, now, channel)
            return Step("created", self._view(stored))
        stored = self._load(task_id, lock=True)
        if stored is None:
            raise MachineError("not_found")
        if channel is not None:
            if stored.channel is None:
                raise MachineError("not_found")
            if channel["task_id"] != stored.channel["task_id"]:
                raise MachineError("business_task_mismatch")
        effect = bind_message(stored.task, message_id, context_id)
        if stored.channel is not None:
            self._set_channel_status(stored, WORKING_TEXT)
        stored.updated_at = _now()
        self._save_task(stored)
        self._insert_message(stored.task, message_id, message)
        return Step(effect, self._view(stored))

    def _replay_if_present(
        self,
        message_id: str,
        task_id: str | None,
        context_id: str | None,
        message: dict | None,
    ) -> Step | None:
        winner = self._message_row(message_id)
        if winner is None:
            return None
        return self._replay(winner, task_id, context_id, message)

    def _replay(
        self,
        existing: Any,
        task_id: str | None,
        context_id: str | None,
        message: dict | None,
    ) -> Step:
        stored = self._required(existing["task_id"], lock=True)
        if _channel_data(message) is not None:
            _, body = _message_body(stored.task, existing["message_id"], message)
            if (
                (task_id is not None and task_id != stored.task.id)
                or (context_id is not None and context_id != stored.task.context_id)
                or body != json.loads(existing["message_json"])
            ):
                raise MachineError("message_conflict")
        return Step("replayed", self._view(stored))

    def _start(self, task_id: str) -> Step:
        stored = self._required(task_id, lock=True)
        mark_started(stored.task)
        if stored.channel is not None:
            self._set_channel_status(stored, WORKING_TEXT)
        stored.updated_at = _now()
        self._save_task(stored)
        return Step("started", self._view(stored))
