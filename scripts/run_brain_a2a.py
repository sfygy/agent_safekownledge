"""模拟智慧大脑，通过真实 HTTP 验证安全经验知识智能体的 A2A 契约。

脚本只访问正在运行的 FastAPI 服务，不调用 ``answer_question``，也不使用
``app.a2a.client``。它检查名片、鉴权、版本、阻塞调用、SSE、任务查询、
幂等、L2 计划产物，以及澄清续跑、越界分流和错误状态。阻塞 Send 与 SSE
是两个任务，默认分别接受 ``llm`` 或 ``rule_fallback``，来源可以不同。
``--require-llm-plan`` 对两个任务分别要求 ``llm``。同一任务的 Get 与 SSE
产物仍须一致。

``task_plan`` 只说明规划器发布了计划。它不能证明 ``L2_EXECUTOR_ENABLED``
已经驱动执行。本脚本也不能代替智慧大脑节点 6 自己发起调用、节点 7 验收结果。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from typing import Any

import httpx


OUTPUT_SCHEMA = "lng.station.worker.output/v1"
PLAN_SCHEMA = "lng.local.task_plan/v1"
PATH_SCHEMA = "lng.local.task_path/v0"
PROGRESS_SCHEMA = "lng.local.task_progress/v0"
FINAL_STATUSES = {"completed", "failed", "need_clarify", "need_delegate"}
STATE_FOR_STATUS = {
    "completed": "TASK_STATE_COMPLETED",
    "need_delegate": "TASK_STATE_COMPLETED",
    "failed": "TASK_STATE_FAILED",
    "need_clarify": "TASK_STATE_INPUT_REQUIRED",
}
OPEN_STATES = {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"}
LIMITS = [
    "task_plan 只说明规划器发布了计划，不能证明 L2_EXECUTOR_ENABLED 已驱动执行。",
    "本脚本是独立客户端模拟，不能代替智慧大脑节点 6 发起调用和节点 7 验收结果。",
    "未强制耗尽 A2A_SEND_WAIT_SECONDS。若服务返回 HTTP 504，会按 DEADLINE_EXCEEDED 判定失败。",
]


class CheckFailure(RuntimeError):
    """One numbered check failed. The message is safe to print."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def build_worker_message(
    message_id: str,
    question: str,
    *,
    user_id: str,
    task_id: str | None = None,
    context_id: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """Brain-side ``lng.station.worker.input/v1`` message. No ``card_reply``."""

    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.worker.input/v1",
                    "trace_id": trace_id or f"brain-smoke-{uuid.uuid4()}",
                    "actor": {"user_id": user_id},
                    "contract": {"intent": "knowledge_qa"},
                    "step_input": {"mode": "answer", "question": question},
                },
            }
        ],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return message


def error_reason(response: httpx.Response) -> str | None:
    try:
        details = response.json().get("error", {}).get("details", [])
    except Exception:
        return None
    if not isinstance(details, list) or not details or not isinstance(details[0], dict):
        return None
    reason = details[0].get("reason")
    return reason if isinstance(reason, str) else None


def artifact_payloads(task: dict[str, Any]) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for artifact in task.get("artifacts") or []:
        if not isinstance(artifact, dict):
            continue
        for part in artifact.get("parts") or []:
            data = part.get("data") if isinstance(part, dict) else None
            if isinstance(data, dict):
                payloads.append(data)
    return payloads


def is_plan(data: dict[str, Any]) -> bool:
    output = data.get("output")
    return (
        data.get("schema") == OUTPUT_SCHEMA
        and data.get("status") == "task_path"
        and isinstance(output, dict)
        and output.get("kind") == "task_plan"
    )


def final_workers(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        data
        for data in payloads
        if data.get("schema") == OUTPUT_SCHEMA and data.get("status") in FINAL_STATUSES
    ]


def frame_kind(frame: dict[str, Any]) -> str:
    present = [name for name in ("task", "artifactUpdate", "statusUpdate") if name in frame]
    if len(present) != 1:
        raise CheckFailure("T05", "SSE 帧必须恰好包含 task、artifactUpdate、statusUpdate 之一")
    return present[0]


def frame_identity(frame: dict[str, Any]) -> tuple[str, str]:
    kind = frame_kind(frame)
    if kind == "task":
        task = frame["task"]
        return str(task.get("id") or ""), str(task.get("contextId") or "")
    event = frame["artifactUpdate"] if kind == "artifactUpdate" else frame["statusUpdate"]
    return str(event.get("taskId") or ""), str(event.get("contextId") or "")


def parse_sse(response: httpx.Response, token: str = "") -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    for line in response.iter_lines():
        if token and token in line:
            raise CheckFailure("T05", "响应包含了 Bearer Token")
        if not line or line.startswith(":"):
            continue
        if not line.startswith("data:"):
            continue
        raw = line.removeprefix("data:").strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CheckFailure("T05", "SSE data 不是 JSON") from exc
        if not isinstance(parsed, dict):
            raise CheckFailure("T05", "SSE data 不是对象")
        frames.append(parsed)
    return frames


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


def assert_progress(code: str, payloads: list[dict[str, Any]], final: dict[str, Any]) -> None:
    previous = -1
    for data in payloads:
        if data is final:
            break
        progress = data.get("progress")
        if not isinstance(progress, dict) or "percent" not in progress:
            continue
        percent = progress["percent"]
        if not isinstance(percent, int) or isinstance(percent, bool) or percent < 0 or percent > 99 or percent < previous:
            raise CheckFailure(code, f"过程进度必须在 0 到 99 且不回退，实际 {percent!r}")
        previous = percent
    final_progress = final.get("progress")
    percent = final_progress.get("percent") if isinstance(final_progress, dict) else None
    if final.get("status") == "failed":
        _require(code, isinstance(percent, int) and not isinstance(percent, bool) and percent < 100, "失败产物应保留低于 100 的进度")
        return
    _require(code, percent == 100, f"成功、澄清或越界产物的 progress.percent 应为 100，实际 {percent!r}")


def assert_order(code: str, payloads: list[dict[str, Any]]) -> dict[str, int]:
    plans = [index for index, data in enumerate(payloads) if is_plan(data)]
    paths = [index for index, data in enumerate(payloads) if data.get("schema") == PATH_SCHEMA]
    progress = [index for index, data in enumerate(payloads) if data.get("schema") == PROGRESS_SCHEMA]
    workers = [index for index, data in enumerate(payloads) if data in final_workers(payloads)]
    _require(code, len(workers) == 1, "需要恰好一条最终工人产物")
    _require(code, bool(paths), "缺少规则路径产物")
    _require(code, bool(progress), "缺少进度产物")
    _require(code, paths[0] < progress[0] < workers[0], "规则路径、进度、最终产物的顺序错误")
    if plans:
        _require(code, plans[0] < paths[0], "首份 L2 计划应早于规则路径")
    for data in (item for item in payloads if item.get("schema") == PROGRESS_SCHEMA):
        progress_body = data.get("progress")
        _require(
            code,
            isinstance(data.get("step_id"), str)
            and isinstance(data.get("state"), str)
            and isinstance(progress_body, dict)
            and "milestone" in progress_body
            and "percent" in progress_body,
            "进度产物缺少 step_id、state、milestone 或 percent",
        )
    return {"plans": len(plans), "paths": len(paths), "progress": len(progress)}


def assess_l2_plans(code: str, payloads: list[dict[str, Any]], *, require_llm_plan: bool) -> dict[str, Any]:
    plans = [data["output"] for data in payloads if is_plan(data)]
    _require(
        code,
        bool(plans),
        "没有观察到 status=task_path 且 output.kind=task_plan 的产物。请确认服务开启了 L2_PLANNER_ENABLED",
    )
    first = plans[0]
    source = first.get("plan_source")
    reason = first.get("fallback_reason")
    _require(code, first.get("schema") == PLAN_SCHEMA, "L2 计划的 output.schema 不是 lng.local.task_plan/v1")
    _require(code, source in {"llm", "rule_fallback"}, f"无法识别 plan_source={source!r}")
    steps = first.get("steps")
    _require(
        code,
        isinstance(steps, list)
        and bool(steps)
        and all(isinstance(step, dict) and step.get("step_id") and step.get("action") for step in steps),
        "L2 计划缺少可执行步骤",
    )
    if require_llm_plan and source != "llm":
        raise CheckFailure(
            code,
            f"首份计划是规则降级，fallback_reason={reason!r}。出现 task_plan 不等于 LLM 规划成功",
        )
    return {
        "plan_count": len(plans),
        "plan_source": source,
        "fallback_reason": reason,
        "executor_proven": False,
    }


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
    status: str,
    same_as: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    _require(code, bool(task.get("id") and task.get("contextId")), "响应缺少任务或会话标识")
    actual = _task_state(task)
    _require(code, actual == state, f"预期 {state}，实际 {actual}")
    if same_as is not None:
        _require(
            code,
            task["id"] == same_as["id"] and task["contextId"] == same_as["contextId"],
            "任务或会话标识与原任务不一致",
        )
    payloads = artifact_payloads(task)
    workers = final_workers(payloads)
    if same_as is None:
        _require(code, len(workers) == 1, f"新任务需要恰好一条最终工人产物，实际 {[item.get('status') for item in workers]}")
        scoped = payloads
    else:
        _require(code, bool(workers), "续跑后缺少最终工人产物")
        start = 0
        for index, data in enumerate(payloads):
            if data in workers[:-1]:
                start = index + 1
        scoped = payloads[start:]
    worker = workers[-1]
    _require(code, worker.get("status") == status, f"预期业务状态 {status}，实际 {worker.get('status')!r}")
    _require(code, isinstance(worker.get("speech"), str), "工人产物缺少 speech")
    _require(code, isinstance(worker.get("output"), dict), "工人产物缺少 output 对象")
    assert_progress(code, scoped, worker)
    return payloads, worker


class BrainClient:
    """HTTP+JSON and SSE only. This is not the in-repo A2A client."""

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

    def stream(self, message: dict[str, Any], *, code: str) -> list[dict[str, Any]]:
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
                return parse_sse(response, self.token)
        except CheckFailure:
            raise
        except httpx.TimeoutException as exc:
            raise CheckFailure(code, "请求超时，未在限定时间内收到响应") from exc
        except httpx.TransportError as exc:
            raise CheckFailure(code, f"无法连接智能体：{exc.__class__.__name__}") from exc

    def get_task(self, task_id: str, *, code: str) -> dict[str, Any]:
        response = self.request("GET", f"/tasks/{task_id}", code=code, headers=self.headers())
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
        return self.request("POST", f"/tasks/{task_id}:cancel", code=code, json={}, headers=self.headers())


def check_card(client: BrainClient) -> dict[str, Any]:
    response = client.request("GET", "/.well-known/agent-card.json", code="T01")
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


def check_invalid_argument(client: BrainClient, user_id_message: dict[str, Any]) -> dict[str, Any]:
    response = client.request(
        "POST",
        "/message:send",
        code="E01",
        json={"message": user_id_message},
        headers=client.headers(),
    )
    assert_error("E01", response, 400, "INVALID_ARGUMENT", client.token)
    return {"invalid_worker_input": 400}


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
            "message": build_worker_message(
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


def check_stream(client: BrainClient, message: dict[str, Any], *, state: str, status: str) -> dict[str, Any]:
    frames = client.stream(message, code="T05")
    _require("T05", len(frames) >= 3, "新任务的 SSE 至少应包含任务帧、产物帧和最终状态帧")
    kinds = [frame_kind(frame) for frame in frames]
    _require("T05", kinds[0] == "task" and kinds[-1] == "statusUpdate", "SSE 应以 task 开始、以 statusUpdate 结束")
    _require("T05", all(kind == "artifactUpdate" for kind in kinds[1:-1]), "中间帧应为 artifactUpdate")
    opening = frames[0]["task"]
    _require("T05", _task_state(opening) == "TASK_STATE_WORKING", "新任务的首帧不是 TASK_STATE_WORKING")
    _require("T05", not opening.get("artifacts"), "新任务的首帧不应提前带上产物")
    task_id, context_id = frame_identity(frames[0])
    _require("T05", bool(task_id and context_id), "首帧缺少任务或会话标识")
    for frame in frames[1:]:
        frame_task, frame_context = frame_identity(frame)
        _require("T05", frame_task == task_id and frame_context == context_id, "流式帧的 taskId 或 contextId 不一致")
    final_state = frames[-1]["statusUpdate"]["status"]["state"]
    _require("T05", final_state == state, f"流式结束状态预期 {state}，实际 {final_state}")
    payloads = []
    for frame in frames:
        if "artifactUpdate" not in frame:
            continue
        payloads.extend(artifact_payloads({"artifacts": [frame["artifactUpdate"]["artifact"]]}))
    counts = assert_order("T05", payloads)
    _workers = final_workers(payloads)
    _require("T05", _workers[-1].get("status") == status, f"流式最终业务状态预期 {status}，实际 {_workers[-1].get('status')!r}")
    assert_progress("T05", payloads, _workers[-1])
    return {"task_id": task_id, "context_id": context_id, "state": final_state, "frames": len(frames), "payloads": payloads, **counts}


def check_idempotency(client: BrainClient, message: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    replayed = client.send(message, code="T07")
    _require(
        "T07",
        replayed["id"] == original["id"] and replayed["contextId"] == original["contextId"],
        "相同 messageId 创建了另一个任务或会话",
    )
    _require(
        "T07",
        artifact_payloads(replayed) == artifact_payloads(original),
        "相同 messageId 的重放改变了已有产物",
    )
    frames = client.stream(message, code="T07")
    _require("T07", len(frames) == 1 and "task" in frames[0], "相同 messageId 的流式重放应只返回一帧任务快照")
    snapshot = frames[0]["task"]
    _require("T07", snapshot["id"] == original["id"] and _task_state(snapshot) == _task_state(original), "流式重放没有回到原任务")
    return {"task_id": original["id"], "stream_frames": 1}


def check_clarify(client: BrainClient, args: argparse.Namespace) -> dict[str, Any]:
    message = build_worker_message(f"brain-clarify-{uuid.uuid4()}", args.clarify_question, user_id=args.user_id)
    task = client.send(message, code="B01")
    payloads, worker = assert_result(
        "B01",
        task,
        state="TASK_STATE_INPUT_REQUIRED",
        status="need_clarify",
    )
    options = worker.get("options")
    _require(
        "B01",
        isinstance(options, list) and all(isinstance(item, dict) and item.get("id") and item.get("label") for item in options),
        "澄清选项缺少 id 或 label",
    )
    if "泵" in args.clarify_question:
        _require("B01", any(item.get("id") == "equipment-type:pump" for item in options), "泵类澄清未返回 equipment-type:pump")
    output = worker["output"]
    _require("B01", output.get("paths_used") == [] and output.get("citations") == [], "澄清应发生在检索之前")
    path = next(data for data in payloads if data.get("schema") == PATH_SCHEMA)
    _require("B01", path.get("route") == "clarify", f"澄清路径应为 clarify，实际 {path.get('route')!r}")
    mismatched = build_worker_message(
        f"brain-mismatch-{uuid.uuid4()}",
        args.continue_question,
        user_id=args.user_id,
        task_id=task["id"],
        context_id="not-the-a2a-context",
    )
    rejected = client.request("POST", "/message:send", code="B01", json={"message": mismatched}, headers=client.headers())
    assert_error("B01", rejected, 400, "INVALID_ARGUMENT", client.token)
    unchanged = client.get_task(task["id"], code="B01")
    _require("B01", _task_state(unchanged) == "TASK_STATE_INPUT_REQUIRED", "错误 contextId 改变了等待澄清的任务")
    followup = build_worker_message(
        f"brain-continue-{uuid.uuid4()}",
        args.continue_question,
        user_id=args.user_id,
        task_id=task["id"],
        context_id=task["contextId"],
    )
    continued = client.send(followup, code="B01")
    assert_result("B01", continued, state="TASK_STATE_COMPLETED", status="completed", same_as=task)
    return {"task_id": task["id"], "continued_state": "TASK_STATE_COMPLETED"}


def check_delegate(client: BrainClient, args: argparse.Namespace) -> dict[str, Any]:
    message = build_worker_message(f"brain-delegate-{uuid.uuid4()}", args.delegate_question, user_id=args.user_id)
    accepted = client.send(message, code="B02", return_immediately=True)
    _require("B02", bool(accepted.get("id")), "returnImmediately 没有返回任务标识")
    task = client.wait_until_settled(accepted["id"], code="B02", timeout=args.timeout)
    payloads, worker = assert_result("B02", task, state="TASK_STATE_COMPLETED", status="need_delegate", same_as=accepted)
    output = worker["output"]
    _require("B02", output.get("answer_status") == "out_of_scope", "越界结果的 answer_status 应为 out_of_scope")
    _require("B02", worker.get("delegate_to") == "emergency", f"delegate_to 应为 emergency，实际 {worker.get('delegate_to')!r}")
    _require("B02", output.get("citations") == [], "越界结果不应带引用")
    path = next(data for data in payloads if data.get("schema") == PATH_SCHEMA)
    _require("B02", path.get("route") == "emergency", f"越界路径应为 emergency，实际 {path.get('route')!r}")
    return {"task_id": task["id"], "delegate_to": worker.get("delegate_to")}


def check_cancel(client: BrainClient, args: argparse.Namespace, completed_task_id: str) -> dict[str, Any]:
    waiting = client.send(
        build_worker_message(f"brain-cancel-{uuid.uuid4()}", args.clarify_question, user_id=args.user_id),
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
    blocked = client.cancel(completed_task_id, code="B03")
    assert_error("B03", blocked, 400, "TASK_NOT_CANCELABLE", client.token)
    return {"canceled_task_id": waiting["id"], "completed_cancel": 400}


def _knowledge_expectation(args: argparse.Namespace) -> tuple[str, str]:
    state = STATE_FOR_STATUS[args.expect_status]
    return state, args.expect_status


def _emit(payload: dict[str, Any], token: str) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(_redact(text, token))


def run(args: argparse.Namespace) -> int:
    checks: dict[str, Any] = {}
    stage = "connect"
    token = args.token
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=args.timeout, trust_env=False, follow_redirects=False) as http:
            client = BrainClient(http, token)
            stage = "T01"
            card = check_card(client)
            checks["T01"] = card
            stage = "T02"
            checks["T02"] = check_auth(client, auth_required=bool(card["auth_required"]))
            stage = "T03"
            checks["T03"] = check_version(client)
            stage = "E01"
            invalid = build_worker_message(f"brain-invalid-{uuid.uuid4()}", args.question, user_id=args.user_id)
            invalid["parts"][0]["data"]["actor"] = {}
            checks["E01"] = check_invalid_argument(client, invalid)
            stage = "E03"
            checks["E03"] = check_content_type(client)
            stage = "E02"
            checks["E02"] = check_missing_task(client)

            state, status = _knowledge_expectation(args)
            stage = "T04"
            question = build_worker_message(f"brain-send-{uuid.uuid4()}", args.question, user_id=args.user_id)
            sent = client.send(question, code="T04")
            sent_payloads, sent_worker = assert_result("T04", sent, state=state, status=status)
            if status == "completed":
                path = next(data for data in sent_payloads if data.get("schema") == PATH_SCHEMA)
                _require("T04", path.get("route") == "knowledge", f"知识问答路径应为 knowledge，实际 {path.get('route')!r}")
                citations = sent_worker["output"].get("citations")
                _require("T04", isinstance(citations, list), "完成结果的 citations 应为数组")
                for citation in citations:
                    _require(
                        "T04",
                        isinstance(citation, dict) and citation.get("leaf_id") and citation.get("quote") and citation.get("locator"),
                        "引用缺少 leaf_id、quote 或 locator",
                    )
            checks["T04"] = {
                "task_id": sent["id"],
                "state": state,
                "status": status,
                "answer_status": sent_worker["output"].get("answer_status"),
            }

            stage = "T07"
            checks["T07"] = check_idempotency(client, question, sent)

            stage = "T05"
            streamed = check_stream(
                client,
                build_worker_message(f"brain-stream-{uuid.uuid4()}", args.question, user_id=args.user_id),
                state=state,
                status=status,
            )
            stream_payloads = streamed.pop("payloads")
            checks["T05"] = streamed

            stage = "T06"
            stored = client.get_task(streamed["task_id"], code="T06")
            _require(
                "T06",
                stored["id"] == streamed["task_id"]
                and stored["contextId"] == streamed["context_id"]
                and _task_state(stored) == streamed["state"]
                and artifact_payloads(stored) == stream_payloads,
                "查询结果与 SSE 产物不一致",
            )
            checks["T06"] = {"task_id": stored["id"], "state": _task_state(stored)}

            stage = "T08"
            if status in {"need_clarify", "need_delegate"}:
                _require("T08", not args.require_llm_plan, "澄清和越界路由不发布 L2 计划，不能同时要求 --require-llm-plan")
                checks["T08"] = {"applicable": False, "reason": "该业务路由不发布 L2 计划"}
            else:
                send_plan = assess_l2_plans("T08", sent_payloads, require_llm_plan=args.require_llm_plan)
                stream_plan = assess_l2_plans("T08", stream_payloads, require_llm_plan=args.require_llm_plan)
                checks["T08"] = {"send": send_plan, "stream": stream_plan}

            stage = "B01"
            continued = check_clarify(client, args)
            checks["B01"] = continued
            stage = "B02"
            checks["B02"] = check_delegate(client, args)
            stage = "B03"
            checks["B03"] = check_cancel(client, args, continued["task_id"])
    except CheckFailure as exc:
        _emit({"ok": False, "failed_check": exc.code, "error": str(exc), "checks": checks, "limits": LIMITS}, token)
        return 1
    except Exception as exc:
        _emit(
            {
                "ok": False,
                "failed_check": stage,
                "error": _redact(f"{exc.__class__.__name__}: {exc}", token),
                "checks": checks,
                "limits": LIMITS,
            },
            token,
        )
        return 1

    _emit({"ok": True, "base_url": args.base_url.rstrip("/"), "checks": checks, "limits": LIMITS}, token)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="模拟智慧大脑，通过 HTTP 验证 A2A 接口契约和任务生命周期。")
    parser.add_argument("--base-url", default=os.getenv("A2A_BASE_URL", "http://127.0.0.1:8000"), help="正在运行的 A2A 服务基址，含部署路径前缀")
    parser.add_argument("--token", default=os.getenv("A2A_BEARER_TOKEN", ""), help="默认读取 A2A_BEARER_TOKEN。名片声明 Bearer 时必填")
    parser.add_argument("--question", default="什么是突发性泄漏？", help="主问题。--expect-status 描述它的业务状态")
    parser.add_argument("--clarify-question", default="那台泵检修要注意什么？")
    parser.add_argument("--continue-question", default="机泵检修要注意什么？")
    parser.add_argument("--delegate-question", default="这边漏了，紧急停")
    parser.add_argument(
        "--expect-status",
        default="completed",
        choices=sorted(FINAL_STATUSES),
        help="主问题的预期业务状态。completed 或 failed 时分别检查阻塞 Send 与 SSE 的首份 L2 计划",
    )
    parser.add_argument(
        "--require-llm-plan",
        action="store_true",
        help="阻塞 Send 与 SSE 的首份计划都必须是 plan_source=llm，任一规则降级判失败",
    )
    parser.add_argument("--timeout", type=float, default=180, help="单次 HTTP 超时，单位为秒")
    parser.add_argument("--user-id", default="operator-001")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
