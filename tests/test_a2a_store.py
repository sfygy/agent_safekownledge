"""SQLite task rows survive a new connection."""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from app.a2a.machine import MachineError, TaskState
from app.a2a.store import SqliteTaskStore, TaskStore


def _ids(*values: str):
    pool = iter(values)

    def next_id() -> str:
        return next(pool)

    return next_id


def _worker(status: str, speech: str = "按原文回答。") -> dict:
    return {
        "schema": "lng.station.worker.output/v1",
        "status": status,
        "output": {"answer_status": "answered"} if status == "completed" else {},
        "progress": {"link": "", "milestone": "", "percent": 0},
        "speech": speech,
        "options": [],
        "delegate_to": None,
    }


def _task_path() -> dict:
    return {
        "schema": "lng.local.task_path/v0",
        "kind": "task_path",
        "route": "knowledge",
        "steps": [{"id": "understand", "name": "任务理解", "state": "completed"}],
    }


def _task_progress(percent: int) -> dict:
    return {
        "schema": "lng.local.task_progress/v0",
        "kind": "task_progress",
        "progress": {"link": "retrieve", "milestone": "检索", "percent": percent},
    }


class SqliteTaskStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "a2a_tasks.sqlite"
        self.addCleanup(self._tmp.cleanup)

    def test_begin_is_visible_before_any_later_frame(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            created = store.begin(
                "msg-1",
                agent_id="safety-experience",
                trace_id="trace-1",
            )
        self.assertEqual(created.effect, "created")
        self.assertEqual(created.task.state, TaskState.SUBMITTED)

        with SqliteTaskStore(self.path) as again:
            found = again.get_by_message("msg-1")
        self.assertEqual(found.id, "task-1")
        self.assertEqual(found.context_id, "ctx-1")
        self.assertEqual(found.state, TaskState.SUBMITTED)
        self.assertEqual(found.agent_id, "safety-experience")
        self.assertEqual(found.trace_id, "trace-1")
        self.assertEqual(found.message_ids, ("msg-1",))
        connection = sqlite3.connect(self.path)
        try:
            mode = connection.execute("PRAGMA journal_mode").fetchone()
        finally:
            connection.close()
        self.assertEqual(mode[0].lower(), "wal")

    def test_read_history_is_on_the_store_contract(self) -> None:
        self.assertTrue(callable(getattr(TaskStore, "read_history", None)))
        message = {
            "messageId": "msg-1",
            "role": "ROLE_USER",
            "parts": [{
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.channel.input/v1",
                    "session_id": "read-history",
                    "task_id": None,
                    "user_id": "brain-sim",
                    "text": "那台储罐的安全阀校验周期是多久？",
                    "file": [],
                },
            }],
        }
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            store.begin("msg-1", message=message)
            history = store.read_history("task-1")
        self.assertEqual(
            history["messages"],
            [{
                "message_id": "msg-1",
                "role": "ROLE_USER",
                "text": "那台储罐的安全阀校验周期是多久？",
            }],
        )
        self.assertEqual(history["artifacts"], [])

    def test_same_message_does_not_open_a_second_task(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            replayed = store.begin("msg-1", task_id="task-2", context_id="ctx-2")
        self.assertEqual(replayed.effect, "replayed")
        self.assertEqual(replayed.task.id, "task-1")
        self.assertEqual(replayed.task.state, TaskState.WORKING)
        self.assertEqual(_task_count(self.path), 1)

    def test_two_connections_share_one_message(self) -> None:
        SqliteTaskStore(self.path).close()
        barrier = threading.Barrier(2)
        results: list = []
        errors: list[BaseException] = []

        def run() -> None:
            store = SqliteTaskStore(self.path)
            try:
                barrier.wait(timeout=5)
                results.append(store.begin("msg-1"))
            except BaseException as exc:
                errors.append(exc)
            finally:
                store.close()

        threads = [threading.Thread(target=run), threading.Thread(target=run)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].task.id, results[1].task.id)
        self.assertEqual({item.effect for item in results}, {"created", "replayed"})
        self.assertEqual(_task_count(self.path), 1)

    def test_append_working_persists_in_order_and_stays_working(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "art-1", "art-2", "art-3")) as store:
            store.begin("msg-1")
            store.start("task-1")
            path = store.append_working("task-1", _task_path())
            progress = store.append_working("task-1", _task_progress(40))
            self.assertEqual(path.effect, "appended")
            self.assertEqual(progress.effect, "appended")
            self.assertEqual(progress.task.state, TaskState.WORKING)
            self.assertEqual(len(progress.task.artifacts), 2)
            self.assertEqual(progress.task.artifacts[0]["artifactId"], "art-1")
            self.assertEqual(progress.task.artifacts[1]["artifactId"], "art-2")
            finished = store.finish("task-1", TaskState.COMPLETED, _worker("completed"))
            self.assertEqual(finished.task.state, TaskState.COMPLETED)
            self.assertEqual(len(finished.task.artifacts), 3)

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.COMPLETED)
        self.assertEqual(len(found.artifacts), 3)
        self.assertEqual(
            found.artifacts[0]["parts"][0]["data"]["schema"],
            "lng.local.task_path/v0",
        )
        self.assertEqual(found.artifacts[1]["parts"][0]["data"]["progress"]["percent"], 40)
        self.assertEqual(found.artifacts[2]["parts"][0]["data"]["status"], "completed")

        connection = sqlite3.connect(self.path)
        try:
            rows = connection.execute(
                "SELECT seq FROM artifacts WHERE task_id = ? ORDER BY seq",
                ("task-1",),
            ).fetchall()
        finally:
            connection.close()
        self.assertEqual([row[0] for row in rows], [1, 2, 3])

    def test_append_after_cancel_does_not_insert(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "art-1", "status-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            store.append_working("task-1", _task_progress(15))
            store.cancel("task-1")
            ignored = store.append_working("task-1", _task_progress(80))
        self.assertEqual(ignored.effect, "ignored")
        self.assertEqual(len(ignored.task.artifacts), 1)

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.CANCELED)
        self.assertEqual(len(found.artifacts), 1)

    def test_rejected_append_does_not_leave_an_artifact(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            with self.assertRaises(MachineError) as caught:
                store.append_working("task-1", _worker("completed"))
            self.assertEqual(caught.exception.code, "invalid_state")
        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.WORKING)
        self.assertEqual(found.artifacts, ())

    def test_committed_artifact_survives_reopen(self) -> None:
        artifact = _worker("completed")
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "artifact-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            finished = store.finish("task-1", TaskState.COMPLETED, artifact)
        artifact["speech"] = "调用方事后修改"
        saved = finished.task.artifacts[0]
        self.assertEqual(saved["artifactId"], "artifact-1")
        self.assertEqual(saved["parts"][0]["data"]["speech"], "按原文回答。")
        self.assertEqual(saved["parts"][0]["mediaType"], "application/json")

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.COMPLETED)
        self.assertEqual(found.artifacts[0]["parts"][0]["data"]["speech"], "按原文回答。")
        self.assertEqual(found.artifacts[0]["artifactId"], "artifact-1")

    def test_cancel_keeps_the_committed_artifact_and_drops_a_later_finish(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "artifact-1", "status-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            store.finish("task-1", TaskState.INPUT_REQUIRED, _worker("need_clarify", "请补充设备。"))
            canceled = store.cancel("task-1")
            ignored = store.finish("task-1", TaskState.COMPLETED, _worker("completed"))
            repeated = store.cancel("task-1")
        self.assertEqual(canceled.effect, "canceled")
        self.assertEqual(canceled.task.state, TaskState.CANCELED)
        self.assertTrue(canceled.task.cancel_requested)
        self.assertEqual(canceled.task.status_message["messageId"], "status-1")
        self.assertEqual(canceled.task.status_message["role"], "ROLE_AGENT")
        self.assertEqual(canceled.task.status_message["parts"], [{"text": "任务已取消"}])
        self.assertEqual(ignored.effect, "ignored")
        self.assertEqual(len(ignored.task.artifacts), 1)
        self.assertEqual(ignored.task.artifacts[0]["parts"][0]["data"]["status"], "need_clarify")
        self.assertEqual(repeated.effect, "repeated")
        self.assertEqual(repeated.task.status_message["messageId"], "status-1")

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.CANCELED)
        self.assertEqual(len(found.artifacts), 1)
        self.assertEqual(found.status_message["messageId"], "status-1")

    def test_restart_failure_artifact_can_be_read(self) -> None:
        with SqliteTaskStore(
            self.path,
            ids=_ids(
                "task-a",
                "ctx-a",
                "task-b",
                "ctx-b",
                "task-c",
                "ctx-c",
                "art-c",
                "task-d",
                "ctx-d",
                "art-d",
                "art-a",
                "art-b",
            ),
        ) as store:
            store.begin("msg-a")
            store.begin("msg-b")
            store.start("task-b")
            store.begin("msg-c")
            store.start("task-c")
            store.finish("task-c", TaskState.COMPLETED, _worker("completed"))
            store.begin("msg-d")
            store.start("task-d")
            store.finish("task-d", TaskState.INPUT_REQUIRED, _worker("need_clarify"))
            changed = {task.id: task for task in store.recover_interrupted()}
        self.assertEqual(set(changed), {"task-a", "task-b"})
        self.assertEqual(changed["task-a"].state, TaskState.FAILED)
        self.assertEqual(
            changed["task-a"].artifacts[-1]["parts"][0]["data"]["output"]["error"],
            "interrupted_by_restart",
        )
        self.assertEqual(changed["task-b"].artifacts[-1]["parts"][0]["data"]["speech"], "任务因服务重启中断")

        with SqliteTaskStore(self.path) as again:
            self.assertEqual(again.get("task-a").state, TaskState.FAILED)
            self.assertEqual(
                again.get("task-a").artifacts[-1]["parts"][0]["data"]["output"]["error"],
                "interrupted_by_restart",
            )
            self.assertEqual(again.get("task-c").state, TaskState.COMPLETED)
            self.assertEqual(again.get("task-c").artifacts[0]["parts"][0]["data"]["status"], "completed")
            self.assertEqual(again.get("task-d").state, TaskState.INPUT_REQUIRED)
            self.assertEqual(again.get("task-d").artifacts[0]["parts"][0]["data"]["status"], "need_clarify")

    def test_context_mismatch_and_busy_leave_the_task_unchanged(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            store.begin("msg-1", context_id="ctx-kept")
            with self.assertRaises(MachineError) as busy:
                store.begin("msg-busy", task_id="task-1")
            self.assertEqual(busy.exception.code, "busy")
            store.start("task-1")
            store.finish("task-1", TaskState.INPUT_REQUIRED, _worker("need_clarify"))
            with self.assertRaises(MachineError) as mismatch:
                store.begin("msg-2", task_id="task-1", context_id="other-ctx")
            self.assertEqual(mismatch.exception.code, "context_mismatch")
            task = store.get("task-1")
        self.assertEqual(task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(task.context_id, "ctx-kept")
        self.assertEqual(task.message_ids, ("msg-1",))

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(found.message_ids, ("msg-1",))

    def test_clarify_can_continue_after_reopen(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "artifact-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            waiting = store.finish("task-1", TaskState.INPUT_REQUIRED, _worker("need_clarify", "请补充设备。"))
            self.assertEqual(waiting.task.state, TaskState.INPUT_REQUIRED)
            continued = store.begin("msg-2", task_id="task-1")
        self.assertEqual(continued.effect, "continued")
        self.assertEqual(continued.task.state, TaskState.WORKING)
        self.assertEqual(continued.task.message_ids, ("msg-1", "msg-2"))
        self.assertEqual(continued.task.artifacts[0]["parts"][0]["data"]["status"], "need_clarify")

        with SqliteTaskStore(self.path) as again:
            found = again.get_by_message("msg-2")
        self.assertEqual(found.id, "task-1")
        self.assertEqual(found.state, TaskState.WORKING)

    def test_rejected_finish_does_not_leave_an_artifact(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1")) as store:
            store.begin("msg-1")
            store.start("task-1")
            for outcome, status in (
                (TaskState.COMPLETED, "failed"),
                (TaskState.FAILED, "completed"),
            ):
                with self.assertRaises(MachineError) as caught:
                    store.finish("task-1", outcome, _worker(status))
                self.assertEqual(caught.exception.code, "invalid_state")
        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
        self.assertEqual(found.state, TaskState.WORKING)
        self.assertEqual(found.artifacts, ())

    def test_upgrade_restores_binding_and_rolls_back_duplicate_history(self) -> None:
        from tests.a2a_fixtures import channel_message

        with SqliteTaskStore(self.path) as store:
            first = store.begin("a", message=channel_message("a", "first", session_id=" S "))
            second = store.begin("b", message=channel_message("b", "second", session_id="T"))
        with sqlite3.connect(self.path) as db:
            db.execute("DROP INDEX idx_tasks_session_id")
            db.execute("ALTER TABLE tasks DROP COLUMN session_id")
            db.execute("UPDATE messages SET message_json = replace(message_json, ?, ?)", ('"T"', '"S"'))
        db.close()
        with self.assertRaisesRegex(ValueError, "Duplicate session_id"):
            SqliteTaskStore(self.path)
        with sqlite3.connect(self.path) as db:
            self.assertNotIn("session_id", [row[1] for row in db.execute("PRAGMA table_info(tasks)")])
            db.execute("UPDATE messages SET message_json = replace(message_json, ?, ?) WHERE message_id='b'", ('"S"', '"T"'))
        db.close()
        with SqliteTaskStore(self.path) as store:
            self.assertEqual(store.get(first.task.id).session_id, "S")
            self.assertEqual(store.get(second.task.id).session_id, "T")
            with self.assertRaises(MachineError) as error:
                store.begin("c", session_id="S")
            self.assertEqual(error.exception.code, "busy")

    def test_session_id_is_unique_persisted_and_checked_on_continue(self) -> None:
        def channel(message_id: str, session_id: str) -> dict:
            return {
                "messageId": message_id,
                "role": "ROLE_USER",
                "parts": [{
                    "mediaType": "application/json",
                    "data": {
                        "schema": "lng.station.channel.input/v1",
                        "session_id": session_id,
                        "task_id": None,
                        "user_id": "user-1",
                        "text": "问题",
                    },
                }],
            }

        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "status-1", "art-1")) as store:
            created = store.begin(
                "msg-1",
                session_id="sess-1",
                message=channel("msg-1", "sess-1"),
            )
            self.assertEqual(created.task.session_id, "sess-1")
            store.start("task-1")
            store.finish("task-1", TaskState.INPUT_REQUIRED, _worker("need_clarify"))

        with SqliteTaskStore(self.path) as again:
            found = again.get("task-1")
            self.assertEqual(found.session_id, "sess-1")
            with self.assertRaises(MachineError) as mismatch:
                again.begin(
                    "msg-3",
                    task_id="task-1",
                    session_id="sess-2",
                    message=channel("msg-3", "sess-2"),
                )
            self.assertEqual(mismatch.exception.code, "session_mismatch")
            continued = again.begin(
                "msg-4",
                session_id="sess-1",
                message=channel("msg-4", "sess-1"),
            )
            self.assertEqual(continued.effect, "continued")
            self.assertEqual(continued.task.session_id, "sess-1")
            self.assertEqual((continued.task.id, continued.task.context_id), ("task-1", "ctx-1"))

    def test_authorization_is_not_stored(self) -> None:
        with SqliteTaskStore(self.path, ids=_ids("task-1", "ctx-1", "task-2", "ctx-2")) as store:
            with self.assertRaises(ValueError):
                store.begin("msg-secret", message={"Authorization": "secret"})
            created = store.begin("msg-1")
            store.start(created.task.id)
            with self.assertRaises(ValueError):
                store.finish(
                    created.task.id,
                    TaskState.COMPLETED,
                    {"status": "completed", "output": {"bearer": "secret"}},
                )
        self.assertNotIn("secret", _stored_text(self.path))
        with SqliteTaskStore(self.path) as again:
            found = again.get(created.task.id)
        self.assertEqual(found.state, TaskState.WORKING)
        self.assertEqual(found.artifacts, ())

    def test_missing_task_is_not_created(self) -> None:
        with SqliteTaskStore(self.path) as store:
            with self.assertRaises(MachineError) as caught:
                store.begin("msg-2", task_id="missing")
            self.assertEqual(caught.exception.code, "not_found")
            with self.assertRaises(MachineError) as missing:
                store.get("missing")
            self.assertEqual(missing.exception.code, "not_found")
        self.assertEqual(_task_count(self.path), 0)


def _stored_text(path: Path) -> str:
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute(
            """
            SELECT message_json FROM messages
            UNION ALL
            SELECT artifact_json FROM artifacts
            UNION ALL
            SELECT IFNULL(status_message_json, '') FROM tasks
            """
        ).fetchall()
    finally:
        connection.close()
    return "\n".join(row[0] for row in rows)


def _task_count(path: Path) -> int:
    connection = sqlite3.connect(path)
    try:
        return connection.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    finally:
        connection.close()


if __name__ == "__main__":
    unittest.main()
