"""模拟智慧大脑，通过 HTTP 验证安全经验知识智能体的 A2A 通道契约。"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

import httpx


OUTPUT_SCHEMA = "lng.station.channel.output/v1"
STATE_FOR_STATUS = {
    # Answered Q&A rounds now stay open in INPUT_REQUIRED with an answer
    # artifact; "completed" remains the semantic answer expectation.
    "completed": "TASK_STATE_INPUT_REQUIRED",
    "failed": "TASK_STATE_FAILED",
    "need_clarify": "TASK_STATE_INPUT_REQUIRED",
}
OPEN_STATES = {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"}
LIMITS = [
    "通道只传输过程文字及答复。L2 规划来源和执行情况需用服务端诊断核验。",
    "本脚本以 HTTP 模拟大脑调用。真实智慧大脑节点 6/7 需在目标环境验证。",
    "建议改派的状态映射待大脑组确认。",
]


class CheckFailure(RuntimeError):
    """One numbered check failed. The message is safe to print."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def build_channel_message(
    message_id: str,
    question: str,
    *,
    user_id: str,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Construct the wire request independently of the service and its client."""

    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [{
            "mediaType": "application/json",
            "data": {
                "schema": "lng.station.channel.input/v1",
                "session_id": session_id or message_id,
                "task_id": business_task_id,
                "user_id": user_id,
                "text": question,
                "file": [],
            },
        }],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return message


def error_reason(response: httpx.Response) -> str | None:
    try:
        details = response.json().get("error", {}).get("details", [])
    except (ValueError, AttributeError):
        return None
    if not isinstance(details, list) or not details or not isinstance(details[0], dict):
        return None
    reason = details[0].get("reason")
    return reason if isinstance(reason, str) else None


def _require(code: str, condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(code, message)


def _redact(text: str, token: str) -> str:
    if token and token in text:
        return text.replace(token, "[REDACTED]")
    return text


def _snippet(response: httpx.Response, token: str) -> str:
    text = _redact(response.text[:400], token)
    return f"HTTP {response.status_code} reason={error_reason(response)} body={text}"


def assert_error(code: str, response: httpx.Response, status: int, reason: str, token: str) -> None:
    if token and token in response.text:
        raise CheckFailure(code, "错误响应包含了 Bearer Token")
    if response.status_code != status or error_reason(response) != reason:
        raise CheckFailure(code, f"预期 HTTP {status} / {reason}，实际 {_snippet(response, token)}")


def _json_data(parts: Any) -> dict[str, Any] | None:
    if not isinstance(parts, list) or len(parts) != 1:
        return None
    part = parts[0]
    if not isinstance(part, dict) or part.get("mediaType") != "application/json":
        return None
    if part.keys() & {"text", "raw", "url"}:
        return None
    data = part.get("data")
    return data if isinstance(data, dict) else None


def status_text(code: str, status: dict[str, Any], task_id: str, context_id: str) -> str | None:
    message = status.get("message")
    if message is None:
        return None
    data = _json_data(message.get("parts"))
    _require(
        code,
        message.get("role") == "ROLE_AGENT"
        and bool(message.get("messageId"))
        and (message.get("taskId"), message.get("contextId")) == (task_id, context_id)
        and data is not None,
        "状态消息应包含原 Task 和 Context、ROLE_AGENT、单个 JSON data Part",
    )
    assert data is not None
    if status["state"] == "TASK_STATE_WORKING":
        _require(
            code,
            data.get("schema") == "lng.station.channel.output/v1",
            "执行进度须使用 lng.station.channel.output/v1",
        )
        blocks = data.get("blocks") if isinstance(data.get("blocks"), list) else []
        inner = next(
            (
                block
                for block in blocks
                if isinstance(block, dict) and block.get("type") == "inner"
            ),
            None,
        )
        content = (inner or {}).get("content") if isinstance(inner, dict) else None
        text = data.get("text")
        _require(code, isinstance(text, str) and bool(text.strip()), "执行进度须提供非空 data.text")
        _require(
            code,
            isinstance(content, str) and bool(content.strip()),
            "执行进度须提供 nonempty type=inner block",
        )
        return text
    _require(
        code,
        not (
            isinstance(data.get("blocks"), list)
            and any(isinstance(block, dict) and block.get("type") == "inner" for block in data["blocks"])
        ),
        "非执行中状态不能带 inner 过程块",
    )
    _require(code, isinstance(data.get("text"), str), "状态消息应包含 data.text")
    return data["text"]


def output_artifacts(
    code: str, task: dict[str, Any], *, expected_task_id: str | None = None
) -> list[dict[str, Any]]:
    artifacts = task.get("artifacts", [])
    _require(code, isinstance(artifacts, list), "artifacts 应为数组")
    seen = set()
    for artifact in artifacts:
        artifact_id = artifact.get("artifactId")
        _require(code, isinstance(artifact_id, str) and bool(artifact_id), "产物缺少 artifactId")
        _require(code, artifact_id not in seen, "Task 快照包含重复的 artifactId")
        seen.add(artifact_id)
        data = _json_data(artifact.get("parts"))
        _require(
            code,
            data is not None and data.get("schema") == OUTPUT_SCHEMA
            and "task_id" in data and data["task_id"] == expected_task_id and "template" not in data,
            f"产物需要单个 channel.output/v1 JSON data Part，且业务 task_id 为 {expected_task_id!r}",
        )
        assert data is not None
        blocks = data.get("blocks")
        _require(
            code,
            isinstance(blocks, list) and bool(blocks) and all(
                isinstance(block, dict)
                and (
                    block.get("type") == "text"
                    or (block.get("type") == "quote" and isinstance(block.get("citation"), str) and block["citation"])
                )
                and isinstance(block.get("content"), str)
                and bool(block["content"])
                for block in blocks
            ),
            "产物应包含有序的文字或原文引用块",
        )
    return artifacts


def _task_state(task: dict[str, Any]) -> str:
    status = task.get("status")
    if not isinstance(status, dict):
        return ""
    state = status.get("state")
    return state if isinstance(state, str) else ""


def assert_result(
    code: str,
    task: dict[str, Any],
    *,
    state: str,
    expected_task_id: str | None = None,
    expect_answer: bool | None = None,
) -> list[dict[str, Any]]:
    _require(code, bool(task.get("id") and task.get("contextId")), "响应缺少 Task ID 或 Context ID")
    actual = _task_state(task)
    _require(code, actual == state, f"预期 {state}，实际 {actual}")
    artifacts = output_artifacts(code, task, expected_task_id=expected_task_id)
    text = status_text(code, task["status"], task["id"], task["contextId"])
    if state == "TASK_STATE_COMPLETED" or expect_answer is True:
        _require(code, bool(artifacts), "完成的问答应包含文字产物")
    elif state == "TASK_STATE_INPUT_REQUIRED":
        if expect_answer is not False:
            _require(code, bool(text and text.strip()), "澄清状态缺少文字追问")
        else:
            _require(code, not artifacts, "需要补充或改派时不应返回回答产物")
            _require(code, bool(text and text.strip()), "澄清状态缺少文字追问")
    return artifacts


def _iter_sse_lines(chunks: Iterator[str]) -> Iterator[str]:
    """Split SSE bytes into lines on LF, CRLF, or a bare CR."""

    tail = ""
    for chunk in chunks:
        buffered = tail + chunk
        trailing_cr = buffered.endswith("\r")
        if trailing_cr:
            buffered = buffered[:-1]
        lines = re.split(r"\r\n|[\r\n]", buffered)
        tail = lines.pop() + ("\r" if trailing_cr else "")
        yield from lines
    if tail.endswith("\r"):
        yield tail[:-1]


def parse_sse(response: httpx.Response, token: str) -> Iterator[dict[str, Any]]:
    data_lines: list[str] = []
    for line in _iter_sse_lines(response.iter_text()):
        if token and token in line:
            raise CheckFailure("T05", "响应包含了 Bearer Token")
        if not line and data_lines:
            raw = "\n".join(data_lines)
            data_lines.clear()
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise CheckFailure("T05", "SSE data 应为 JSON 对象")
            yield parsed
        elif line.startswith("data:"):
            data_lines.append(line[5:].removeprefix(" "))


class BrainClient:
    """Independent HTTP verification of the A2A routes."""

    def __init__(self, http: httpx.Client, token: str) -> None:
        self.http = http
        self.token = token

    def headers(self, *, version: str | None = "1.0", token: str | None = None, accept: str | None = None) -> dict[str, str]:
        headers: dict[str, str] = {}
        if version is not None:
            headers["A2A-Version"] = version
        presented = self.token if token is None else token
        if presented:
            headers["Authorization"] = f"Bearer {presented}"
        if accept is not None:
            headers["Accept"] = accept
        return headers

    def request(self, method: str, path: str, *, code: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise CheckFailure(code, "请求超时，未在限定时间内收到响应") from exc
        except httpx.TransportError as exc:
            raise CheckFailure(code, f"无法连接智能体：{exc.__class__.__name__}") from exc
        if self.token and self.token in response.text:
            raise CheckFailure(code, "响应包含了 Bearer Token")
        return response

    def send(self, message: dict[str, Any], *, code: str, return_immediately: bool | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"message": message}
        if return_immediately is not None:
            body["configuration"] = {"returnImmediately": return_immediately}
        response = self.request("POST", "/message:send", code=code, json=body, headers=self.headers())
        if response.status_code == 504:
            raise CheckFailure(code, f"服务等待超时，{_snippet(response, self.token)}")
        if response.status_code != 200:
            raise CheckFailure(code, f"message:send 失败，{_snippet(response, self.token)}")
        try:
            payload = response.json()
        except Exception as exc:
            raise CheckFailure(code, "message:send 响应不是 JSON") from exc
        task = payload.get("task") if isinstance(payload, dict) else None
        if not isinstance(task, dict) or "status" not in task:
            raise CheckFailure(code, "message:send 响应必须是 {\"task\": {...}}")
        return task

    def stream(self, message: dict[str, Any], *, code: str, opening_only: bool = False) -> list[dict[str, Any]]:
        headers = self.headers(accept="text/event-stream")
        try:
            with self.http.stream(
                "POST",
                "/message:stream",
                json={"message": message},
                headers=headers,
            ) as response:
                if response.status_code != 200:
                    response.read()
                    if response.status_code == 504:
                        raise CheckFailure(code, f"服务等待超时，{_snippet(response, self.token)}")
                    raise CheckFailure(code, f"message:stream 失败，{_snippet(response, self.token)}")
                media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                _require(code, media == "text/event-stream", f"流式接口未返回 SSE，实际 {media or '空'}")
                frames = parse_sse(response, self.token)
                if opening_only:
                    first = next(frames, None)
                    return [first] if first is not None else []
                return list(frames)
        except CheckFailure:
            raise
        except httpx.TimeoutException as exc:
            raise CheckFailure(code, "请求超时，未在限定时间内收到响应") from exc
        except httpx.TransportError as exc:
            raise CheckFailure(code, f"无法连接智能体：{exc.__class__.__name__}") from exc

    def get_task(self, task_id: str, *, code: str) -> dict[str, Any]:
        response = self.request(
            "GET", f"/tasks/{quote(task_id, safe='')}", code=code, headers=self.headers(), params={"historyLength": 0}
        )
        if response.status_code != 200:
            raise CheckFailure(code, f"查询任务失败，{_snippet(response, self.token)}")
        try:
            task = response.json()
        except Exception as exc:
            raise CheckFailure(code, "查询响应不是 JSON") from exc
        if not isinstance(task, dict) or "task" in task or "id" not in task:
            raise CheckFailure(code, "GET /tasks/{id} 应直接返回 Task，而不是 {\"task\": ...}")
        return task

    def wait_until_settled(self, task_id: str, *, code: str, timeout: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            task = self.get_task(task_id, code=code)
            if _task_state(task) not in OPEN_STATES:
                return task
            if time.monotonic() >= deadline:
                raise CheckFailure(code, "任务在超时前仍未结束，已保留任务标识供查询")
            time.sleep(0.2)

    def cancel(self, task_id: str, *, code: str) -> httpx.Response:
        return self.request("POST", f"/tasks/{quote(task_id, safe='')}:cancel", code=code, json={}, headers=self.headers())


def check_card(client: BrainClient) -> dict[str, Any]:
    response = client.request("GET", "/.well-known/agent-card.json", code="T01", headers={"Cache-Control": "no-store"})
    _require("T01", response.status_code == 200, f"Agent Card 读取失败，{_snippet(response, client.token)}")
    try:
        card = response.json()
    except Exception as exc:
        raise CheckFailure("T01", "Agent Card 不是 JSON") from exc
    skills = card.get("skills") if isinstance(card, dict) else None
    _require(
        "T01",
        isinstance(skills, list) and any(isinstance(skill, dict) and skill.get("id") == "safety_experience_kb" for skill in skills),
        "名片缺少 safety_experience_kb 技能",
    )
    capabilities = card.get("capabilities") if isinstance(card, dict) else None
    _require("T01", isinstance(capabilities, dict) and capabilities.get("streaming") is True, "名片未声明流式能力")
    interfaces = card.get("supportedInterfaces") if isinstance(card, dict) else None
    supported = isinstance(interfaces, list) and any(
        isinstance(item, dict)
        and item.get("protocolBinding") == "HTTP+JSON"
        and item.get("protocolVersion") == "1.0"
        and isinstance(item.get("url"), str)
        and item["url"].startswith(("http://", "https://"))
        and not item["url"].endswith("/")
        for item in interfaces
    )
    _require("T01", supported, "名片未声明不带尾斜杠的 HTTP+JSON 1.0 地址")
    for field in ("defaultInputModes", "defaultOutputModes"):
        _require("T01", "application/json" in card.get(field, []), f"名片 {field} 缺少 application/json")
    schemes = card.get("securitySchemes") if isinstance(card, dict) else None
    bearer = isinstance(schemes, dict) and isinstance(schemes.get("bearer"), dict)
    return {"protocol": "HTTP+JSON/1.0", "skill": "safety_experience_kb", "auth_required": bearer}


def check_auth(client: BrainClient, *, auth_required: bool) -> dict[str, Any]:
    missing = client.request(
        "POST",
        "/message:send",
        code="T02",
        json={},
        headers=client.headers(token=""),
    )
    wrong = client.request(
        "POST",
        "/message:send",
        code="T02",
        json={},
        headers=client.headers(token="brain-smoke-wrong-token"),
    )
    if auth_required:
        _require("T02", bool(client.token), "Agent Card 声明了 Bearer，但未提供 A2A_BEARER_TOKEN")
        assert_error("T02", missing, 401, "UNAUTHENTICATED", client.token)
        assert_error("T02", wrong, 401, "UNAUTHENTICATED", client.token)
        return {"auth_required": True, "rejected": 401}
    if missing.status_code == 401 or wrong.status_code == 401:
        raise CheckFailure("T02", "名片未声明鉴权，但服务返回了 401")
    assert_error("T02", wrong, 400, "INVALID_ARGUMENT", client.token)
    return {
        "auth_required": False,
        "note": "服务未启用 Bearer。错误 Token 不会返回 401，后续请求仍会在提供 Token 时带上它。",
    }


def check_version(client: BrainClient) -> dict[str, Any]:
    response = client.request(
        "POST",
        "/message:send",
        code="T03",
        json={},
        headers=client.headers(version=None),
    )
    assert_error("T03", response, 400, "VERSION_NOT_SUPPORTED", client.token)
    return {"missing_version": 400}


def check_invalid_argument(client: BrainClient, invalid_message: dict[str, Any]) -> dict[str, Any]:
    response = client.request(
        "POST",
        "/message:send",
        code="E01",
        json={"message": invalid_message},
        headers=client.headers(),
    )
    assert_error("E01", response, 400, "INVALID_ARGUMENT", client.token)
    return {"invalid_channel_input": 400}


def check_content_type(client: BrainClient) -> dict[str, Any]:
    headers = client.headers()
    headers["Content-Type"] = "text/plain"
    response = client.request("POST", "/message:send", code="E03", content=b"{}", headers=headers)
    assert_error("E03", response, 400, "CONTENT_TYPE_NOT_SUPPORTED", client.token)
    return {"content_type": 400}


def check_missing_task(client: BrainClient) -> dict[str, Any]:
    response = client.request("GET", "/tasks/missing-task-brain-smoke", code="E02", headers=client.headers())
    assert_error("E02", response, 404, "TASK_NOT_FOUND", client.token)
    unknown = client.request(
        "POST",
        "/message:send",
        code="E02",
        json={
            "message": build_channel_message(
                f"brain-missing-{uuid.uuid4()}",
                "什么是突发性泄漏？",
                user_id="operator-001",
                task_id="missing-task-brain-smoke",
                context_id="missing-context",
            )
        },
        headers=client.headers(),
    )
    assert_error("E02", unknown, 404, "TASK_NOT_FOUND", client.token)
    return {"missing_task": 404}


def check_stream(
    client: BrainClient,
    message: dict[str, Any],
    *,
    state: str | None,
    code: str = "T05",
    expect_answer: bool | None = None,
) -> dict[str, Any]:
    frames = client.stream(message, code=code)
    _require(code, bool(frames) and "task" in frames[0], "SSE 首帧应为 Task")
    opening = frames[0]["task"]
    task_id, context_id = opening["id"], opening["contextId"]
    _require(code, bool(task_id and context_id), "首帧缺少 Task ID 或 Context ID")
    _require(code, _task_state(opening) in OPEN_STATES, "新任务的首帧应正在执行")
    artifacts = {item["artifactId"]: item for item in output_artifacts(code, opening)}
    status = opening["status"]
    status_text(code, status, task_id, context_id)
    progress = []
    for frame in frames[1:]:
        present = frame.keys() & {"task", "statusUpdate", "artifactUpdate"}
        _require(code, len(present) == 1, "SSE 帧应包含一个 Task、状态更新或产物更新")
        if "task" in frame:
            task = frame["task"]
            _require(code, (task["id"], task["contextId"]) == (task_id, context_id), "SSE Task 快照的句柄变化")
            artifacts.update((item["artifactId"], item) for item in output_artifacts(code, task))
            status = task["status"]
            continue
        event = frame[next(iter(present))]
        _require(code, (event["taskId"], event["contextId"]) == (task_id, context_id), "SSE 事件的句柄变化")
        if "statusUpdate" in frame:
            status = event["status"]
            text = status_text(code, status, task_id, context_id)
            if status["state"] in OPEN_STATES and text:
                progress.append(text)
        else:
            _require(code, not event.keys() & {"append", "lastChunk"}, "SSE 须发送完整 Artifact")
            artifact, = output_artifacts(code, {"artifacts": [event["artifact"]]})
            artifacts[artifact["artifactId"]] = artifact

    _require(code, "statusUpdate" in frames[-1], "SSE 应以本轮状态更新结束")
    collected = {**opening, "status": status, "artifacts": list(artifacts.values())}
    if state is not None:
        assert_result(code, collected, state=state, expect_answer=expect_answer)
        if expect_answer or state == "TASK_STATE_COMPLETED":
            _require(code, bool(progress), "成功的问答流缺少过程文字")
    return {"task": collected, "frames": len(frames), "progress_messages": len(progress)}


def check_idempotency(client: BrainClient, message: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    replayed = client.send(message, code="T07")
    _require("T07", replayed == original, "Send 重放改变了 Task 快照")
    frames = client.stream(message, code="T07")
    _require("T07", frames == [{"task": original}], "Stream 重放应返回相同的 Task 快照")
    return {"task_id": original["id"], "stream_frames": len(frames)}


def check_clarify(client: BrainClient, args: argparse.Namespace) -> dict[str, Any]:
    message = build_channel_message(f"brain-clarify-{uuid.uuid4()}", args.clarify_question, user_id=args.user_id)
    task = client.send(message, code="B01")
    assert_result("B01", task, state="TASK_STATE_INPUT_REQUIRED", expect_answer=False)
    followup = build_channel_message(
        f"brain-continue-{uuid.uuid4()}",
        args.continue_question,
        user_id=args.user_id,
        session_id=message["parts"][0]["data"]["session_id"],
        task_id=task["id"],
        context_id=task["contextId"],
    )
    mismatched = {**followup, "messageId": f"brain-mismatch-{uuid.uuid4()}", "contextId": "not-the-a2a-context"}
    rejected = client.request("POST", "/message:send", code="B01", json={"message": mismatched}, headers=client.headers())
    assert_error("B01", rejected, 400, "INVALID_ARGUMENT", client.token)
    _require("B01", client.get_task(task["id"], code="B01") == task, "错误 contextId 改变了原 Task")
    continued = client.send(followup, code="B01")
    assert_result("B01", continued, state="TASK_STATE_INPUT_REQUIRED", expect_answer=True)
    _require("B01", (continued["id"], continued["contextId"]) == (task["id"], task["contextId"]), "续跑改变了句柄")
    _require("B01", client.get_task(task["id"], code="B01") == continued, "Get 未返回续跑后的 Task")
    return {"task_id": task["id"], "continued_state": _task_state(continued)}


def check_scope(client: BrainClient, args: argparse.Namespace) -> dict[str, Any]:
    message = build_channel_message(f"brain-scope-{uuid.uuid4()}", args.delegate_question, user_id=args.user_id)
    observed = check_stream(client, message, state=None, code="B02")["task"]
    task = client.get_task(observed["id"], code="B02")
    _require("B02", task == observed, "Get 与超出范围问句的 SSE 快照不一致")
    _require("B02", not task["artifacts"], "超出问答范围时收到了业务产物")
    reason = status_text("B02", task["status"], task["id"], task["contextId"])
    _require("B02", bool(reason), "缺少超出问答范围的文字说明")
    return {"task_id": task["id"], "observed_state": _task_state(task), "reason": reason}


def check_recovery(client: BrainClient, args: argparse.Namespace) -> dict[str, Any]:
    code = "T09"
    message = build_channel_message(f"brain-recovery-{uuid.uuid4()}", args.continue_question, user_id=args.user_id)
    frames = client.stream(message, code=code, opening_only=True)
    _require(code, bool(frames) and "task" in frames[0], "断流前未收到 Task 句柄")
    opened = frames[0]["task"]
    current = client.wait_until_settled(opened["id"], code=code, timeout=args.timeout)
    artifacts = assert_result(code, current, state="TASK_STATE_INPUT_REQUIRED", expect_answer=True)
    _require(code, (opened["id"], opened["contextId"]) == (current["id"], current["contextId"]), "Get 恢复改变了句柄")
    return {"task_id": current["id"], "state": _task_state(current), "artifacts": len(artifacts)}


def check_cancel(client: BrainClient, args: argparse.Namespace, completed_task_id: str) -> dict[str, Any]:
    waiting = client.send(
        build_channel_message(f"brain-cancel-{uuid.uuid4()}", args.clarify_question, user_id=args.user_id),
        code="B03",
    )
    _require("B03", _task_state(waiting) == "TASK_STATE_INPUT_REQUIRED", "待取消任务没有停在澄清")
    canceled = client.cancel(waiting["id"], code="B03")
    if canceled.status_code != 200:
        raise CheckFailure("B03", f"取消等待输入的任务失败，{_snippet(canceled, client.token)}")
    body = canceled.json()
    _require("B03", "task" not in body and _task_state(body) == "TASK_STATE_CANCELED", "取消响应应直接返回已取消的 Task")
    current = client.get_task(waiting["id"], code="B03")
    _require("B03", current["id"] == waiting["id"] and _task_state(current) == "TASK_STATE_CANCELED", "查询未返回已取消任务")
    repeated = client.cancel(waiting["id"], code="B03")
    _require(
        "B03",
        repeated.status_code == 200 and _task_state(repeated.json()) == "TASK_STATE_CANCELED",
        "重复取消已取消任务应仍返回该已取消任务",
    )
    answered_cancel = client.cancel(completed_task_id, code="B03")
    _require(
        "B03",
        answered_cancel.status_code == 200
        and _task_state(answered_cancel.json()) == "TASK_STATE_CANCELED",
        "已回答但保持可续跑的任务应允许取消",
    )
    return {"canceled_task_id": waiting["id"], "completed_cancel": 200}


def _emit(payload: dict[str, Any], token: str) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(_redact(text, token))


def run(args: argparse.Namespace) -> int:
    checks: dict[str, Any] = {}
    stage = "connect"
    token = args.token
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=args.timeout, trust_env=False) as http:
            client = BrainClient(http, token)
            stage = "T01"
            card = check_card(client)
            checks[stage] = card
            stage = "T02"
            checks[stage] = check_auth(client, auth_required=bool(card["auth_required"]))
            stage = "T03"
            checks[stage] = check_version(client)
            stage = "E01"
            invalid = build_channel_message(f"brain-invalid-{uuid.uuid4()}", args.question, user_id=args.user_id)
            del invalid["parts"][0]["data"]["task_id"]
            checks[stage] = check_invalid_argument(client, invalid)
            stage = "E03"
            checks[stage] = check_content_type(client)
            stage = "E02"
            checks[stage] = check_missing_task(client)
            state = STATE_FOR_STATUS[args.expect_status]
            expect_answer = args.expect_status == "completed"
            stage = "E04"
            business_task_id = "business-smoke"
            business = build_channel_message(
                f"brain-business-{uuid.uuid4()}", args.question, user_id=args.user_id, business_task_id=business_task_id
            )
            business_task = client.send(business, code=stage)
            business_artifacts = assert_result(
                stage,
                business_task,
                state=state,
                expected_task_id=business_task_id,
                expect_answer=expect_answer,
            )
            if expect_answer:
                business_data = _json_data(business_artifacts[-1].get("parts"))
                _require(
                    stage,
                    business_data is not None
                    and isinstance(business_data.get("text"), str)
                    and bool(business_data["text"].strip()),
                    "携带非空业务 task_id 的完成产物应包含非空 text",
                )
            checks[stage] = {
                "task_id": business_task["id"],
                "business_task_id": business_task_id,
                "state": state,
                "artifacts": len(business_artifacts),
            }

            stage = "T04"
            question = build_channel_message(f"brain-send-{uuid.uuid4()}", args.question, user_id=args.user_id)
            sent = client.send(question, code=stage)
            artifacts = assert_result(stage, sent, state=state, expect_answer=expect_answer)
            checks[stage] = {"task_id": sent["id"], "state": state, "artifacts": len(artifacts)}

            stage = "T07"
            checks[stage] = check_idempotency(client, question, sent)
            stage = "T05"
            streamed = check_stream(
                client,
                build_channel_message(f"brain-stream-{uuid.uuid4()}", args.question, user_id=args.user_id),
                state=state,
                expect_answer=expect_answer,
            )
            streamed_task = streamed.pop("task")
            checks[stage] = {"task_id": streamed_task["id"], "state": state, **streamed}

            stage = "T06"
            stored = client.get_task(streamed_task["id"], code=stage)
            _require(stage, stored == streamed_task, "Get 与 SSE 的状态和完整产物不一致")
            checks[stage] = {"task_id": stored["id"], "state": _task_state(stored)}
            stage = "T09"
            checks[stage] = check_recovery(client, args)
            stage = "B01"
            continued = check_clarify(client, args)
            checks[stage] = continued
            stage = "B02"
            checks[stage] = check_scope(client, args)
            stage = "B03"
            checks[stage] = check_cancel(client, args, continued["task_id"])
    except CheckFailure as exc:
        _emit({"ok": False, "failed_check": exc.code, "error": str(exc), "checks": checks, "limits": LIMITS}, token)
        return 1
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        _emit({"ok": False, "failed_check": stage, "error": str(exc), "checks": checks, "limits": LIMITS}, token)
        return 1

    _emit({"ok": True, "base_url": args.base_url.rstrip("/"), "checks": checks, "limits": LIMITS}, token)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("A2A_BASE_URL", "http://127.0.0.1:8000"), help="A2A 服务基址，含部署路径前缀")
    parser.add_argument("--token", default=os.getenv("A2A_BEARER_TOKEN", ""), help="默认读取 A2A_BEARER_TOKEN")
    parser.add_argument("--question", default="什么是突发性泄漏？", help="主问题")
    parser.add_argument("--clarify-question", default="那台泵检修要注意什么？")
    parser.add_argument("--continue-question", default="机泵检修要注意什么？")
    parser.add_argument("--delegate-question", default="这边漏了，紧急停", help="观察超出问答范围时的状态和说明")
    parser.add_argument("--expect-status", default="completed", choices=sorted(STATE_FOR_STATUS), help="主问的预期结果")
    parser.add_argument("--require-llm-plan", action="store_true", help="旧版选项。新版通道无法核验规划来源")
    parser.add_argument("--timeout", type=float, default=180, help="HTTP 与 Get 恢复等待时限，单位为秒")
    parser.add_argument("--user-id", default="operator-001")
    args = parser.parse_args(argv)
    if args.require_llm_plan:
        parser.error("--require-llm-plan 需要内部规划诊断，channel.output/v1 不提供规划来源")
    return args


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
