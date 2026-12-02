# Gate D 验收记录

**日期**：2026-12-02  
**交付基线**：`378e9d7e6d68190a904f3cb2500e094d0b421523`（远端 `智能大脑与子智能体交互`）  
**范围**：Gate B 后端 L1、Gate C A2A 页面、任务书 §十 核心验收项、约定回归套件  

## 阶段交付物

| # | 成果 | 路径 / 说明 |
| --- | --- | --- |
| 1 | 实施方案 | `docs/L1建设/Gate_A_Composer实施方案.md`、`Gate_A_Grok实施方案.md` |
| 2 | L1 源码与测试 | `app/l1/*`、`app/query.py` / `agent_graph.py` / `app/a2a/*` 钩点；`tests/test_l1_*.py` |
| 3 | A2A 可视化 | `web/a2a.html`（`POST /message:stream` 主通道） |
| 4 | 真实环境抽检 | `docs/L1建设/B5_真实环境验收记录.md`、`scripts/run_b5_l1_live_verify.py` |
| 5 | 本记录 | `docs/L1建设/Gate_D_验收记录.md` |

## 自动化回归（Gate D 当日）

**前置**：`uv sync --extra dev --extra runtime`

```powershell
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
```

| 套件 | 结果 | 备注 |
| --- | --- | --- |
| 全量 `unittest discover` | **209 passed**，2.428s | 含本期新增 `test_l1_*`、`test_a2a_page` 行为用例 |
| `tests/test_load_kb_sql.py` | **3 passed** | pytest 风格，不计入 discover |
| **合计** | **212 passed** | 相较 B5 记录之 203，增量来自 Gate C 页面契约/进度/终态测试 |
| **定向（任务书 Gate D）** | `test_query` + 8×`test_a2a_*` + 4×`test_l1_*` → **130 passed**，2.257s | 与方案 Gate D 第 8 步一致 |

## 真实库抽检（复跑）

`uv run python scripts/run_b5_l1_live_verify.py`：**5/5 OK**（Kingbase + Milvus；报告 `artifacts/l1/B5_live_report.json` 已更新）。

## 任务书 §十 勾选

| 编号 | 场景 | 验收要求 | 结果 | 主要证据 |
| --- | --- | --- | --- | --- |
| L1-01 | 正常问答 | 检索前返回任务路径 | **通过** | `test_l1_a2a_stream::test_service_persists_path_progress_and_final_artifacts`（路径 schema 先于工人出参） |
| L1-02 | 双路检索 | 并行分支与步骤状态 | **通过** | `test_l1_regressions` / `test_l1_path`；B5-01 双路 `paths_used` |
| L1-03 | 实时进度 | 终态前多条 progress，`percent` 单调 | **通过** | 同上集成测 `progress>=2` 且 `<100`；B5 各场景 `percents` 单调 |
| L1-04 | 复合问答 | 子问路径与执行一致 | **通过** | `test_l1_compound_order`；B5-05 `sub_retrieve:*` |
| L1-05 | 澄清 / 超范围 | 原业务机制保持 | **通过** | `test_question_pipeline` / `test_query`；`test_l1_a2a_stream` 应急 delegate |
| L1-06 | 本体相关意图 | 澄清、不强行 answered | **通过** | B5-03/04；`test_question_pipeline` 指代与标准编号 |
| L1-07 | A2A 兼容 | 幂等、取消、查询、恢复 | **通过** | `test_a2a_routes` / `test_a2a_store` / `test_a2a_machine` / `test_a2a_service` |
| L1-08 | 最终成果 | 工人出参兼容 | **通过** | `test_agent_invoke` / `test_a2a_adapter`；终态 `lng.station.worker.output/v1` 未改契约 |
| L1-09 | 可视化 | SSE 驱动路径与进度 | **通过** | `web/a2a.html` + `tests/test_a2a_page`（stream 端点、路径/进度 DOM、`shouldCapProgressAt100`、`isTerminalTaskState`） |
| L1-10 | 回归 | 无业务退化 | **通过** | 全量 212；定向 130；B5 live 5/5 |

## Gate C 收口项（记入 Gate D）

| 项 | 处理 |
| --- | --- |
| 失败任务进度误显示 100% | `shouldCapProgressAt100`（`88efa2d`） |
| `CANCELED` / `REJECTED` 终态 | `isTerminalTaskState`（`378e9d7`） |

## 未纳入本期

- 大脑正式联调载荷 `lng.local.*` 消费规则（待大脑组确认）。
- REST `/invoke` 同步进度展示（方案暂定不改）。
- 本体真实服务接入（任务书明确非本期条件）。
- `message:stream` 长时间浏览器驻留手工演示（自动化与 B5 脚本覆盖主路径）。

## 结论

- **Gate D 自动化与 B5 复跑满足任务书 §十 全部条目**，L1 MVP 可演示、可交付。
- **建议人工**：浏览器打开 `/a2a` 走一条真实问句目视确认（L1-09 补充）；确认后由项目负责人决定是否合并入主分支。

## 复跑命令摘要

```powershell
# 全量
uv sync --extra dev --extra runtime
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q

# Gate D 定向
uv run python -m unittest tests.test_query tests.test_a2a_adapter tests.test_a2a_client tests.test_a2a_machine tests.test_a2a_models tests.test_a2a_routes tests.test_a2a_service tests.test_a2a_store tests.test_a2a_page tests.test_l1_path tests.test_l1_regressions tests.test_l1_a2a_stream tests.test_l1_compound_order

# 真实库 L1 抽检
uv run python scripts/run_b5_l1_live_verify.py
```