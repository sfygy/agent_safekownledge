> 路径注记：正文保留当时位置，参见[迁移对照](../../README.md)。

# Gate D 验收记录（收口）

**收口日期**：2026-12-03  
**验收证据 HEAD**：`59ab125f76d85a721aaaed1a21ac260638592dc2`（`feat/l1-task-observability-5` → 远端 `智能大脑与子智能体交互`）  

## 基线分层（勿混淆）

| 层级 | Commit | 含义 |
| --- | --- | --- |
| **B5 业务代码基线** | `258caf5712bb13d8242b6271d62709692b5871f0` | L1 后端 + B5 live 脚本；不含后续仅文档修订 |
| **Gate C 页面基线** | `378e9d7e6d68190a904f3cb2500e094d0b421523` | `web/a2a.html` 流式展示与终态展示收口（含 `88efa2d` 进度、`378e9d7` CANCELED/REJECTED） |
| **Gate D 证据 HEAD** | `59ab125f76d85a721aaaed1a21ac260638592dc2` | 含 D1–D4 自动化/报告/截图证据；**非**大脑正式联调完成 |

## 自动化回归（证据 HEAD 当日复跑）

**前置**：`uv sync --extra dev --extra runtime`

```powershell
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
```

| 套件 | 结果 | 备注 |
| --- | --- | --- |
| 全量 `unittest discover` | **213 passed / 1 skipped**（**Ran 214**） | 跳过：`tests.test_l1_gate_d2_sse_http.GateD2SSEHTTPTest.test_live_base_url_when_configured`（未设置 `GATE_D2_BASE_URL`，不跑对外 uvicorn 探针） |
| `tests/test_load_kb_sql.py` | **3 passed** | pytest 函数用例，不计入 discover |
| **合计** | **216 passed / 1 skipped** | 213 + 3；相对 B5 记录 203，增量为 L1 Gate C/D 测试 |
| **Gate D 定向套件** | **134 passed / 1 skipped**（**Ran 135**） | 同上跳过 D2 对外探针；`test_query` + 8×`test_a2a_*` + `test_l1_*`（含 gate d1/d2/d4） |

定向复跑命令：

```powershell
uv run python -m unittest tests.test_query tests.test_a2a_adapter tests.test_a2a_client tests.test_a2a_machine tests.test_a2a_models tests.test_a2a_routes tests.test_a2a_service tests.test_a2a_store tests.test_a2a_page tests.test_l1_path tests.test_l1_regressions tests.test_l1_a2a_stream tests.test_l1_compound_order tests.test_l1_gate_d1 tests.test_l1_gate_d2_sse_http tests.test_l1_gate_d4_stream_cancel
```

## B5 真实库抽检（引用，未在收口日强复跑）

见 [`B5_真实环境验收记录.md`](B5_真实环境验收记录.md)、`artifacts/l1/B5_live_report.json`（业务基线 `258caf5` 下 **5/5 OK**）。

---

## Gate D-1：检索阻塞时路径提前落库

| 项 | 内容 |
| --- | --- |
| **证据 Commit** | `2448412aaebecdcdeba92610e89dd39df9f3fe74` |
| **测试** | `tests/test_l1_gate_d1.py`（2 cases） |
| **方法** | `TaskService.spawn` + 阻塞 `keyword_search` / `vector_search`；`SqliteTaskStore.get` 断言 |
| **结论** | 检索阻塞期间已有 `lng.local.task_path/v0`，无工人 Artifact；释放后 `COMPLETED` |
| **结果** | **通过** |

## Gate D-2：真实 HTTP `POST /message:stream`（SSE）

| 项 | 内容 |
| --- | --- |
| **证据 Commit** | `44fe2da6687728334ce259a7e192d692d1863b92` |
| **测试** | `tests/test_l1_gate_d2_sse_http.py` |
| **脚本** | `scripts/run_gate_d2_sse_verify.py` |
| **执行器** | `knowledge_executor`（真实 `answer_question` + 真实检索，无假执行器） |
| **SSE 原始记录** | `artifacts/l1/gate_d2_sse_capture.json`（TestClient HTTP）；`artifacts/l1/gate_d2_sse_capture_live.json`（`http://127.0.0.1:8000`） |
| **帧序（典型）** | `task(WORKING)` → `task_path` → `task_progress`×N → `lng.station.worker.output/v1` → `statusUpdate(COMPLETED)`；**同一 taskId** |
| **Grok 复审** | 纳入 Gate D 后端/页面审查链（D2 单测与脚本 exit 0） |
| **结果** | **通过** |

## Gate D-3：浏览器 `/a2a` 真实操作

| 项 | 内容 |
| --- | --- |
| **记录** | [`Gate_D3_浏览器验收记录.md`](Gate_D3_浏览器验收记录.md) |
| **证据 Commit** | `26536cdb993d7ecd18b194c4706c75fb45d4059b`（截图/报告）；文档对齐 `5fd4c30ab0351d64aa4a6231ca3c9533ed1c3f68` |
| **页面基线** | `44fe2da`（含 D2 后端证据链） |
| **机器报告** | `artifacts/l1/gate_d3_browser_report.json`（`all_cases_ok: true`） |
| **截图目录** | `artifacts/l1/gate_d3_screenshots/` |
| **浏览器实况（流式）** | D3-01～04 四个主场景：经 **真实** `/a2a` → `POST /message:stream`；页面路径/进度/SSE 展开与工人 Artifact 一致 |
| **SQLite 回放（仅页面）** | **失败 37%**（`D3-failed-live.png`）、**REJECTED**（`D3-rejected-live.png`）、**CANCELED 页面终态**（`D3-canceled-live.png`）：本地 SQLite 注入 Task 后在页面重放，**非**全流程重跑 |
| **真实流式取消（仅一例）** | Task `06d1a32c-5e9e-457c-a985-4ccc4deddaac`（`gate_d3_browser_report.json` → `cancel_check.stream_cancel_task_id`）；`cancel_check` 段为真实 stream cancel |
| **路径保留 / 无工人终态（验收口径）** | 以 **D4** `tests/test_l1_gate_d4_stream_cancel.py` 为准（断流 + cancel 后保留 `task_path`、无 `lng.station.worker.output/v1`） |
| **Grok 复审** | **已通过**（独立审查，2026-12-03） |
| **结果** | **通过** |

## Gate D-4：SSE 断流 × 任务取消 × L1 路径

| 项 | 内容 |
| --- | --- |
| **证据 Commit** | `59ab125f76d85a721aaaed1a21ac260638592dc2` |
| **测试** | `tests/test_l1_gate_d4_stream_cancel.py` |
| **方法** | 真实 `message:stream` + 阻塞检索 → 路径落库后 **关闭 SSE** → `GET /tasks` → `:cancel` → 释放阻塞等待后台退出 |
| **断言** | 终态 **`CANCELED`**；保留 `task_path`；**无**工人 Artifact；进度 **&lt; 100**；finish **不覆盖**为 `COMPLETED` |
| **Grok 复审** | **待独立复审**（本提交完成后） |
| **结果** | **自动化通过** |

---

## 任务书 §十 勾选（证据 HEAD）

| 编号 | 结果 | 主要证据 |
| --- | --- | --- |
| L1-01 | **通过** | D1；D2 SSE；D3-01 |
| L1-02 | **通过** | B5 / `test_l1_regressions`；D2 parallel 分支 |
| L1-03 | **通过** | D2 进度帧；D3 进度条 |
| L1-04 | **通过** | D3-02 复合路径 |
| L1-05 | **通过** | D3-03 澄清；D3-04 应急 |
| L1-06 | **通过** | B5-03/04 |
| L1-07 | **通过** | `test_a2a_*`；**D4** 断流不取消 + cancel 不产工人 |
| L1-08 | **通过** | D2/D3 工人 Artifact 契约未改 |
| L1-09 | **通过** | Gate C `378e9d7` + D3 浏览器 |
| L1-10 | **通过** | 全量 **216 passed / 1 skipped**；定向 **134 passed / 1 skipped** |

## Gate C 收口项（页面，基线 `378e9d7`）

| 项 | Commit |
| --- | --- |
| 失败任务进度不强制 100% | `88efa2d` |
| `CANCELED` / `REJECTED` 终态文案 | `378e9d7` |

---

## 最终验收材料清单

| 类型 | 路径 |
| --- | --- |
| Gate D 总记录（本文） | `docs/L1建设/Gate_D_验收记录.md` |
| B5 真实库 | `docs/L1建设/B5_真实环境验收记录.md`、`artifacts/l1/B5_live_report.json`、`scripts/run_b5_l1_live_verify.py` |
| D1 测试 | `tests/test_l1_gate_d1.py` |
| D2 测试与 SSE | `tests/test_l1_gate_d2_sse_http.py`、`scripts/run_gate_d2_sse_verify.py`、`artifacts/l1/gate_d2_sse_capture.json`、`artifacts/l1/gate_d2_sse_capture_live.json` |
| D3 浏览器 | `docs/L1建设/Gate_D3_浏览器验收记录.md`、`artifacts/l1/gate_d3_browser_report.json`、`artifacts/l1/gate_d3_screenshots/*` |
| D4 测试 | `tests/test_l1_gate_d4_stream_cancel.py` |
| 实施方案 | `docs/L1建设/Gate_A_Composer实施方案.md` |

## 与智能大脑联调边界

- 本期 **`lng.local.task_path/v0` / `lng.local.task_progress/v0`** 为**本智能体内部暂定载荷**，已在 Gate D 全链路验证采集、持久化、SSE 与页面展示。
- **正式大脑消费契约**（字段注册、终态判别、是否将中间 Artifact 与工人 Artifact 区分等）**尚未确认**。
- **内部 Gate D 通过 ≠ 大脑正式联调完成**；合并主分支与对外发布须待项目负责人 + 大脑组确认后执行（**本条收口不执行 merge**）。

## 结论

- 在证据 HEAD `59ab125` 上，**B5 + Gate C + Gate D-1～D-4** 自动化与归档材料齐备；D3 已通过 Grok 独立复审；D4 待 Grok 复审。
- **建议**：D4 Grok 收口后，由人工确认是否合并入 `问句四项处理` / 发布联调环境。

## 复跑命令摘要

```powershell
uv sync --extra dev --extra runtime
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
uv run python scripts/run_b5_l1_live_verify.py
uv run python scripts/run_gate_d2_sse_verify.py   # 需 uvicorn :8000
uv run python -m unittest tests.test_l1_gate_d1 tests.test_l1_gate_d4_stream_cancel
```