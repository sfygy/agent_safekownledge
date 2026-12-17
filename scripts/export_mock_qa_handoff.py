"""Export the offline mock QA dataset as a self-contained handoff bundle.

The bundle contains machine-readable JSON/JSONL, a review Excel workbook, a
Markdown summary, a copy of ``app/configs/mock_qa.yaml`` and A2A HTTP sample
requests/responses captured from the real FastAPI router with a disposable
SQLite task store. No database, model or network call is involved.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Importing app.main opens the task store during collection; this exporter
# never imports it, but the setting keeps any transitive import offline too.
os.environ.setdefault("A2A_STORE_BACKEND", "sqlite")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import Workbook  # noqa: E402
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side  # noqa: E402

from app.a2a.router import mount_a2a  # noqa: E402
from app.a2a.service_types import DELEGATE_TEXT  # noqa: E402
from app.a2a.store import SqliteTaskStore  # noqa: E402
from app.config import Settings  # noqa: E402
from app.query.mock_qa import DemoCase, MockQA, load_mock_qa  # noqa: E402

SCHEMA = "mock_qa_handoff/v1"
SOURCE_CONFIG = Path("app/configs/mock_qa.yaml")
SOURCE_YAML = ROOT / SOURCE_CONFIG
TEST_SPEC = ROOT / "tests" / "test_mock_qa.py"

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(bold=True, color="FFFFFF")
ALT_FILL = PatternFill("solid", fgColor="F2F6FA")
TITLE_FILL = PatternFill("solid", fgColor="DDEBF7")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(wrap_text=True, vertical="center", horizontal="center")


def _case_payload(index: int, case: DemoCase) -> dict[str, Any]:
    first = case.first_turn()
    done = case.completed()
    citation = done["output"]["citations"][0]
    needs_clarify = first["output"]["answer_status"] == "need_clarify"
    return {
        "index": index,
        "case_id": case.case_id,
        "chunk_id": case.chunk_id,
        "opening": case.opening,
        "opening_pattern": case.opening_pattern.pattern,
        "clarification": case.clarification,
        "followup_topic": case.followup_topic.pattern,
        "question": case.question,
        "expected": {
            "first_turn": {
                "kind": "clarify" if needs_clarify else "delegate",
                "worker_status": first["status"],
                "answer_status": first["output"]["answer_status"],
                "a2a_task_state": "TASK_STATE_INPUT_REQUIRED",
                "a2a_worker_status": "need_clarify" if needs_clarify else "need_delegate",
                "speech": first["speech"],
                "cards": first["cards"],
            },
            "completed": {
                "worker_status": done["status"],
                "answer_status": done["output"]["answer_status"],
                "a2a_task_state": "TASK_STATE_INPUT_REQUIRED",
                "speech": done["speech"],
                "output": done["output"],
            },
        },
        "citation": citation,
        "leaf": case.leaf.model_dump(),
    }


def _short_locator(citation: dict[str, Any]) -> str:
    """Clause locator as rendered in the speech source line."""

    return citation["locator"].removeprefix(citation["doc_name"] + "·")


def _miss_payload(qa: MockQA) -> dict[str, Any]:
    speech = qa.miss_message
    if qa.list_questions:
        speech += "\n" + "\n".join(case.question for case in qa.cases)
    actual = qa.answer("今天天气怎么样？", None)
    if actual["speech"] != speech or actual["output"]["answer_status"] != "not_found":
        raise RuntimeError("未匹配问题的期望话术与 MockQA.answer 实际行为不一致")
    return {
        "worker_status": actual["status"],
        "answer_status": actual["output"]["answer_status"],
        "a2a_task_state": "TASK_STATE_INPUT_REQUIRED",
        "speech": speech,
        "lists_all_questions": qa.list_questions,
        "example_unmatched_question": "今天天气怎么样？",
    }


def _load_regression_variants() -> tuple[list[tuple], list[tuple]]:
    """Read APPROVED and DIALOGUES literals from tests/test_mock_qa.py."""

    tree = ast.parse(TEST_SPEC.read_text(encoding="utf-8"))
    found: dict[str, list[tuple]] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in {"APPROVED", "DIALOGUES"}:
                found[target.id] = ast.literal_eval(node.value)
    return found.get("APPROVED", []), found.get("DIALOGUES", [])


def _sample_settings() -> Settings:
    return Settings(
        app_name="lng-safety-kb",
        app_env="local",
        llm_base_url="",
        llm_model="",
        llm_api_key="",
        bge_model_path=".",
        opengauss_url="",
        milvus_uri="",
        milvus_token="",
        a2a_public_url="http://127.0.0.1:8000",
        a2a_sqlite_path="data/a2a_tasks.sqlite",
        a2a_bearer_token="",
        a2a_send_wait_seconds=90,
    )


def _message_payload(
    message_id: str,
    question: str,
    *,
    task_id: str | None = None,
    context_id: str | None = None,
    business_task_id: str | None = None,
    session_id: str = "mock-session-001",
    user_id: str = "mock-user-001",
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "messageId": message_id,
        "role": "ROLE_USER",
        "parts": [
            {
                "mediaType": "application/json",
                "data": {
                    "schema": "lng.station.channel.input/v1",
                    "session_id": session_id,
                    "task_id": business_task_id,
                    "user_id": user_id,
                    "text": question,
                },
            }
        ],
    }
    if task_id is not None:
        message["taskId"] = task_id
    if context_id is not None:
        message["contextId"] = context_id
    return {"message": message}


def _parse_sse(text: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith("data: "):
            frames.append(json.loads(line.removeprefix("data: ")))
    return frames


def _stream_call(
    client: TestClient,
    payload: dict[str, Any],
    *,
    sse_dir: Path,
    sse_name: str,
) -> dict[str, Any]:
    headers = {"A2A-Version": "1.0", "Content-Type": "application/json"}
    response = client.post("/message:stream", json=payload, headers=headers)
    if response.status_code != 200:
        raise RuntimeError(f"/message:stream 返回 {response.status_code}: {response.text[:300]}")
    frames = _parse_sse(response.text)
    sse_file = sse_dir / f"{sse_name}.sse"
    sse_file.parent.mkdir(parents=True, exist_ok=True)
    with sse_file.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(response.text)
    return {
        "request": {
            "method": "POST",
            "path": "/message:stream",
            "headers": headers,
            "body": payload,
        },
        "response": {
            "status_code": response.status_code,
            "content_type": response.headers.get("content-type", ""),
            "frames": frames,
            "raw_sse_file": sse_file.relative_to(sse_dir.parent).as_posix(),
        },
    }


def _send_call(client: TestClient, payload: dict[str, Any]) -> dict[str, Any]:
    headers = {"A2A-Version": "1.0", "Content-Type": "application/json"}
    response = client.post("/message:send", json=payload, headers=headers)
    if response.status_code != 200:
        raise RuntimeError(f"/message:send 返回 {response.status_code}: {response.text[:300]}")
    return {
        "request": {
            "method": "POST",
            "path": "/message:send",
            "headers": headers,
            "body": payload,
        },
        "response": {
            "status_code": response.status_code,
            "content_type": response.headers.get("content-type", ""),
            "body": response.json(),
        },
    }


def _last_status(frames: list[dict[str, Any]]) -> dict[str, Any]:
    for frame in reversed(frames):
        if "statusUpdate" in frame:
            return frame["statusUpdate"]["status"]
    task = frames[0].get("task")
    if task:
        return task["status"]
    raise RuntimeError("响应帧中没有任务状态")


def _artifact_payload(frames: list[dict[str, Any]]) -> dict[str, Any]:
    for frame in reversed(frames):
        if "artifactUpdate" in frame:
            parts = frame["artifactUpdate"]["artifact"]["parts"]
            return parts[0]["data"]
    raise RuntimeError("响应帧中没有 artifactUpdate")


def _capture_samples(
    qa: MockQA,
    approved: list[tuple],
    out_dir: Path,
) -> dict[str, Any]:
    sse_dir = out_dir / "sse_samples"
    cases = qa.cases

    def with_client(callback):
        config = qa.model_copy(deep=True)
        config.enabled = True
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteTaskStore(Path(tmp) / "tasks.sqlite")
            application = FastAPI()
            mount_a2a(application, _sample_settings(), store=store)
            try:
                from unittest.mock import patch

                with patch("app.query.orchestrator.load_mock_qa", lambda: config):
                    with TestClient(application) as client:
                        return callback(client)
            finally:
                store.close()

    scenarios: dict[str, Any] = {}

    def capture_two_turn_stream(
        name: str,
        case: DemoCase,
        followup: str,
        *,
        business_id: str,
    ) -> None:
        def run(client: TestClient) -> None:
            first = _stream_call(
                client,
                _message_payload(
                    f"{name}-1",
                    case.opening,
                    business_task_id=business_id,
                ),
                sse_dir=sse_dir,
                sse_name=f"{name}_turn1",
            )
            frames1 = first["response"]["frames"]
            status1 = _last_status(frames1)
            if status1["state"] != "TASK_STATE_INPUT_REQUIRED":
                raise RuntimeError(f"{name} 首轮期望 INPUT_REQUIRED，实际 {status1['state']}")
            task = frames1[0]["task"]
            second = _stream_call(
                client,
                _message_payload(
                    f"{name}-2",
                    followup,
                    task_id=task["id"],
                    context_id=task["contextId"],
                    business_task_id=business_id,
                ),
                sse_dir=sse_dir,
                sse_name=f"{name}_turn2",
            )
            frames2 = second["response"]["frames"]
            status2 = _last_status(frames2)
            if status2["state"] != "TASK_STATE_INPUT_REQUIRED":
                raise RuntimeError(f"{name} 续跑期望 INPUT_REQUIRED，实际 {status2['state']}")
            artifact = _artifact_payload(frames2)
            if case.leaf.text not in artifact["text"]:
                raise RuntimeError(f"{name} 最终产物未包含期望原文")
            scenarios[name] = {
                "transport": "stream",
                "description": f"首轮：{case.opening}；追问：{followup}",
                "turns": [
                    {
                        "turn": 1,
                        "expected_task_state": status1["state"],
                        "expected_speech": case.first_turn()["speech"],
                        **first,
                    },
                    {
                        "turn": 2,
                        "expected_task_state": status2["state"],
                        "expected_answer_status": case.completed()["output"]["answer_status"],
                        **second,
                    },
                ],
            }

        with_client(run)

    clarify_case = cases[0]
    clarify_followup = approved[0][1] if approved else clarify_case.question
    capture_two_turn_stream(
        "clarify_then_answer",
        clarify_case,
        clarify_followup,
        business_id="mock-business-clarify-001",
    )

    delegate_case = cases[3]
    delegate_followup = approved[3][1] if len(approved) > 3 else delegate_case.question
    capture_two_turn_stream(
        "delegate_then_answer",
        delegate_case,
        delegate_followup,
        business_id="mock-business-delegate-004",
    )

    def capture_single_stream(name: str, question: str, *, expect_completed: bool) -> None:
        def run(client: TestClient) -> None:
            call = _stream_call(
                client,
                _message_payload(
                    f"{name}-1",
                    question,
                    business_task_id=f"mock-business-{name}",
                ),
                sse_dir=sse_dir,
                sse_name=f"{name}_turn1",
            )
            frames = call["response"]["frames"]
            status = _last_status(frames)
            expected_state = "TASK_STATE_INPUT_REQUIRED"
            if status["state"] != expected_state:
                raise RuntimeError(f"{name} 期望 INPUT_REQUIRED，实际 {status['state']}")
            artifact = _artifact_payload(frames)
            scenarios[name] = {
                "transport": "stream",
                "description": f"单轮：{question}",
                "turns": [
                    {
                        "turn": 1,
                        "expected_task_state": expected_state,
                        "expected_answer_status": "answered" if expect_completed else "not_found",
                        **call,
                    }
                ],
                "artifact_text": artifact["text"],
            }

        with_client(run)

    direct_case = cases[2]
    capture_single_stream("direct_answer", direct_case.question, expect_completed=True)
    capture_single_stream("miss", "今天天气怎么样？", expect_completed=False)

    def capture_send(name: str, question: str) -> None:
        def run(client: TestClient) -> None:
            call = _send_call(
                client,
                _message_payload(
                    f"{name}-1",
                    question,
                    business_task_id=f"mock-business-{name}",
                ),
            )
            task = call["response"]["body"]["task"]
            if task["status"]["state"] != "TASK_STATE_INPUT_REQUIRED":
                raise RuntimeError(f"{name} 期望 INPUT_REQUIRED，实际 {task['status']['state']}")
            scenarios[name] = {
                "transport": "send",
                "description": f"单轮非流式：{question}",
                "turns": [
                    {
                        "turn": 1,
                        "expected_task_state": "TASK_STATE_INPUT_REQUIRED",
                        **call,
                    }
                ],
            }

        with_client(run)

    capture_send("direct_answer_send", direct_case.question)
    capture_send("miss_send", "今天天气怎么样？")

    return {
        "schema": "mock_qa_handoff_a2a_samples/v1",
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "description": (
            "使用真实 A2A 路由（mount_a2a + SQLite 临时任务库）与 mock QA 配置离线抓取。"
            " taskId/contextId/artifactId/messageId 为抓取样例，重放时以实际返回为准。"
        ),
        "note_business_task_id": "message.parts[0].data.task_id 是业务任务号，与顶层 message.taskId 不同。",
        "scenarios": scenarios,
    }


def _style_sheet(ws, widths: list[int], header_row: int = 1) -> None:
    for index, width in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = width
    for cell in ws[header_row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER
    ws.row_dimensions[header_row].height = 30
    ws.freeze_panes = f"A{header_row + 1}"
    ws.auto_filter.ref = ws.dimensions


def _write_table(
    ws,
    headers: list[str],
    rows: list[list[Any]],
    widths: list[int],
    *,
    row_height: int = 72,
) -> None:
    ws.append(headers)
    for row in rows:
        ws.append(["" if value is None else value for value in row])
    for row_index in range(2, len(rows) + 2):
        for cell in ws[row_index]:
            cell.alignment = WRAP
            cell.border = BORDER
            if row_index % 2 == 0:
                cell.fill = ALT_FILL
        ws.row_dimensions[row_index].height = row_height
    _style_sheet(ws, widths)


def _write_notes_sheet(ws, qa: MockQA, cases: list[dict[str, Any]], miss: dict[str, Any], generated: str) -> None:
    ws.merge_cells("A1:B1")
    ws["A1"] = "Mock QA 联调数据说明"
    ws["A1"].fill = HEADER_FILL
    ws["A1"].font = Font(bold=True, size=14, color="FFFFFF")
    ws["A1"].alignment = CENTER
    ws.row_dimensions[1].height = 28
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 110

    clarify_count = sum(1 for item in cases if item["expected"]["first_turn"]["kind"] == "clarify")
    delegate_count = len(cases) - clarify_count
    rows: list[tuple[str, str]] = [
        ("生成时间", generated),
        ("数据来源", f"{SOURCE_CONFIG.as_posix()}（配置副本见 bundle 根目录 mock_qa.yaml）"),
        ("用例数量", f"{len(cases)} 条（首轮澄清 {clarify_count} 条，首轮转交/范围外 {delegate_count} 条）"),
        ("离线运行", "mock_qa.yaml 中 enabled: true 时，app/query/orchestrator.py 的 answer_question 在进入检索/模型前直接返回 mock 结果，不需要 openGauss、Milvus 或 LLM。"),
        ("离线启动", "仅需把任务库切到本地 SQLite：$env:A2A_STORE_BACKEND='sqlite'; .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"),
        ("命中规则 1", "规范化后的问句与某条 case.question 完全一致：直接返回 answered 结果及引用（无需首轮追问）。"),
        ("命中规则 2", "上一轮问句匹配某条 case.opening（完全相同或 opening_pattern 全匹配），且本轮追问命中 followup_topic 正则：返回该条 answered 结果。"),
        ("命中规则 3", "本轮问句匹配 case.opening（完全相同或 opening_pattern 全匹配）：返回首轮结果（澄清话术或范围外固定播报）。"),
        ("命中规则 4", "均未命中：返回 miss_message；list_questions 为 true 时追加全部 case.question。"),
        ("规范化规则", "去除空白与中英文标点并 casefold，再去掉句首的 请问/麻烦/请/帮我/给我/我想了解/我想问/我想/了解一下/问一下。"),
        ("A2A 首轮澄清", "worker status=need_clarify，answer_status=need_clarify；A2A 任务状态 TASK_STATE_INPUT_REQUIRED，status.message 为 clarification 纯文本。"),
        ("A2A 首轮转交", f"worker status=completed，answer_status=out_of_scope；A2A 任务状态 TASK_STATE_INPUT_REQUIRED，话术为固定文本「{DELEGATE_TEXT}」，不返回 artifact。"),
        ("A2A 回答成功", "A2A 任务状态 TASK_STATE_INPUT_REQUIRED（保持可续跑），本轮新增 artifact 的 data 为 lng.station.channel.output/v1，包含 schema/task_id/text/blocks。有结论时首块 text 为简述，各条 quote 分别提供原文 content 和出处 citation。"),
        ("引用定位", "worker output.citations[].locator 含标准名前缀（doc_name·条款号）；speech 的“出处”行使用去掉标准名前缀后的短定位。"),
        ("A2A 未匹配", f"任务状态 TASK_STATE_INPUT_REQUIRED（保持可续跑），answer_status=not_found，正文：{miss['speech']!r}"),
        ("追问续跑", "复用首轮返回的 taskId 与 contextId，换新的 messageId；流式 /message:stream 可只带 taskId，非流式建议同时带 contextId。"),
        ("样例说明", "a2a_samples.json / sse_samples/ 为真实路由离线抓取；其中 UUID 与时间戳仅作示例，重放时以服务实际返回为准。"),
        ("文件清单", "README.md（使用说明）；mock_qa.yaml（配置副本）；mock_qa_cases.json / .jsonl（机器可读）；mock_qa_cases.md（对话摘录）；mock_qa_cases.xlsx（本工作簿）；a2a_samples.json + sse_samples/（A2A 请求/响应样例）"),
    ]
    for row_index, (label, value) in enumerate(rows, start=2):
        label_cell = ws.cell(row=row_index, column=1, value=label)
        value_cell = ws.cell(row=row_index, column=2, value=value)
        label_cell.font = Font(bold=True)
        label_cell.fill = TITLE_FILL
        label_cell.alignment = WRAP
        label_cell.border = BORDER
        value_cell.alignment = WRAP
        value_cell.border = BORDER
        ws.row_dimensions[row_index].height = 44 if len(value) < 80 else 64


def _write_workbook(
    path: Path,
    qa: MockQA,
    cases: list[dict[str, Any]],
    miss: dict[str, Any],
    approved: list[tuple],
    dialogues: list[tuple],
    samples: dict[str, Any],
    generated: str,
) -> None:
    workbook = Workbook()
    notes_ws = workbook.active
    notes_ws.title = "说明"
    _write_notes_sheet(notes_ws, qa, cases, miss, generated)

    overview = workbook.create_sheet("用例总览")
    overview_rows: list[list[Any]] = []
    for item in cases:
        first = item["expected"]["first_turn"]
        done = item["expected"]["completed"]
        citation = item["citation"]
        overview_rows.append(
            [
                item["index"],
                item["case_id"],
                item["chunk_id"],
                item["opening"],
                "澄清 (need_clarify)" if first["kind"] == "clarify" else "转交 (need_delegate)",
                first["speech"],
                item["followup_topic"],
                item["question"],
                done["answer_status"],
                citation["leaf_id"],
                citation["doc_name"],
                _short_locator(citation),
                citation["level"],
                citation["quote"],
                done["speech"],
            ]
        )
    _write_table(
        overview,
        [
            "序号",
            "case_id",
            "chunk_id",
            "首轮问法 (opening)",
            "首轮预期",
            "首轮话术 (clarification / DELEGATE_TEXT)",
            "追问主题正则 (followup_topic)",
            "完整问法 (question)",
            "回答状态",
            "引用 leaf_id",
            "标准名称 (doc_name)",
            "条款定位 (短定位)",
            "层级",
            "引用原文 (quote)",
            "完整回复 (speech)",
        ],
        overview_rows,
        [5, 26, 26, 32, 18, 32, 22, 36, 12, 34, 42, 16, 7, 64, 64],
        row_height=96,
    )

    citations = workbook.create_sheet("引用原文")
    citation_rows: list[list[Any]] = []
    for item in cases:
        leaf = item["leaf"]
        citation_rows.append(
            [
                item["index"],
                leaf["leaf_id"],
                item["case_id"],
                leaf["doc_name"],
                leaf["title_name"],
                leaf["locator"],
                _short_locator(item["citation"]),
                leaf["level"],
                leaf["text"],
            ]
        )
    _write_table(
        citations,
        [
            "序号",
            "leaf_id",
            "case_id",
            "doc_name",
            "title_name",
            "locator (配置/引用原文，含标准名)",
            "locator (出处展示，短定位)",
            "level",
            "text",
        ],
        citation_rows,
        [5, 34, 26, 42, 56, 56, 16, 8, 84],
        row_height=110,
    )

    variants = workbook.create_sheet("扩展问法-已回归")
    variant_rows: list[list[Any]] = []
    approved_by_leaf = {row[3]: row for row in approved if len(row) >= 5}
    dialogues_by_suffix = {row[2]: row for row in dialogues if len(row) >= 4}
    for item in cases:
        suffix = item["chunk_id"].rsplit("#", 1)[-1]
        approved_row = approved_by_leaf.get(item["citation"]["leaf_id"])
        dialogue_row = dialogues_by_suffix.get(suffix)
        variant_rows.append(
            [
                item["index"],
                item["citation"]["leaf_id"],
                approved_row[0] if approved_row else item["opening"],
                approved_row[1] if approved_row else item["question"],
                approved_row[2] if approved_row else item["expected"]["first_turn"]["answer_status"],
                dialogue_row[0] if dialogue_row else "",
                dialogue_row[1] if dialogue_row else "",
                approved_row[4] if approved_row else "",
            ]
        )
    _write_table(
        variants,
        [
            "序号",
            "leaf_id",
            "首轮问法 (opening)",
            "验收追问 (APPROVED)",
            "预期首轮状态",
            "口语化首轮 (DIALOGUES)",
            "口语化追问 (DIALOGUES)",
            "期望摘录",
        ],
        variant_rows,
        [5, 34, 40, 56, 18, 36, 44, 20],
        row_height=44,
    )

    sample_ws = workbook.create_sheet("A2A样例索引")
    sample_rows: list[list[Any]] = []
    for name, scenario in samples["scenarios"].items():
        for turn in scenario["turns"]:
            body = turn["request"]["body"]
            question = body["message"]["parts"][0]["data"]["text"]
            sample_rows.append(
                [
                    name,
                    scenario["transport"],
                    turn["turn"],
                    question,
                    turn["expected_task_state"],
                    turn.get("expected_answer_status", ""),
                    scenario["description"],
                ]
            )
    _write_table(
        sample_ws,
        [
            "样例名",
            "传输",
            "轮次",
            "请求 question",
            "期望任务状态",
            "期望 answer_status",
            "说明",
        ],
        sample_rows,
        [28, 10, 8, 44, 28, 20, 56],
        row_height=36,
    )
    workbook.save(path)


def _write_markdown_summary(path: Path, qa: MockQA, cases: list[dict[str, Any]], miss: dict[str, Any], generated: str) -> None:
    lines: list[str] = [
        "# Mock QA 数据摘录",
        "",
        f"- 生成时间：{generated}",
        f"- 数据来源：`{SOURCE_CONFIG.as_posix()}`（bundle 内 `mock_qa.yaml` 为配置副本）",
        f"- 用例数：{len(cases)}（首轮澄清 {sum(1 for c in cases if c['expected']['first_turn']['kind'] == 'clarify')} 条，首轮转交/范围外 {sum(1 for c in cases if c['expected']['first_turn']['kind'] == 'delegate')} 条）",
        f"- 未匹配话术：`{qa.miss_message}`，list_questions={str(qa.list_questions).lower()}",
        "",
        "## 用例总览",
        "",
        "| # | case_id | 首轮问法 | 首轮预期 | 完整问法 | 引用 leaf_id | 出处 |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in cases:
        first = item["expected"]["first_turn"]
        citation = item["citation"]
        lines.append(
            "| {idx} | `{cid}` | {opening} | {kind} | {question} | `{leaf}` | {doc} {loc} |".format(
                idx=item["index"],
                cid=item["case_id"],
                opening=item["opening"].replace("|", "\\|"),
                kind="澄清" if first["kind"] == "clarify" else "转交/范围外",
                question=item["question"].replace("|", "\\|"),
                leaf=citation["leaf_id"],
                doc=citation["doc_name"].replace("|", "\\|"),
                loc=_short_locator(citation),
            )
        )
    lines.extend(["", "## 对话详情", ""])
    for item in cases:
        first = item["expected"]["first_turn"]
        done = item["expected"]["completed"]
        leaf = item["leaf"]
        lines.extend(
            [
                f"### {item['index']}. {item['opening']}",
                "",
                f"- `case_id`: `{item['case_id']}`",
                f"- `chunk_id`: `{item['chunk_id']}`",
                f"- 首轮预期：{first['a2a_task_state']} / {first['a2a_worker_status']} / answer_status={first['answer_status']}",
                f"- 首轮话术：{first['speech']}",
                f"- 追问主题正则：`{item['followup_topic']}`",
                f"- 完整问法：{item['question']}",
                f"- 回答状态：{done['answer_status']}（{done['a2a_task_state']}）",
                "",
                "完整回复：",
                "",
                "```text",
                done["speech"],
                "```",
                "",
                "引用：",
                "",
                f"- `leaf_id`: `{leaf['leaf_id']}`",
                f"- 标准：{leaf['doc_name']}",
                f"- 标题：{leaf['title_name']}",
                f"- 定位：{leaf['locator']}",
                f"- 层级：{leaf['level']}",
                f"- 原文：",
                "",
                "```text",
                leaf["text"],
                "```",
                "",
            ]
        )
    lines.extend(
        [
            "## 未匹配问题的响应",
            "",
            f"- 任务状态：{miss['a2a_task_state']}",
            f"- answer_status：{miss['answer_status']}",
            f"- 示例问句：{miss['example_unmatched_question']}",
            "",
            "```text",
            miss["speech"],
            "```",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_readme(
    path: Path,
    qa: MockQA,
    cases: list[dict[str, Any]],
    miss: dict[str, Any],
    generated: str,
) -> None:
    lines: list[str] = [
        "# Mock QA 联调数据包",
        "",
        f"生成时间：{generated}",
        "",
        "这份数据包来自当前仓库的离线演示题库 `app/configs/mock_qa.yaml`，用于同事在没有 openGauss / Milvus / LLM 的环境下调试知识问答与 A2A 接口。",
        "",
        "## 一、包里有什么",
        "",
        "| 文件 | 用途 |",
        "|---|---|",
        "| `mock_qa_cases.xlsx` | Excel 工作簿：说明、用例总览、引用原文、已回归扩展问法、A2A 样例索引 |",
        "| `mock_qa_cases.json` | 完整结构化数据（含期望状态、完整回复、引用与叶子原文） |",
        "| `mock_qa_cases.jsonl` | 每行一条用例，便于脚本/评测直接读取 |",
        "| `mock_qa_cases.md` | 可直接阅读/转发的对话详情摘录 |",
        "| `mock_qa.yaml` | 配置副本，可放回 `app/configs/mock_qa.yaml` 使用 |",
        "| `a2a_samples.json` | 真实 A2A 路由离线抓取的请求/响应样例（stream 与 send） |",
        "| `sse_samples/*.sse` | 上述 stream 样例的原始 SSE 文本 |",
        "",
        f"## 二、{len(cases)} 条用例一览",
        "",
        "| # | 首轮问法 | 首轮预期 | 完整问法 | 引用 leaf_id | 出处 |",
        "|---|---|---|---|---|---|",
    ]
    for item in cases:
        first = item["expected"]["first_turn"]
        citation = item["citation"]
        kind = "澄清 (need_clarify)" if first["kind"] == "clarify" else "转交/范围外 (need_delegate)"
        lines.append(
            f"| {item['index']} | {item['opening']} | {kind} | {item['question']} | `{citation['leaf_id']}` | {citation['doc_name']} {_short_locator(citation)} |"
        )
    lines.extend(
        [
            "",
            "## 三、怎么用",
            "",
            "### 方式 A：启动服务做接口联调（推荐）",
            "",
            "1. 确认 `app/configs/mock_qa.yaml` 中 `enabled: true`（本包内 `mock_qa.yaml` 可直接覆盖，修改后需重启进程）。",
            "2. 仅需把任务库切到本地 SQLite 即可离线启动，不需要 openGauss、Milvus 或 LLM。PowerShell 示例（仓库根目录）：",
            "",
            "   ```powershell",
            "   $env:A2A_STORE_BACKEND = \"sqlite\"",
            "   $env:PYTHONUTF8 = \"1\"",
            "   .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000",
            "   ```",
            "",
            "   如果目标环境本来已配置 openGauss 任务库，可跳过 `A2A_STORE_BACKEND`。`enabled: true` 时 `app/query/orchestrator.py` 的 `answer_question` 会在进入检索/模型前直接返回 mock 结果。",
            "3. 打开 `GET /a2a` 工作台或直接按 `a2a_samples.json` 发 `POST /message:stream`（请求头 `A2A-Version: 1.0`、`Content-Type: application/json`）。",
            "4. 同会话 `session_id` 固定对应一个 `task.id` / `contextId`；每轮回答或追问都以 `TASK_STATE_INPUT_REQUIRED` 结束。续跑必须带原 `taskId`（并建议带 `contextId`），换一个新的 `messageId`；本轮已回答时返回新的 channel artifact，需要澄清/转交时没有新 artifact、只有 `status.message` 文本。",
            "",
            "### 方式 B：直接使用数据文件",
            "",
            "- 人工核对/评审：打开 `mock_qa_cases.xlsx` 或 `mock_qa_cases.md`。",
            "- 程序消费：读 `mock_qa_cases.json` / `mock_qa_cases.jsonl`，字段与 `MockQA.answer` 实际返回一致。",
            "- 前端/大脑联调 mock：参考 `a2a_samples.json` 中的请求体与 SSE 帧格式；`sse_samples/*.sse` 是原始文本。",
            "",
            "## 四、匹配规则（与代码一致）",
            "",
            "1. 规范化后的问句与某条 `case.question` 完全一致 → 直接 `answered`，返回引用（首轮也可直接问完整问法）。",
            "2. 上一轮问句匹配某条 `opening`（完全相同或 `opening_pattern` 全匹配），且本轮文字命中 `followup_topic` 正则 → 返回该条 `answered`。",
            "3. 本轮问句匹配 `opening` → 返回首轮结果：有 `clarification` 走 `need_clarify`，否则为 `out_of_scope`（A2A 侧映射成 `need_delegate` / `TASK_STATE_INPUT_REQUIRED`，话术为「" + DELEGATE_TEXT + "」）。",
            "4. 均未命中 → 返回未匹配话术（`list_questions: true` 时追加全部 `case.question`）。",
            "",
            "规范化：去掉空白与中英文标点并 `casefold`，再去掉句首的 请问/麻烦/请/帮我/给我/我想了解/我想问/我想/了解一下/问一下。",
            "",
            "## 五、状态映射",
            "",
            "| 场景 | worker status | answer_status | A2A 任务状态 |",
            "|---|---|---|---|",
            "| 首轮需澄清 | need_clarify | need_clarify | TASK_STATE_INPUT_REQUIRED（status.message 为澄清文字） |",
            "| 首轮转交/范围外 | completed | out_of_scope | TASK_STATE_INPUT_REQUIRED（status.message 为固定播报，无 artifact） |",
            "| 回答成功 | completed | answered | TASK_STATE_INPUT_REQUIRED（本轮新增 artifact 为 lng.station.channel.output/v1，含 text/blocks） |",
            "| 未匹配 | completed | not_found | TASK_STATE_INPUT_REQUIRED（本轮新增 artifact，正文含未匹配话术，可能列出全部问题） |",
            "",
            "未匹配示例：",
            "",
            "```text",
            miss["speech"],
            "```",
            "",
            "## 六、注意事项",
            "",
            "- `enabled: true` 时所有知识问句都会走 mock 分支，不会访问真实知识库；联调真实检索前请把 `enabled` 改回 `false`。",
            "- `a2a_samples.json` 中的 `taskId` / `contextId` / `artifactId` / `messageId` 为抓取样例（UUID），重放时请以服务实际返回为准；多轮请求必须复用同一任务返回的 ID。",
            "- A2A 公开的 channel artifact 只含 `schema`/`task_id`/`text`/`blocks`；完整引用在 worker 结果 `output.citations`（任务内部历史产物），`mock_qa_cases.json` 的 `expected.completed.output` 给出该结构。`citation.locator` 含标准名前缀，speech 出处行使用短定位。",
            "- A2A 任务完成或等待澄清时都不在公开响应里返回卡片选项；澄清/转交以 `status.message` 纯文本返回。",
            "- 长会话中任务 `artifacts` 会累计每轮回答；判断本轮是否已回答看 `status.message` 是否为空/新增 artifact，而不是只看 artifacts 是否非空。",
            "- `message.parts[0].data.task_id` 是业务任务号，与顶层 `message.taskId` 不是同一个字段。",
            "- 数据生成自当前 `app/configs/mock_qa.yaml`；若配置后续变化，可重新运行 `scripts/export_mock_qa_handoff.py` 生成。",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _zip_bundle(folder: Path, zip_path: Path) -> None:
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(folder.rglob("*")):
            if file_path.is_file():
                archive.write(file_path, file_path.relative_to(folder.parent).as_posix())


def main() -> int:
    parser = argparse.ArgumentParser(description="Export the mock QA handoff bundle")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "dist" / "mock_qa_handoff",
        help="输出目录（默认 dist/mock_qa_handoff）",
    )
    parser.add_argument("--no-zip", action="store_true", help="不生成同名 zip")
    args = parser.parse_args()
    out_dir: Path = args.out if args.out.is_absolute() else ROOT / args.out
    if out_dir.exists():
        # Only remove files inside the expected output folder.
        import shutil

        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    qa = load_mock_qa()
    generated = datetime.now().astimezone().isoformat(timespec="seconds")
    cases = [_case_payload(index, case) for index, case in enumerate(qa.cases, start=1)]
    miss = _miss_payload(qa)
    approved, dialogues = _load_regression_variants()

    document = {
        "schema": SCHEMA,
        "generated_at": generated,
        "source_config": SOURCE_CONFIG.as_posix(),
        "service": {"name": "lng-safety-kb", "version": "0.1.0"},
        "mock_mode": {
            "enabled_at_export": qa.enabled,
            "miss_message": qa.miss_message,
            "list_questions": qa.list_questions,
        },
        "normalization": "去除空白与中英文标点并 casefold，再去掉句首 请问/麻烦/请/帮我/给我/我想了解/我想问/我想/了解一下/问一下。",
        "matching_rules": [
            "text == normalize(case.question) -> answered (direct)",
            "previous turn opens(case) AND followup_topic.search(text) -> answered (follow-up)",
            "case.opens(text) -> first turn (need_clarify if clarification else out_of_scope/need_delegate)",
            "otherwise -> miss_message (+ all case.question if list_questions)",
        ],
        "miss": miss,
        "cases": cases,
    }
    (out_dir / "mock_qa_cases.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    with (out_dir / "mock_qa_cases.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for item in cases:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    (out_dir / "mock_qa.yaml").write_text(SOURCE_YAML.read_text(encoding="utf-8"), encoding="utf-8")

    _write_markdown_summary(out_dir / "mock_qa_cases.md", qa, cases, miss, generated)
    samples = _capture_samples(qa, approved, out_dir)
    (out_dir / "a2a_samples.json").write_text(
        json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _write_workbook(
        out_dir / "mock_qa_cases.xlsx",
        qa,
        cases,
        miss,
        approved,
        dialogues,
        samples,
        generated,
    )
    _write_readme(out_dir / "README.md", qa, cases, miss, generated)

    zip_path = out_dir.with_suffix(".zip")
    if not args.no_zip:
        if zip_path.exists():
            zip_path.unlink()
        _zip_bundle(out_dir, zip_path)
    print(f"输出目录: {out_dir}")
    print(f"用例数量: {len(cases)}")
    print(f"工作簿: {out_dir / 'mock_qa_cases.xlsx'}")
    print(f"JSON: {out_dir / 'mock_qa_cases.json'}")
    print(f"A2A 样例: {out_dir / 'a2a_samples.json'}")
    if not args.no_zip:
        print(f"压缩包: {zip_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
