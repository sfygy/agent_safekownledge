"""Live PostgreSQL checks. Skipped unless A2A_OPENGAUSS_TEST_DSN points at local port 5432."""

from __future__ import annotations

import os
import threading
import unittest

import psycopg
from psycopg.rows import dict_row

from app.a2a.machine import MachineError, TaskState
from app.a2a.store import PostgresTaskStore


def _local_dsn() -> str:
    dsn = os.environ.get("A2A_OPENGAUSS_TEST_DSN", "").strip()
    if not dsn:
        raise unittest.SkipTest("A2A_OPENGAUSS_TEST_DSN is not set")
    info = psycopg.conninfo.conninfo_to_dict(dsn)
    host = str(info.get("host") or "").strip("[]")
    port = int(info.get("port") or 5432)
    if host not in {"127.0.0.1", "localhost", "::1"} or port != 5432:
        raise unittest.SkipTest("A2A_OPENGAUSS_TEST_DSN must target local port 5432")
    return dsn


def _ids(*values: str):
    pool = list(values)
    extra = 0

    def next_id() -> str:
        nonlocal extra
        if pool:
            return pool.pop(0)
        extra += 1
        return f"lng025-extra-{extra}"

    return next_id


def _channel(message_id: str, text: str, business_task_id: str = "biz-lng025", *, session_id: str = "lng025") -> dict:
    return {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [{
            "data": {
                "schema": "lng.station.channel.input/v1",
                "session_id": session_id,
                "task_id": business_task_id,
                "user_id": "lng025",
                "text": text,
            },
        }],
    }


def _worker(status: str, speech: str) -> dict:
    return {
        "schema": "lng.station.worker.output/v1",
        "status": status,
        "output": {},
        "progress": {"link": "", "milestone": "", "percent": 0},
        "speech": speech,
        "options": [],
        "delegate_to": None,
    }


class PostgresIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dsn = _local_dsn()
        self.task_ids: list[str] = []
        self.addCleanup(self._cleanup)

    def _cleanup(self) -> None:
        if not self.task_ids:
            return
        with psycopg.connect(self.dsn, autocommit=True) as conn:
            conn.execute("SET default_transaction_read_only TO off")
            conn.execute("DELETE FROM a2a_artifacts WHERE task_id = ANY(%s)", (self.task_ids,))
            conn.execute("DELETE FROM a2a_messages WHERE task_id = ANY(%s)", (self.task_ids,))
            conn.execute("DELETE FROM a2a_tasks WHERE id = ANY(%s)", (self.task_ids,))

    def _remember(self, task_id: str) -> None:
        if task_id not in self.task_ids:
            self.task_ids.append(task_id)

    def test_schema_idempotence_order_conflict_and_restart(self) -> None:
        with PostgresTaskStore(self.dsn, ids=_ids("lng025-task", "lng025-ctx", "lng025-art")) as store:
            created = store.begin(
                "lng025-msg-1",
                message=_channel("lng025-msg-1", "安全阀校验周期是多久？"),
            )
            self._remember(created.task.id)
            self.assertEqual(created.task.business_task_id, "biz-lng025")
            store.start("lng025-task")
            store.append_working(
                "lng025-task",
                {
                    "schema": "lng.local.task_path/v0",
                    "kind": "task_path",
                    "route": "knowledge",
                    "steps": [],
                },
            )
            store.append_working(
                "lng025-task",
                {
                    "schema": "lng.local.task_progress/v0",
                    "kind": "task_progress",
                    "progress": {"link": "retrieve", "milestone": "检索", "percent": 40},
                },
            )
            waiting = store.finish(
                "lng025-task",
                TaskState.INPUT_REQUIRED,
                _worker("need_clarify", "请补充设备。"),
            )
            self.assertEqual(waiting.task.state, TaskState.INPUT_REQUIRED)
            with self.assertRaises(MachineError) as caught:
                store.begin(
                    "lng025-msg-conflict",
                    task_id="lng025-task",
                    context_id="other-ctx",
                    message=_channel("lng025-msg-conflict", "LNG储罐"),
                )
            self.assertEqual(caught.exception.code, "context_mismatch")
            replayed = store.begin("lng025-msg-1", message=_channel("lng025-msg-1", "安全阀校验周期是多久？"))
            self.assertEqual(replayed.effect, "replayed")
            with self.assertRaises(MachineError) as conflict:
                store.begin("lng025-msg-1", message=_channel("lng025-msg-1", "另一句"))
            self.assertEqual(conflict.exception.code, "message_conflict")

        with PostgresTaskStore(self.dsn) as again:
            found = again.get("lng025-task")
            self.assertEqual(found.state, TaskState.INPUT_REQUIRED)
            self.assertEqual(again.recover_interrupted(channel_only=True), ())
            history = again.read_history("lng025-task")
        self.assertEqual(history["messages"][0]["text"], "安全阀校验周期是多久？")
        self.assertEqual(
            [item["schema"] for item in history["artifacts"]],
            ["lng.local.task_path/v0", "lng.local.task_progress/v0", "lng.station.worker.output/v1"],
        )

        with psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row) as conn:
            identity = conn.execute(
                """
                SELECT is_identity, identity_generation
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'a2a_messages' AND column_name = 'seq'
                """
            ).fetchone()
            rows = conn.execute(
                """
                SELECT seq, artifact_json
                FROM a2a_artifacts
                WHERE task_id = %s
                ORDER BY seq
                """,
                ("lng025-task",),
            ).fetchall()
            saved = conn.execute(
                "SELECT message_json FROM a2a_messages WHERE message_id = %s",
                ("lng025-msg-1",),
            ).fetchone()
        self.assertEqual(identity["is_identity"], "YES")
        self.assertEqual(identity["identity_generation"], "ALWAYS")
        self.assertEqual([row["seq"] for row in rows], [1, 2, 3])
        self.assertIn("安全阀", saved["message_json"])
        self.assertNotIn("\\u", saved["message_json"])

    def test_same_message_from_two_connections_keeps_one_task(self) -> None:
        barrier = threading.Barrier(2)
        results: list = []
        errors: list[BaseException] = []

        def run() -> None:
            store = PostgresTaskStore(self.dsn)
            try:
                barrier.wait(timeout=5)
                step = store.begin("lng025-race-msg")
                self._remember(step.task.id)
                results.append(step)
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

    def test_working_channel_task_fails_on_recover_and_cancel_sticks(self) -> None:
        with PostgresTaskStore(
            self.dsn,
            ids=_ids("lng025-work", "lng025-work-ctx", "lng025-art", "lng025-status"),
        ) as store:
            store.begin("lng025-work-msg", message=_channel("lng025-work-msg", "关闭进料阀"))
            self._remember("lng025-work")
            store.start("lng025-work")
            store.append_working(
                "lng025-work",
                {
                    "schema": "lng.local.task_progress/v0",
                    "kind": "task_progress",
                    "progress": {"link": "retrieve", "milestone": "检索", "percent": 10},
                },
            )
            canceled = store.cancel("lng025-work")
        self.assertEqual(canceled.effect, "canceled")
        self.assertEqual(canceled.task.status_message["parts"][0]["data"]["text"], "任务已取消")

        with PostgresTaskStore(self.dsn, ids=_ids("lng025-hung", "lng025-hung-ctx")) as store:
            store.begin("lng025-hung-msg", message=_channel("lng025-hung-msg", "仍在检索", session_id="lng025-hung"))
            self._remember("lng025-hung")
            store.start("lng025-hung")
        with PostgresTaskStore(self.dsn) as again:
            changed = {task.id: task for task in again.recover_interrupted(channel_only=True)}
        self.assertEqual(changed["lng025-hung"].state, TaskState.FAILED)
        self.assertEqual(
            changed["lng025-hung"].artifacts[-1]["parts"][0]["data"]["speech"],
            "任务因服务重启中断",
        )


if __name__ == "__main__":
    unittest.main()
