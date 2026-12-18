"""用仓库 A2A 客户端验证智能体的文字产物、澄清续跑和任务查询。"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any
from uuid import uuid4

import httpx

from app.a2a.client import A2AClient, channel_message
from app.a2a.models import Task

CLARIFY_QUESTION = "那台泵检修要注意什么？"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check_state(task: dict[str, Any], state: str) -> None:
    Task.model_validate(task)
    actual = task["status"]["state"]
    require(actual == state, f"预期 {state}，实际 {actual}")


def check_stream(client: A2AClient, question: str) -> dict[str, Any]:
    received = client.stream_task(channel_message(str(uuid4()), question))
    if received.recovery_error is not None:
        raise received.recovery_error
    task = received.task
    require(task is not None and not received.recovered, "探针需要收到完整的 SSE 回合")
    assert task is not None
    check_state(task, "TASK_STATE_INPUT_REQUIRED")
    artifacts = task["artifacts"]
    require(bool(artifacts), "成功的问答应返回文字产物")
    progress = [
        frame["statusUpdate"]["status"]["message"]["parts"][0]["data"]["content"]
        for frame in received.frames
        if "statusUpdate" in frame and frame["statusUpdate"]["status"]["state"] == "TASK_STATE_WORKING"
        and frame["statusUpdate"]["status"].get("message")
    ]
    require(any(text.strip() for text in progress), "SSE 缺少过程文字")
    sources = [
        line
        for artifact in artifacts
        for block in artifact["parts"][0]["data"]["blocks"]
        for line in block.get("citation", block["content"]).splitlines()
        if line.startswith("出处：《") and "》" in line
    ]
    require(bool(sources), "测试问句应返回至少一条出处")

    stored = client.get_task(task["id"], history_length=0).raise_for_status().json()
    require(stored == task, "Get 的 Task 状态或完整 Artifact 与 SSE 不一致")
    return {
        "task_id": task["id"],
        "state": task["status"]["state"],
        "frames": len(received.frames),
        "progress_messages": len(progress),
        "artifacts": len(artifacts),
        "source_lines": len(sources),
    }


def clarification(client: A2AClient, message: dict[str, Any]) -> dict[str, Any]:
    task = client.send(message).raise_for_status().json()["task"]
    check_state(task, "TASK_STATE_INPUT_REQUIRED")
    prompt = task["status"]["message"]
    require(prompt["role"] == "ROLE_AGENT" and bool(prompt["parts"][0]["data"]["text"].strip()), "澄清缺少文字追问")
    require(not task["artifacts"], "新建澄清任务应只给出状态消息")
    return task


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="A2A 服务基址，含部署路径前缀")
    parser.add_argument("--question", default="什么是突发性泄漏？", help="测试库中有可引用原文的问句")
    parser.add_argument("--expect-l2-plan", action="store_true", help="旧版选项。新版通道无法核验 L2 计划")
    parser.add_argument("--timeout", type=float, default=120, help="HTTP 读写超时，单位为秒")
    args = parser.parse_args(argv)
    if args.expect_l2_plan:
        parser.error("--expect-l2-plan 需要内部规划诊断，channel.output/v1 只返回文字产物")

    token = os.getenv("A2A_BEARER_TOKEN", "")
    checks: dict[str, Any] = {}
    stage = "agent_card"
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=args.timeout, trust_env=False) as http:
            client = A2AClient(token=token, http=http)
            card = client.agent_card().raise_for_status().json()
            require(
                any(skill["id"] == "safety_experience_kb" for skill in card["skills"]),
                "名片缺少安全经验知识问答技能",
            )
            require(card["capabilities"]["streaming"] is True, "名片未声明流式能力")
            require(
                any(item["protocolBinding"] == "HTTP+JSON" and item["protocolVersion"] == "1.0"
                    for item in card["supportedInterfaces"]),
                "名片未声明 HTTP+JSON 1.0",
            )
            require(
                all("application/json" in card[key] for key in ("defaultInputModes", "defaultOutputModes")),
                "名片未声明 JSON 输入和输出",
            )
            checks[stage] = "ok"

            stage = "stream_and_get"
            checks[stage] = check_stream(client, args.question)

            stage = "clarify_and_replay"
            message = channel_message(str(uuid4()), CLARIFY_QUESTION)
            pending = clarification(client, message)
            replayed = client.send(message).raise_for_status().json()["task"]
            require(replayed == pending, "相同 messageId 的重试改变了原 Task")
            checks[stage] = {"task_id": pending["id"], "state": pending["status"]["state"]}

            stage = "continue_task"
            followup = channel_message(
                str(uuid4()), "机泵检修要注意什么？", session_id=message["parts"][0]["data"]["session_id"],
                task_id=pending["id"], context_id=pending["contextId"]
            )
            received = client.stream_task(followup)
            if received.recovery_error is not None:
                raise received.recovery_error
            continued = received.task
            require(continued is not None, "续跑未返回 Task")
            assert continued is not None
            check_state(continued, "TASK_STATE_INPUT_REQUIRED")
            require(bool(continued["artifacts"]), "续跑缺少文字产物")
            current = client.get_task(pending["id"], history_length=0).raise_for_status().json()
            require(current == continued, "Get 未返回续跑后的原 Task")
            checks[stage] = {"task_id": continued["id"], "state": continued["status"]["state"]}

            stage = "cancel_task"
            waiting = clarification(client, channel_message(str(uuid4()), CLARIFY_QUESTION))
            canceled = client.cancel(waiting["id"]).raise_for_status().json()
            check_state(canceled, "TASK_STATE_CANCELED")
            current = client.get_task(waiting["id"], history_length=0).raise_for_status().json()
            require(current == canceled and current["id"] == waiting["id"], "查询未返回已取消的任务")
            checks[stage] = {"task_id": canceled["id"], "state": canceled["status"]["state"]}
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        error = str(exc)
        if token:
            error = error.replace(token, "[REDACTED]")
        print(json.dumps({"ok": False, "failed_check": stage, "error": error, "checks": checks}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps({"ok": True, "checks": checks}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
