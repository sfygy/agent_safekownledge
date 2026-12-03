# Gate D-3 浏览器真实验收记录

日期：2026-12-03  
基线 Commit：`44fe2da6687728334ce259a7e192d692d1863b92`  
验收证据 Commit：`26536cdb993d7ecd18b194c4706c75fb45d4059b`  
环境：本机 FastAPI `http://127.0.0.1:8000`，Microsoft Edge，使用 CUA 真实浏览器操作

## 结果

| 场景 | Task 终态 | 业务终态 | 路径 | SSE | 结果 |
| --- | --- | --- | --- | --- | --- |
| 正常问答「什么是逸散性泄漏？」 | `TASK_STATE_COMPLETED` | `completed` | `understand → retrieve → evidence → answer` | 12 帧，进度到 100% | 通过 |
| 复合问句「储罐什么时候巡检、谁负责审批？」 | `TASK_STATE_COMPLETED` | `completed` | `understand → split → sub_retrieve:0 → sub_retrieve:1 → merge → answer` | 12 帧，进度到 100% | 通过 |
| 澄清问句「那个LNG储罐的液位限值是多少？」 | `TASK_STATE_INPUT_REQUIRED` | `need_clarify` | `understand → clarify` | 6 帧，页面终态 100% | 通过 |
| 应急分流「这边漏了！」 | `TASK_STATE_COMPLETED` | `need_delegate` | `understand → scope`，route=`emergency` | 6 帧，进度到 100% | 通过 |

正常问答页面展示了工人 Artifact 中的 3 条引用，复合问句展示了工人 Artifact 中的 5 条引用。原始 SSE 展开后与页面路径、进度、Task 终态和业务 Artifact 一致。

## 终态补充

- 流式中途取消真实返回 `TASK_STATE_CANCELED`，页面显示「任务已取消，无业务工人 Artifact」。
- 失败任务的隔离执行器检查返回 `TASK_STATE_FAILED` 和工人 `failed`，最终进度为 37%。页面回放同一失败 Artifact 后显示 37%。
- 页面回放 `TASK_STATE_REJECTED` 任务后显示「任务已拒绝，无业务工人 Artifact」。

截图和机器可读报告位于 `artifacts/l1/gate_d3_screenshots/` 和 `artifacts/l1/gate_d3_browser_report.json`。

本轮没有修改产品代码。Gate D-3 通过，等待复审。
