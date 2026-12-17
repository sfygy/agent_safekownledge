"""Task transitions use A2A 1.0 state names."""

from __future__ import annotations

import unittest

from app.a2a.adapter import adapt_worker
from app.a2a.machine import MachineError, TaskMachine, TaskState


def _ids(*values: str):
    pool = iter(values)

    def next_id() -> str:
        return next(pool)

    return next_id


def _artifact(status: str = "completed") -> dict:
    return {
        "schema": "lng.station.worker.output/v1",
        "status": status,
        "output": {"answer_status": "answered"},
        "progress": {"link": "", "milestone": "", "percent": 0},
        "speech": "按原文回答。",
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


def _task_progress(percent: int = 20) -> dict:
    return {
        "schema": "lng.local.task_progress/v0",
        "kind": "task_progress",
        "progress": {"link": "understand", "milestone": "任务理解", "percent": percent},
    }


class TaskMachineTest(unittest.TestCase):
    def test_new_message_moves_from_submitted_to_working(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        created = machine.begin("msg-1")
        self.assertEqual(created.effect, "created")
        self.assertEqual(created.task.id, "task-1")
        self.assertEqual(created.task.context_id, "ctx-1")
        self.assertEqual(created.task.state, TaskState.SUBMITTED)

        started = machine.start("task-1")
        self.assertEqual(started.effect, "started")
        self.assertEqual(started.task.state, TaskState.WORKING)
        self.assertEqual(started.task.message_ids, ("msg-1",))

    def test_same_message_replays_the_original_task(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1", "task-2", "ctx-2"))
        machine.begin("msg-1")
        machine.start("task-1")
        replayed = machine.begin("msg-1", task_id="task-2", context_id="ctx-2")
        self.assertEqual(replayed.effect, "replayed")
        self.assertEqual(replayed.task.id, "task-1")
        self.assertEqual(replayed.task.state, TaskState.WORKING)
        with self.assertRaises(MachineError) as caught:
            machine.get("task-2")
        self.assertEqual(caught.exception.code, "not_found")

    def test_finish_records_the_worker_artifact(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        artifact = _artifact()
        finished = machine.finish("task-1", TaskState.COMPLETED, artifact)
        artifact["speech"] = "调用方事后修改"
        self.assertEqual(finished.effect, "finished")
        self.assertEqual(finished.task.state, TaskState.COMPLETED)
        self.assertEqual(finished.task.artifacts[0]["speech"], "按原文回答。")

    def test_cancel_discards_a_later_finish(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        canceled = machine.cancel("task-1")
        ignored = machine.finish("task-1", TaskState.COMPLETED, _artifact())
        ignored_clarify = machine.finish("task-1", TaskState.INPUT_REQUIRED, _artifact("need_clarify"))
        self.assertEqual(canceled.effect, "canceled")
        self.assertEqual(ignored.effect, "ignored")
        self.assertEqual(ignored.task.state, TaskState.CANCELED)
        self.assertEqual(ignored.task.artifacts, ())
        self.assertEqual(ignored_clarify.effect, "ignored")
        self.assertEqual(ignored_clarify.task.artifacts, ())
        repeated = machine.cancel("task-1")
        self.assertEqual(repeated.effect, "repeated")
        self.assertEqual(repeated.task.state, TaskState.CANCELED)

    def test_cancel_rejects_a_finished_task(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        machine.finish("task-1", TaskState.FAILED, _artifact("failed"))
        with self.assertRaises(MachineError) as caught:
            machine.cancel("task-1")
        self.assertEqual(caught.exception.code, "not_cancelable")
        self.assertEqual(machine.get("task-1").state, TaskState.FAILED)

    def test_second_message_follows_the_current_state(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1", context_id="ctx-kept")
        machine.start("task-1")
        with self.assertRaises(MachineError) as busy:
            machine.begin("msg-2", task_id="task-1")
        self.assertEqual(busy.exception.code, "busy")

        waiting = machine.finish("task-1", TaskState.INPUT_REQUIRED, _artifact("need_clarify"))
        self.assertEqual(waiting.task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(waiting.task.artifacts[0]["status"], "need_clarify")
        continued = machine.begin("msg-2", task_id="task-1")
        self.assertEqual(continued.effect, "continued")
        self.assertEqual(continued.task.state, TaskState.WORKING)
        self.assertEqual(continued.task.context_id, "ctx-kept")
        self.assertEqual(continued.task.message_ids, ("msg-1", "msg-2"))

        machine.finish("task-1", TaskState.COMPLETED, _artifact())
        reopened = machine.begin("msg-3", task_id="task-1")
        self.assertEqual(reopened.effect, "continued")
        self.assertEqual(reopened.task.state, TaskState.WORKING)
        self.assertEqual(reopened.task.message_ids, ("msg-1", "msg-2", "msg-3"))

    def test_context_mismatch_leaves_the_task_unchanged(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        machine.finish("task-1", TaskState.INPUT_REQUIRED, _artifact("need_clarify"))
        with self.assertRaises(MachineError) as caught:
            machine.begin("msg-2", task_id="task-1", context_id="other-ctx")
        self.assertEqual(caught.exception.code, "context_mismatch")
        task = machine.get("task-1")
        self.assertEqual(task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(task.message_ids, ("msg-1",))

    def test_missing_task_is_not_created(self) -> None:
        machine = TaskMachine()
        with self.assertRaises(MachineError) as caught:
            machine.begin("msg-2", task_id="missing")
        self.assertEqual(caught.exception.code, "not_found")

    def test_restart_fails_only_unfinished_work(self) -> None:
        machine = TaskMachine(ids=_ids("task-a", "ctx-a", "task-b", "ctx-b", "task-c", "ctx-c", "task-d", "ctx-d"))
        machine.begin("msg-a")
        machine.begin("msg-b")
        machine.start("task-b")
        machine.begin("msg-c")
        machine.start("task-c")
        machine.finish("task-c", TaskState.COMPLETED, _artifact())
        machine.begin("msg-d")
        machine.start("task-d")
        machine.finish("task-d", TaskState.INPUT_REQUIRED, _artifact("need_clarify"))

        changed = {task.id: task for task in machine.recover_interrupted()}
        self.assertEqual(set(changed), {"task-a", "task-b"})
        self.assertEqual(changed["task-a"].state, TaskState.FAILED)
        self.assertEqual(changed["task-a"].artifacts[-1]["output"]["error"], "interrupted_by_restart")
        self.assertEqual(changed["task-b"].artifacts[-1]["speech"], "任务因服务重启中断")
        self.assertEqual(machine.get("task-c").state, TaskState.COMPLETED)
        self.assertEqual(machine.get("task-d").state, TaskState.INPUT_REQUIRED)
        self.assertEqual(machine.get("task-d").artifacts[0]["status"], "need_clarify")
        self.assertEqual(machine.get("task-c").artifacts[0]["status"], "completed")

    def test_finish_uses_the_adapter_outcome(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")

        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "completed",
                "speech": "这个问题交给应急处置。",
                "output": {"answer_status": "out_of_scope", "suggest_intent": "emergency"},
                "cards": [],
            }

        adapted = adapt_worker(
            {
                "schema": "lng.station.worker.input/v1",
                "actor": {"user_id": "user-001"},
                "contract": {"intent": "knowledge_qa"},
                "step_input": {"mode": "answer", "question": "这边漏了！"},
            },
            answer=answer,
        )
        finished = machine.finish("task-1", adapted.task_outcome, adapted.artifact_data)
        self.assertEqual(finished.task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(finished.task.artifacts[0]["status"], "need_delegate")
        self.assertEqual(finished.task.artifacts[0]["delegate_to"], "emergency")

    def test_clarify_artifact_and_input_required_commit_together(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")

        def answer(_question: str, **_kwargs: object) -> dict[str, object]:
            return {
                "status": "need_clarify",
                "speech": "请补充设备。",
                "output": {"answer_status": "not_found"},
                "cards": [{"id": "pump-a", "label": "泵 A"}],
            }

        adapted = adapt_worker(
            {
                "schema": "lng.station.worker.input/v1",
                "actor": {"user_id": "user-001"},
                "contract": {"intent": "knowledge_qa"},
                "step_input": {"mode": "answer", "question": "那台泵检修要注意什么？"},
            },
            answer=answer,
        )
        finished = machine.finish("task-1", adapted.task_outcome, adapted.artifact_data)
        self.assertEqual(finished.task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(finished.task.artifacts[0]["status"], "need_clarify")
        self.assertEqual(finished.task.artifacts[0]["options"], [{"id": "pump-a", "label": "泵 A"}])

        continued = machine.begin("msg-2", task_id="task-1")
        self.assertEqual(continued.effect, "continued")
        self.assertEqual(continued.task.state, TaskState.WORKING)
        self.assertEqual(continued.task.artifacts[0]["status"], "need_clarify")

    def test_input_required_accepts_a_completed_answer_artifact(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        finished = machine.finish("task-1", TaskState.INPUT_REQUIRED, _artifact("completed"))
        self.assertEqual(finished.effect, "finished")
        self.assertEqual(finished.task.state, TaskState.INPUT_REQUIRED)
        self.assertEqual(finished.task.artifacts[0]["status"], "completed")
        task = machine.get("task-1")
        self.assertEqual(task.state, TaskState.INPUT_REQUIRED)
        continued = machine.begin("msg-2", task_id="task-1")
        self.assertEqual(continued.effect, "continued")
        self.assertEqual(continued.task.state, TaskState.WORKING)

    def test_finish_rejects_contradictory_artifact_status(self) -> None:
        pairs = (
            (TaskState.COMPLETED, "failed"),
            (TaskState.FAILED, "completed"),
            (TaskState.FAILED, "need_clarify"),
            (TaskState.INPUT_REQUIRED, "failed"),
        )
        for outcome, status in pairs:
            with self.subTest(outcome=outcome, status=status):
                machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
                machine.begin("msg-1")
                machine.start("task-1")
                with self.assertRaises(MachineError) as caught:
                    machine.finish("task-1", outcome, _artifact(status))
                self.assertEqual(caught.exception.code, "invalid_state")
                task = machine.get("task-1")
                self.assertEqual(task.state, TaskState.WORKING)
                self.assertEqual(task.artifacts, ())

    def test_append_working_keeps_the_task_in_working(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        path = machine.append_working("task-1", _task_path())
        progress = machine.append_working("task-1", _task_progress(35))
        self.assertEqual(path.effect, "appended")
        self.assertEqual(progress.effect, "appended")
        self.assertEqual(progress.task.state, TaskState.WORKING)
        self.assertEqual(len(progress.task.artifacts), 2)
        self.assertEqual(progress.task.artifacts[0]["schema"], "lng.local.task_path/v0")
        self.assertEqual(progress.task.artifacts[1]["progress"]["percent"], 35)

        finished = machine.finish("task-1", TaskState.COMPLETED, _artifact())
        self.assertEqual(finished.effect, "finished")
        self.assertEqual(finished.task.state, TaskState.COMPLETED)
        self.assertEqual(len(finished.task.artifacts), 3)
        self.assertEqual(finished.task.artifacts[-1]["status"], "completed")

    def test_append_after_cancel_is_ignored(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        machine.append_working("task-1", _task_progress(10))
        canceled = machine.cancel("task-1")
        ignored = machine.append_working("task-1", _task_progress(50))
        self.assertEqual(canceled.effect, "canceled")
        self.assertEqual(ignored.effect, "ignored")
        self.assertEqual(len(ignored.task.artifacts), 1)
        self.assertEqual(ignored.task.artifacts[0]["progress"]["percent"], 10)

    def test_append_rejects_terminal_worker_payload(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        with self.assertRaises(MachineError) as caught:
            machine.append_working("task-1", _artifact("completed"))
        self.assertEqual(caught.exception.code, "invalid_state")
        self.assertEqual(machine.get("task-1").artifacts, ())

    def test_append_rejects_submitted_and_finished_states(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        with self.assertRaises(MachineError) as caught:
            machine.append_working("task-1", _task_path())
        self.assertEqual(caught.exception.code, "invalid_state")

        machine.start("task-1")
        machine.finish("task-1", TaskState.COMPLETED, _artifact())
        with self.assertRaises(MachineError) as finished:
            machine.append_working("task-1", _task_progress())
        self.assertEqual(finished.exception.code, "invalid_state")

    def test_completed_clarify_continues_the_task(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        machine.begin("msg-1")
        machine.start("task-1")
        finished = machine.finish("task-1", TaskState.COMPLETED, _artifact("need_clarify"))
        self.assertEqual(finished.task.state, TaskState.COMPLETED)
        self.assertEqual(finished.task.artifacts[0]["status"], "need_clarify")
        continued = machine.begin("msg-2", task_id="task-1")
        self.assertEqual(continued.effect, "continued")
        self.assertEqual(continued.task.state, TaskState.WORKING)

    def test_one_task_per_session_and_replay(self) -> None:
        machine = TaskMachine(ids=_ids("task-1", "ctx-1"))
        created = machine.begin("msg-1", session_id="sess-1")
        self.assertEqual(created.task.session_id, "sess-1")
        with self.assertRaises(MachineError) as duplicate:
            machine.begin("msg-2", session_id="sess-1")
        self.assertEqual(duplicate.exception.code, "busy")
        with self.assertRaises(MachineError) as mismatch:
            machine.begin("msg-3", task_id="task-1", session_id="sess-2")
        self.assertEqual(mismatch.exception.code, "session_mismatch")
        replayed = machine.begin("msg-1", session_id="sess-1")
        self.assertEqual(replayed.effect, "replayed")
        self.assertEqual(replayed.task.id, "task-1")


if __name__ == "__main__":
    unittest.main()
