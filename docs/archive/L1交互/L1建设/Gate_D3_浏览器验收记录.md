# Gate D-3 浏览器真实验收记录

日期：2026-12-03  
基线 Commit：`44fe2da6687728334ce259a7e192d692d1863b92`  
验收证据 Commit：`26536cdb993d7ecd18b194c4706c75fb45d4059b`  
环境：本机 FastAPI `http://127.0.0.1:8000`，Microsoft Edge，使用 CUA 真实浏览器操作

## 浏览器实况（四主场景，真实 `POST /message:stream`）

| 场景 | Task 终态 | 业务终态 | 路径 | SSE | 结果 |
| --- | --- | --- | --- | --- | --- |
| 正常问答「什么是逸散性泄漏？」 | `TASK_STATE_COMPLETED` | `completed` | `understand → retrieve → evidence → answer` | 12 帧，进度到 100% | 通过 |
| 复合问句「储罐什么时候巡检、谁负责审批？」 | `TASK_STATE_COMPLETED` | `completed` | `understand → split → sub_retrieve:0 → sub_retrieve:1 → merge → answer` | 12 帧，进度到 100% | 通过 |
| 澄清问句「那个LNG储罐的液位限值是多少？」 | `TASK_STATE_INPUT_REQUIRED` | `need_clarify` | `understand → clarify` | 6 帧，页面终态 100% | 通过 |
| 应急分流「这边漏了！」 | `TASK_STATE_COMPLETED` | `need_delegate` | `understand → scope`，route=`emergency` | 6 帧，进度到 100% | 通过 |

正常问答页面展示了工人 Artifact 中的 3 条引用，复合问句展示了工人 Artifact 中的 5 条引用。原始 SSE 展开后与页面路径、进度、Task 终态和业务 Artifact 一致。

截图：`artifacts/l1/gate_d3_screenshots/D3-01-normal-live.png` … `D3-04-emergency-live.png`。

## 终态补充

### 真实流式取消（仅一例）

- 流式中途取消：`stream_cancel_task_id` = **`06d1a32c-5e9e-457c-a985-4ccc4deddaac`**（`artifacts/l1/gate_d3_browser_report.json` → `cancel_check`）。
- 终态为 `TASK_STATE_CANCELED`；报告中含 stream cancel 与页面回放对照。

### SQLite 回放（仅页面展示，非全流程重跑）

- **失败 37%**：隔离执行器检查 + 页面回放失败工人 Artifact（`D3-failed-live.png`）。
- **REJECTED**：页面回放注入 Task（`D3-rejected-live.png`），文案「任务已拒绝，无业务工人 Artifact。」
- **CANCELED 页面终态**：回放 Task `task-canceled-live`（`D3-canceled-live.png`），与上文真实 cancel 的 stream 结果区分。

### 路径保留且无工人终态（验收口径）

- **以 Gate D-4** `tests/test_l1_gate_d4_stream_cancel.py` 为准：断流后 `GET /tasks`、`:cancel` 后保留 `lng.local.task_path/v0`，不产生 `lng.station.worker.output/v1`，进度不强制 100%，且不被 `COMPLETED` 覆盖。

## 材料位置

- 机器可读报告：`artifacts/l1/gate_d3_browser_report.json`
- 截图目录：`artifacts/l1/gate_d3_screenshots/`

本轮没有修改产品代码。Gate D-3 通过，等待复审。