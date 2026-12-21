"""Task intake: create, replay, continue, and start.

Mixed into ``_RelationalTaskStore``; uses its ``_exec``, ``_transaction``,
``_ids``, ``_load``, ``_view``, ``_message_row``, ``_insert_task``,
``_insert_message``, and ``_save_task``.
"""

from __future__ import annotations

import json
from typing import Any

from app.a2a.constants import TaskState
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
        session_id: str | None = None,
        agent_id: str | None = None,
        trace_id: str | None = None,
        message: dict | None = None,
        session_memory: bool = False,
    ) -> Step:
        def accept() -> Step:
            return self._begin(
                message_id,
                task_id=task_id,
                context_id=context_id,
                session_id=session_id,
                agent_id=agent_id,
                trace_id=trace_id,
                message=message,
                session_memory=session_memory,
            )

        with self._lock:
            try:
                return self._transaction(accept, write=True)
            except self._integrity_errors():
                # A concurrent insert may have won either unique key. Retry
                # once after rollback, only if a winning record exists.
                incoming = _channel_session(_channel_data(message), session_id)

                def has_winner() -> bool:
                    if self._message_row(message_id) is not None:
                        return True
                    return bool(not task_id and incoming and self._task_id_by_session(incoming))

                if not self._transaction(has_winner, write=False):
                    raise
                return self._transaction(accept, write=True)

    def _task_id_by_session(self, session_id: str, *, release_completed: bool = False) -> str | None:
        if not release_completed:
            row = self._exec("SELECT id FROM {tasks} WHERE session_id = ?", (session_id,)).fetchone()
            return row["id"] if row is not None else None
        row = self._exec(
            "SELECT id, state FROM {tasks} WHERE session_id = ?" + self._row_lock_sql,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        if row["state"] != TaskState.COMPLETED.value:
            return row["id"]
        # Transfer the unique binding to the new task in the same transaction.
        self._exec("UPDATE {tasks} SET session_id = ? WHERE id = ?", ("", row["id"]))
        return None

    def start(self, task_id: str) -> Step:
        with self._lock:
            return self._transaction(lambda: self._start(task_id), write=True)

    def _begin(
        self,
        message_id: str,
        *,
        task_id: str | None,
        context_id: str | None,
        session_id: str | None,
        agent_id: str | None,
        trace_id: str | None,
        message: dict | None,
        session_memory: bool,
    ) -> Step:
        existing = self._message_row(message_id)
        if existing is not None:
            return self._replay(existing, task_id, context_id, message)
        channel = _channel_data(message)
        incoming_session = _channel_session(channel, session_id)
        implicit = not task_id
        if implicit and incoming_session:
            task_id = self._task_id_by_session(
                incoming_session, release_completed=session_memory and channel is not None
            )
        if not task_id:
            task = new_submitted_task(
                self._ids,
                message_id,
                context_id,
                session_id=incoming_session,
            )
            now = _now()
            self._insert_task(task, agent_id, trace_id, now)
            self._insert_message(task, message_id, message)
            stored = _Stored(
                task, None, agent_id, trace_id, False, None, now, now, channel,
                session_id=incoming_session,
            )
            return Step("created", self._view(stored))
        stored = self._load(task_id, lock=True)
        if stored is None:
            raise MachineError("not_found")
        # A retry can have committed while we waited for the task row lock.
        if message_id in stored.task.message_ids:
            return self._replay(self._message_row(message_id), task_id, context_id, message)
        if channel is not None:
            if stored.channel is None:
                raise MachineError("not_found")
            if incoming_session != stored.session_id:
                raise MachineError("session_mismatch")
            if (implicit or session_memory) and channel.get("user_id") != stored.channel.get("user_id"):
                raise MachineError("session_mismatch")
            if channel["task_id"] != stored.channel["task_id"]:
                raise MachineError("business_task_mismatch")
        elif session_id is not None and _clean_id(session_id) != stored.session_id:
            raise MachineError("session_mismatch")
        effect = bind_message(stored.task, message_id, context_id)
        if stored.channel is not None:
            self._set_channel_status(stored, WORKING_TEXT)
        stored.cancel_requested = False
        stored.error_code = None
        stored.updated_at = _now()
        self._save_task(stored)
        self._insert_message(stored.task, message_id, message)
        return Step(effect, self._view(stored))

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


def _clean_id(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _channel_session(channel: dict | None, session_id: str | None) -> str:
    incoming = _clean_id(session_id)
    if channel is None and session_id is None:
        return ""  # Internal, non-channel tasks have no session.
    if channel is not None:
        payload_session = _clean_id(channel.get("session_id"))
        if session_id is not None and incoming != payload_session:
            raise MachineError("session_mismatch")
        incoming = payload_session
    if not incoming:
        raise MachineError("invalid_argument")
    return incoming
