"""Offline session and SQL contracts, using only temporary SQLite."""
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.a2a.adapter import OUTPUT_SCHEMA, WorkerAdaptation, adapt_worker
from app.a2a.constants import TaskState
from app.a2a.models import SendMessageRequest
from app.a2a.service import ServiceError, TaskService
from app.a2a.session_memory import compact_turn, rewrite
from app.a2a.store import SqliteTaskStore
from app.a2a.store.turns import SessionTurns, _DDL
from app.config import load_settings
from app.configs.memory import MemorySettings, memory_settings
from app.query.intent import classify_query
from tests.a2a_fixtures import channel_message


def settings(**changes):
    values = memory_settings(use_env=False).model_dump()
    values.update(enabled=True)
    values.update(changes)
    return SimpleNamespace(memory=MemorySettings(**values))


@pytest.fixture
def store(tmp_path):
    with SqliteTaskStore(tmp_path / "tasks.sqlite") as opened:
        yield opened


def request(mid, text, **kwargs):
    return SendMessageRequest.model_validate({"message": channel_message(mid, text, **kwargs)})


def worker(status="completed"):
    return {
        "schema": OUTPUT_SCHEMA,
        "status": status,
        "speech": "请补充设备" if status != "completed" else "历史输出",
        "output": {
            "answer_status": "answered",
            "conclusion": "历史结论",
            "citations": [{"doc_name": "文档", "locator": "第一条", "leaf_id": "L1", "quote": "历史原文"}],
        },
    }


def service_for(store, seen, statuses, **options):
    outcomes = iter(statuses)

    def execute(data):
        seen.append(data["step_input"])
        status = next(outcomes)
        state = TaskState.COMPLETED if status == "completed" else TaskState.INPUT_REQUIRED
        return WorkerAdaptation(task_outcome=state, artifact_data=worker(status), trace_id="t", actor={})

    return TaskService(store, executor=execute, settings=settings(**options))


def run(service, mid, text, **kwargs):
    submission = service.submit(request(mid, text, **kwargs))
    assert submission.execute
    view = service.run(submission.view.id, submission.data)
    assert view.state in (TaskState.COMPLETED, TaskState.INPUT_REQUIRED)
    return view


def test_new_handle_replay_and_isolation(store):
    seen = []
    service = service_for(store, seen, ["completed"] * 4)
    first = run(service, "a", "LNG储罐如何检查？", business_task_id="")
    assert not service.submit(request("a", "LNG储罐如何检查？", business_task_id="")).execute
    second = run(service, "b", "它的周期呢？", business_task_id="new")
    assert second.id != first.id
    assert service.turns.cache[("user-001", "test-session")][1][0]["raw_question"] == "它的周期呢？"
    assert seen[-1] == {"mode": "answer", "question": "LNG储罐的周期呢？"}
    key = ("user-001", "test-session")
    turns = service.turns.recent(key)
    assert len(turns) == 2 and turns[0]["leaf_ids"] == ["L1"]
    assert "历史原文" not in str(turns)
    assert turns[0]["short_conclusion"] == "历史结论"
    run(service, "c", "它的周期呢？", session_id="other")
    run(service, "d", "它的周期呢？", user_id="other")
    assert [item["question"] for item in seen[-2:]] == ["它的周期呢？"] * 2


@pytest.mark.parametrize("pending", ["need_clarify", "need_delegate"])
def test_pending_priority(store, pending):
    seen = []
    service = service_for(store, seen, ["completed", pending, "completed"])
    run(service, "a", "储罐要求")
    view = run(service, "b", "动火要求")
    with pytest.raises(ServiceError):
        service.submit(request("bad", "它呢", task_id=view.id, user_id="other"))
    run(service, "c", "它呢", task_id=view.id)
    assert seen[-1]["prior_turn"]["question"] == "动火要求"
    assert seen[-1]["question"] == "它呢"


def test_off(store, monkeypatch, tmp_path):
    monkeypatch.delenv("LNG_MEMORY_ENABLED", raising=False)
    assert not load_settings(tmp_path).memory.enabled
    seen = []
    service = service_for(store, seen, ["completed"] * 2, enabled=False)
    first = run(service, "a", "储罐要求")
    assert run(service, "b", "它呢").id == first.id
    assert seen[-1]["question"] == "它呢"
    assert not store._exec("SELECT name FROM sqlite_master WHERE name='session_turns'").fetchone()
    monkeypatch.setenv("LNG_MEMORY_ENABLED", "true")
    assert load_settings(tmp_path).memory.enabled
    monkeypatch.setenv("LNG_MEMORY_CACHE_CAPACITY", "0")
    with pytest.raises(ValidationError):
        load_settings(tmp_path)


def test_cache_lru_expiry_and_write(store, monkeypatch):
    clock = [1]
    monkeypatch.setattr("app.a2a.store.turns.time.monotonic", lambda: clock[0])
    turns = SessionTurns(store, settings(cache_capacity=2, cache_ttl_seconds=5).memory)
    a, b, c = ("u", "a"), ("u", "b"), ("v", "a")
    turns.append(a, "1", {"n": 1})
    hit = turns.recent(a)
    turns.recent(b)
    assert turns.recent(a) is hit
    assert not turns.recent(c)
    assert b not in turns.cache
    clock[0] += 5
    assert turns.recent(a) is not hit
    turns.append(a, "2", {"n": 2})
    assert turns.recent(a) == ({"n": 2}, {"n": 1})
    cold = SessionTurns(store, settings(cache_enabled=False, window_turns=1).memory)
    assert cold.recent(a) == ({"n": 2},) and not cold.cache
    assert not SessionTurns(store, settings(token_budget=1).memory).recent(a)


@pytest.mark.parametrize("question", ["这个时候怎么办？", "那个星期呢？", "这个标准怎么规定？", "上述条款适用吗？"])
def test_non_subject_prefix(question):
    turn = compact_turn("储罐", "储罐", worker())
    assert rewrite(question, (turn,)) == question
    assert rewrite("这个怎么维护？", (turn,)) == "储罐怎么维护？"


@pytest.mark.parametrize("question", ["这个月检查了多少次？", "它今天检查了吗？", "那，那个设备现在如何？"])
def test_realtime_scope_preserved(question):
    turn = compact_turn("储罐", "储罐", worker())
    result = rewrite(question, (turn,))
    assert result == question
    assert classify_query(result).scope == "realtime_query"


@pytest.mark.parametrize("prefix", ["那", "那，", "那, "])
def test_prefixed_two_turn_reference(prefix):
    latest = compact_turn("阀门", "阀门", worker())
    earlier = compact_turn("储罐", "储罐", worker())
    question = prefix + "上上轮的设备呢？"
    assert rewrite(question, (latest, earlier)) == "储罐呢？"
    assert rewrite(question, (latest,)) == question


def test_memory_read_failure_keeps_answer(store, caplog):
    seen = []
    service = service_for(store, seen, ["completed"])
    store._exec("DROP TABLE session_turns")
    view = run(service, "m", "它多久检查一次？")
    assert view.state is TaskState.COMPLETED
    assert seen[0]["question"] == "它多久检查一次？"
    assert "session memory read failed: OperationalError" in caplog.text


def test_rewrite_and_guard():
    answer = worker()
    answer["output"]["conclusion"] = "每999天"
    turn = compact_turn("储罐", "储罐", answer)
    assert not turn["short_conclusion"]
    for question in ["换个话题，它呢", "那动火呢", "消防设施怎么检查？"]:
        assert rewrite(question, (turn,)) == question
    pair = compact_turn("储罐和阀门", "储罐和阀门", answer)
    assert rewrite("上上轮的设备呢", (pair, turn)) == "储罐呢"
    assert rewrite("它呢", (pair,), lambda *_: "阀门") == "阀门呢"
    assert rewrite("它呢", (pair,), lambda *_: "虚构") == "它呢"


def test_postgres_offline_resume_and_cold_reload(tmp_path, monkeypatch):
    from tests.test_a2a_postgres_store import _open

    monkeypatch.setenv("A2A_OPENGAUSS_SCHEMA", "")
    path = tmp_path / "pg.sqlite"
    seen = []

    def answer(question, **kwargs):
        seen.append(question)
        return worker()

    def execute(data):
        return adapt_worker(data, answer=answer)

    with _open(path) as store:
        service = TaskService(store, executor=execute, settings=settings())
        first = run(service, "one", "储罐检查要求")
        assert first.state is TaskState.INPUT_REQUIRED
        assert any("INSERT INTO session_turns" in sql and "%s" in sql for sql in store._conn.statements)
    with _open(path) as store:
        service = TaskService(store, executor=execute, settings=settings())
        second = run(service, "two", "它多久检查一次", task_id=first.id, context_id=first.context_id)
        assert second.id == first.id
        assert seen == ["储罐检查要求", "储罐多久检查一次"]


def test_rollback_does_not_publish(store):
    turns = SessionTurns(store, settings().memory)
    key = ("u", "s")
    turns.recent(key)

    def abort():
        turns.append(key, "m", {"status": "answered"})
        raise RuntimeError("abort")

    with pytest.raises(RuntimeError, match="abort"):
        store._transaction(abort, write=True)
    assert not turns.recent(key)


def test_sql_and_line_contract():
    migration = Path("sql/migrations/002_session_turns.sql").read_text(encoding="utf8")
    assert _DDL.format(table="safeqa.session_turns") + ";" in migration
    bootstrap = Path("sql/opengauss_safeqa.sql").read_text(encoding="utf8")
    ddl, grant = migration.strip().split("\n\n")
    assert ddl in bootstrap and grant in bootstrap
    with sqlite3.connect(":memory:") as db:
        for _ in range(2):
            db.execute(ddl.replace("safeqa.", ""))
    assert not [p for p in Path("app").rglob("*.py") if len(p.read_text(encoding="utf8").splitlines()) > 230]
