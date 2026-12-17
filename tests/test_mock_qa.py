"""Exercise the real station router and executor against a disposable task store."""

from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.a2a.router import mount_a2a
from app.a2a.service import DELEGATE_TEXT
from app.a2a.store import SqliteTaskStore
from app.query.mock_qa import load_mock_qa
from tests.test_a2a_routes import _frames, _headers, _payload, _settings


# Keep the approved wording and expected leaf IDs independent of the demo YAML.
APPROVED = [
    ("LNG计量前需要做哪些检查？", "我问的是LNG卸货计量前，需要核查哪些条件？",
     "need_clarify", "kb-safety-2026-72d79c1db828", "舱容表"),
    ("储罐设计有什么要求？", "我想了解储罐地基及基础设计有什么要求？",
     "need_clarify", "kb-safety-2026-459500c1fb8d", "岩土工程勘察"),
    ("加注站消防活动多久开展一次？", "加注站消防演练的频次要求是多久不少于一次？",
     "need_clarify", "kb-safety-2026-b702bf13b20f", "每季度一次"),
    ("帮我看看现在自动分析器室里有没有配备灭火器。", "那按照规范，自动分析器室内需要配备灭火器吗？",
     "out_of_scope", "kb-safety-2026-cda852636a97", "应设有灭火器"),
    ("帮我调取一下我们加注站现行的专项应急预案。", "那LNG车辆加注站的专项应急预案应包括哪些类型的突发事件？",
     "out_of_scope", "kb-safety-2026-4334cc1f66a3", "防台风防洪"),
    ("帮我查一下站里最近有没有开展低温冻伤应急培训。", "那加注站的应急预案里是否需要包含LNG低温冻伤的应急处理程序？",
     "out_of_scope", "kb-safety-2026-d7341614c000", "低温冻伤及窒息"),
]

DIALOGUES = [
    ("LNG计量前需要做哪些检查？", "我说的是卸货计量前，具体要核查哪些条件？", "0018", "舱容表"),
    ("储罐设计有什么要求？", "我问的是地基及基础设计。", "0035", "岩土工程勘察"),
    ("加注站消防活动有哪些要求？", "消防演练多久一次？", "0071", "每季度一次"),
    ("帮我查看现场灭火器", "那自动分析器室需要配备吗？", "0027", "应设有灭火器"),
    ("调取现行预案", "那加注站专项预案包括哪些事件类型？", "0084", "防台风防洪"),
    ("查培训记录", "那应急预案需要包含LNG低温冻伤处理吗？", "0108", "低温冻伤及窒息"),
]


@pytest.fixture
def station(tmp_path, monkeypatch):
    config = load_mock_qa().model_copy(deep=True)
    config.enabled = True
    monkeypatch.setattr("app.query.orchestrator.load_mock_qa", lambda: config)
    forbidden = Mock(side_effect=AssertionError("offline demo entered live pipeline"))
    for name in (
        "app.conclude.chat_complete",
        "app.retrieval.search_vectors",
        "app.retrieval.search_keywords",
        "app.question_pipeline.understand_question",
        "app.query.orchestrator._answer_knowledge_with_l2_attempts",
    ):
        monkeypatch.setattr(name, forbidden)
    store = SqliteTaskStore(tmp_path / "tasks.sqlite")
    application = FastAPI()
    mount_a2a(application, _settings(), store=store)
    try:
        with TestClient(application) as client:
            yield client, store, config
    finally:
        store.close()
        forbidden.assert_not_called()


def send(client, message_id, question, **kwargs):
    body = _payload(message_id, question=question, **kwargs)
    response = client.post("/message:send", json=body, headers=_headers())
    assert response.status_code == 200, response.text
    return response.json()["task"]


@pytest.mark.parametrize("original", [False, True])
@pytest.mark.parametrize("opening,reply,suffix,excerpt", DIALOGUES)
def test_two_turns(station, opening, reply, suffix, excerpt, original):
    client, store, config = station
    case, = [item for item in config.cases if item.chunk_id.endswith("#" + suffix)]
    first = send(client, "first", opening)
    assert first["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert first["artifacts"] == []
    prompt = first["status"]["message"]["parts"][0]["data"]["text"]
    assert prompt == (case.clarification or DELEGATE_TEXT)
    task_id = first["id"]
    context = dict(task_id=task_id, context_id=first["contextId"])
    before = store.read_history(task_id)
    assert send(client, "first", opening)["id"] == task_id
    assert store.read_history(task_id) == before

    question = case.question if original else reply
    final = send(client, "follow", question, **context)
    assert (final["id"], final["contextId"]) == (task_id, first["contextId"])
    assert final["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    artifact, = final["artifacts"]
    body = artifact["parts"][0]["data"]
    assert body["schema"] == "lng.station.channel.output/v1"
    quote, = body["blocks"]
    assert quote["type"] == "quote" and excerpt in quote["content"]
    assert quote["content"] == case.leaf.text
    prefix, _, rest = case.leaf.doc_name.partition(" ")
    code = prefix.replace("_", "/").replace("ㄍ", "/")
    assert quote["citation"].count(code) == 1
    assert rest[:5] in quote["citation"]
    location = case.leaf.locator.split("·")[-1]
    unit = "章" if location == "8" else "条"
    assert f"第{location}{unit}" in quote["citation"]
    history = store.read_history(task_id)
    assert [m["message_id"] for m in history["messages"]] == ["first", "follow"]
    waiting, done, channel = history["artifacts"]
    assert channel == body
    assert waiting["status"] == ("need_clarify" if case.clarification else "need_delegate")
    assert waiting["output"]["answer_status"] == ("need_clarify" if case.clarification else "out_of_scope")
    assert waiting["speech"] == prompt
    assert done["status"] == "completed"
    assert done["output"]["answer_status"] == "answered"
    assert done["output"]["citations"][0]["leaf_id"] == case.leaf.leaf_id
    assert send(client, "follow", question, **context)["artifacts"] == final["artifacts"]
    assert store.read_history(task_id) == history


def test_context_isolation_and_miss(station):
    client, store, config = station
    first = send(client, "first", "储罐设计")
    other = send(client, "other", "查培训记录", session_id="other")
    wrong = _payload("wrong", question="地基及基础", task_id=first["id"], context_id=other["contextId"])
    assert client.post("/message:send", json=wrong, headers=_headers()).status_code == 400
    for list_questions in (True, False):
        config.list_questions = list_questions
        miss = send(client, str(list_questions), "地基及基础", session_id=str(list_questions), context_id=first["contextId"])
        assert miss["id"] != first["id"]
        assert miss["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
        text = miss["artifacts"][0]["parts"][0]["data"]["blocks"][0]["content"]
        assert config.miss_message in text
        assert (config.cases[0].question in text) == list_questions
        done = send(client, "follow", "地基及基础", task_id=first["id"])
        assert done["contextId"] == first["contextId"]
    assert "岩土工程勘察" in done["artifacts"][0]["parts"][0]["data"]["blocks"][0]["content"]
    assert len(store.read_history(other["id"])["messages"]) == 1


def test_original_question_alone_and_unrelated_followup(station):
    client, _, config = station
    for case in config.cases:
        answer = send(client, case.case_id, case.question, session_id=case.case_id)
        assert answer["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
        assert case.leaf.text in answer["artifacts"][0]["parts"][0]["data"]["blocks"][0]["content"]
    waiting = send(client, "start", "储罐设计")
    unrelated = send(client, "other", "消防演练多久一次？", task_id=waiting["id"])
    assert unrelated["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert config.miss_message in unrelated["artifacts"][0]["parts"][0]["data"]["blocks"][0]["content"]


def test_long_lived_session_keeps_answering_new_rounds_in_one_task(station):
    client, store, config = station
    case1, case2, case3 = config.cases[0], config.cases[1], config.cases[2]
    business_id = "business-long-session"
    session_id = "sess-mock-long"

    first = send(
        client,
        "round-1",
        case1.question,
        business_task_id=business_id,
        session_id=session_id,
    )
    task_id, context_id = first["id"], first["contextId"]
    assert first["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert "message" not in first["status"]
    assert len(first["artifacts"]) == 1
    assert first["artifacts"][0]["parts"][0]["data"]["task_id"] == business_id
    assert store.get(task_id).session_id == session_id

    # A new opening in the same task asks for clarification; no new answer
    # artifact is added, and only the status message carries the question.
    clarify = send(
        client,
        "round-2",
        case2.opening,
        task_id=task_id,
        context_id=context_id,
        business_task_id=business_id,
        session_id=session_id,
    )
    assert (clarify["id"], clarify["contextId"]) == (task_id, context_id)
    assert clarify["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert clarify["status"]["message"]["parts"][0]["data"]["text"] == case2.clarification
    assert len(clarify["artifacts"]) == 1

    answered = send(
        client,
        "round-3",
        case2.question,
        task_id=task_id,
        context_id=context_id,
        business_task_id=business_id,
        session_id=session_id,
    )
    assert (answered["id"], answered["contextId"]) == (task_id, context_id)
    assert answered["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert "message" not in answered["status"]
    assert len(answered["artifacts"]) == 2
    assert case2.leaf.text in answered["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"]
    assert answered["artifacts"][-1]["parts"][0]["data"]["task_id"] == business_id

    direct = send(
        client,
        "round-4",
        case3.question,
        task_id=task_id,
        context_id=context_id,
        business_task_id=business_id,
        session_id=session_id,
    )
    assert direct["id"] == task_id
    assert direct["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
    assert len(direct["artifacts"]) == 3
    assert case3.leaf.text in direct["artifacts"][-1]["parts"][0]["data"]["blocks"][0]["content"]


@pytest.mark.parametrize("transport", ["send", "stream"])
@pytest.mark.parametrize("opening,reply,expected,leaf_id,excerpt", APPROVED)
def test_approved_dialogue(station, transport, opening, reply, expected, leaf_id, excerpt):
    client, store, _ = station
    business_id = "business-" + leaf_id

    def stream(message_id, text, task_id=None):
        body = _payload(message_id, question=text, task_id=task_id, business_task_id=business_id)
        response = client.post("/message:stream", json=body, headers=_headers())
        assert response.status_code == 200, response.text
        return _frames(response.text)

    if transport == "stream":
        start, waiting = stream("create", opening)
        task = start["task"]
        status = waiting["statusUpdate"]["status"]
    else:
        task = send(client, "create", opening, business_task_id=business_id)
        status = task["status"]
    assert status["state"] == "TASK_STATE_INPUT_REQUIRED"
    prompt = status["message"]["parts"][0]["data"]["text"]
    first, = store.read_history(task["id"])["artifacts"]
    assert first["output"]["answer_status"] == expected
    if expected == "out_of_scope":
        assert first["status"] == "need_delegate"
        assert prompt == DELEGATE_TEXT
    else:
        assert first["status"] == "need_clarify"
        assert prompt and prompt != DELEGATE_TEXT

    follow_id = "request-2:kb:follow"
    if transport == "stream":
        # The brain sends the handle only. The store must retain the context.
        resumed, update, finished = stream(follow_id, reply, task["id"])
        continued = resumed["task"]
        final_status = finished["statusUpdate"]["status"]
        artifact = update["artifactUpdate"]["artifact"]
    else:
        continued = send(client, follow_id, reply, task_id=task["id"],
                         context_id=task["contextId"], business_task_id=business_id)
        final_status = continued["status"]
        artifact, = continued["artifacts"]
    assert continued["id"] == task["id"]
    assert continued["contextId"] == task["contextId"]
    assert final_status["state"] == "TASK_STATE_INPUT_REQUIRED"
    history = store.read_history(task["id"])
    assert [message["message_id"] for message in history["messages"]] == ["create", follow_id]
    _, done, channel = history["artifacts"]
    assert done["output"]["answer_status"] == "answered"
    citation, = done["output"]["citations"]
    assert citation["leaf_id"] == leaf_id
    assert excerpt in citation["quote"]
    output = artifact["parts"][0]["data"]
    assert output == channel
    assert output["task_id"] == business_id
    assert excerpt in output["text"]
    assert "演示资料（待核实）" not in output["text"]
    assert output["blocks"][0]["content"] == citation["quote"]
