"""从大脑侧通过 HTTP 验证安全经验知识智能体的 A2A 契约。"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any
from uuid import uuid4

import httpx

from app.a2a.client import A2AClient, worker_message

PATH_SCHEMA = "lng.local.task_path/v0"
PROGRESS_SCHEMA = "lng.local.task_progress/v0"
WORKER_SCHEMA = "lng.station.worker.output/v1"
WORKER_RESULT_STATUSES = {"completed", "need_clarify", "need_delegate", "failed"}
CLARIFY_QUESTION = "那台泵检修要注意什么？"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def artifact_data(artifacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        part["data"]
        for artifact in artifacts
        for part in artifact["parts"]
        if isinstance(part.get("data"), dict)
    ]


def check_state(task: dict[str, Any], state: str) -> None:
    require(bool(task.get("id") and task.get("contextId")), "响应缺少任务或会话标识")
    actual = task["status"]["state"]
    require(actual == state, f"预期 {state}，收到 {actual}")


def check_stream(client: A2AClient, question: str, *, expect_l2_plan: bool) -> dict[str, Any]:
    with client.open_stream(worker_message(str(uuid4()), question)) as response:
        response.raise_for_status()
        media_type = response.headers.get("content-type", "").split(";", 1)[0]
        require(media_type == "text/event-stream", "流式接口未返回 SSE")
        frames = list(client.iter_frames(response))

    require(len(frames) >= 3 and "task" in frames[0], "缺少初始任务帧")
    task = frames[0]["task"]
    check_state(task, "TASK_STATE_WORKING")
    task_id, context_id = task["id"], task["contextId"]
    require("statusUpdate" in frames[-1], "缺少最终状态帧")
    state = frames[-1]["statusUpdate"]["status"]["state"]
    require(state == "TASK_STATE_COMPLETED", f"流式问答结束于 {state}")
    for frame in frames[1:]:
        event = frame.get("artifactUpdate") or frame["statusUpdate"]
        require(event["taskId"] == task_id, "流式帧的 taskId 不一致")
        require(event["contextId"] == context_id, "流式帧的 contextId 不一致")

    artifacts = [frame["artifactUpdate"]["artifact"] for frame in frames if "artifactUpdate" in frame]
    payloads = artifact_data(artifacts)
    paths = [i for i, data in enumerate(payloads) if data["schema"] == PATH_SCHEMA]
    progress = [i for i, data in enumerate(payloads) if data["schema"] == PROGRESS_SCHEMA]
    workers = [
        i for i, data in enumerate(payloads)
        if data["schema"] == WORKER_SCHEMA and data["status"] in WORKER_RESULT_STATUSES
    ]
    plans = [
        i for i, data in enumerate(payloads)
        if data["schema"] == WORKER_SCHEMA and data["status"] == "task_path" and data["output"]["kind"] == "task_plan"
    ]
    require(bool(paths and progress) and len(workers) == 1, "需要路径、进度和唯一的工人结果")
    require(paths[0] < progress[0] < workers[0], "路径、进度、问答产物的顺序错误")
    require(not expect_l2_plan or bool(plans), "缺少 L2 计划产物")
    require(not plans or plans[0] < paths[0], "首份 L2 计划应早于规则路径")
    worker = payloads[workers[0]]
    output = worker["output"]
    require(
        worker["status"] == "completed" and output["answer_status"] == "answered",
        f"测试问句未获得知识答案，answer_status={output.get('answer_status')}",
    )
    citations = output["citations"]
    require(1 <= len(citations) <= 5, "引用数应在 1 到 5 条之间")
    leaf_ids = [citation["leaf_id"] for citation in citations]
    require(all(leaf_ids) and len(set(leaf_ids)) == len(leaf_ids), "引用叶子 ID 缺失或重复")
    require(all(citation.get("quote") and citation.get("locator") for citation in citations), "引用缺少原文或条款定位")

    stored = client.get_task(task_id).raise_for_status().json()
    check_state(stored, state)
    require(stored["id"] == task_id and stored["contextId"] == context_id, "查询返回了不同的任务或会话")
    require(stored["artifacts"] == artifacts, "查询结果与流式 Artifact 不一致")
    return {
        "task_id": task_id,
        "state": state,
        "frames": len(frames),
        "l2_plans": len(plans),
        "citation_count": len(citations),
    }


def clarification(client: A2AClient, message: dict[str, Any]) -> dict[str, Any]:
    task = client.send(message).raise_for_status().json()["task"]
    check_state(task, "TASK_STATE_INPUT_REQUIRED")
    worker = artifact_data(task["artifacts"])[-1]
    require(worker["schema"] == WORKER_SCHEMA and worker["status"] == "need_clarify", "澄清产物状态错误")
    options = worker["options"]
    require(bool(options) and all(option.get("id") and option.get("label") for option in options), "澄清选项缺少 ID 或名称")
    require(
        worker["output"]["paths_used"] == [] and worker["output"]["citations"] == [],
        "澄清结果应在检索前返回",
    )
    return task


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="大脑侧可访问的 A2A 接口基址，含部署路径前缀")
    parser.add_argument("--question", default="什么是突发性泄漏？", help="测试库中有可引用原文的问句")
    parser.add_argument("--expect-l2-plan", action="store_true", help="要求流式响应包含 L2 计划")
    parser.add_argument("--timeout", type=float, default=120, help="HTTP 读写超时，单位为秒")
    args = parser.parse_args()

    checks: dict[str, Any] = {}
    stage = "agent_card"
    try:
        with httpx.Client(
            base_url=args.base_url.rstrip("/"),
            timeout=args.timeout,
            trust_env=False,
        ) as http:
            with A2AClient(
                token=os.getenv("A2A_BEARER_TOKEN", ""),
                http=http,
                timeout=args.timeout,
            ) as client:
                card = client.agent_card().raise_for_status().json()
                require(
                    any(skill["id"] == "safety_experience_kb" for skill in card["skills"]),
                    "名片缺少安全经验知识问答技能",
                )
                require(card["capabilities"]["streaming"] is True, "名片未声明流式能力")
                supports_http = any(
                    item["protocolBinding"] == "HTTP+JSON" and item["protocolVersion"] == "1.0"
                    for item in card["supportedInterfaces"]
                )
                require(supports_http, "名片未声明 HTTP+JSON 1.0")
                checks[stage] = "ok"

                stage = "stream_and_get"
                checks[stage] = check_stream(client, args.question, expect_l2_plan=args.expect_l2_plan)

                stage = "clarify_and_replay"
                message = worker_message(str(uuid4()), CLARIFY_QUESTION)
                pending = clarification(client, message)
                replayed = client.send(message).raise_for_status().json()["task"]
                check_state(replayed, "TASK_STATE_INPUT_REQUIRED")
                require(
                    replayed["id"] == pending["id"] and replayed["contextId"] == pending["contextId"],
                    "相同 messageId 的重试返回了其他任务或会话",
                )
                require(replayed["artifacts"] == pending["artifacts"], "相同 messageId 的重试改变了已有产物")
                checks[stage] = {"task_id": pending["id"], "state": pending["status"]["state"]}

                stage = "continue_task"
                followup = worker_message(
                    str(uuid4()), "机泵检修要注意什么？", task_id=pending["id"], context_id=pending["contextId"]
                )
                continued = client.send(followup).raise_for_status().json()["task"]
                check_state(continued, "TASK_STATE_COMPLETED")
                require(
                    continued["id"] == pending["id"] and continued["contextId"] == pending["contextId"],
                    "澄清后的请求未继续原任务",
                )
                worker = artifact_data(continued["artifacts"])[-1]
                require(worker["schema"] == WORKER_SCHEMA and worker["status"] == "completed", "续跑未返回问答产物")
                checks[stage] = {"task_id": continued["id"], "state": continued["status"]["state"]}

                stage = "cancel_task"
                waiting = clarification(client, worker_message(str(uuid4()), CLARIFY_QUESTION))
                canceled = client.cancel(waiting["id"]).raise_for_status().json()
                check_state(canceled, "TASK_STATE_CANCELED")
                current = client.get_task(waiting["id"]).raise_for_status().json()
                require(current == canceled and current["id"] == waiting["id"], "查询未返回已取消的任务")
                checks[stage] = {"task_id": canceled["id"], "state": canceled["status"]["state"]}
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        print(json.dumps({"ok": False, "failed_check": stage, "error": str(exc), "checks": checks}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps({"ok": True, "checks": checks}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
