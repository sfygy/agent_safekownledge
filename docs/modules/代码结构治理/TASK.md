# TASK：代码结构治理与可维护性重构

> **基线：** `main@bd5821d`\
> **分支：** `ygysf/refactor-structure`（本地提交，不推送；提交 SHA 见执行回执）\
> **执行指导：** [代码结构治理与可维护性重构_执行指导.md](代码结构治理与可维护性重构_执行指导.md)

## 目标

把 `app/` 下过长、职责混杂的模块按职责拆开，并把静态元数据外置到 `app/configs/*.yaml`。不改变业务行为、外部 API、A2A 协议字段与数据库持久化语义。

## 批次与进度

| 批次 | 范围 | 状态 |
| --- | --- | --- |
| 第 1 批 | YAML 配置加载底座、`agent_card.yaml`、`app/a2a/` 全部超标与定义混杂模块 | 已完成（本地提交） |
| 第 2 批 | `app/leaf_splitter.py`、`app/l2/*`、`app/keyword_modes/*` | 已完成（本地提交） |
| 第 3 批 | `app/question_pipeline.py`、`app/query.py`、`app/retrieval.py`、`app/main.py` | 未开始 |
| 第 4 批 | 全量回归 + 1 次跨 Agent 独立只读审查 | 未开始 |

## 第 1 批结果

- 新增 `app/configs/loader.py`（91 行）、`app/configs/agent_card.yaml`、`app/configs/__init__.py`；`app/a2a/card.py` 从 YAML 组装名片。
- `app/a2a/` 与 `app/configs/` 共 38 个 `.py` 文件，最大 199 行（`app/a2a/client.py`），全部 ≤ 220 行。
- 新增 `tests/test_config_loader.py`（8 项）。
- 全量脱机单测：424 通过、16 跳过、0 失败（基线为 416 通过、16 跳过）。
- 名片输出与重构前逐字段一致（默认、带前缀、空地址、带令牌四种设置）。

## 第 2 批结果

- 切分器静态数据外置到 `app/configs/leaf_splitter.yaml`（文档元数据、7 张领域词表、义务词表、章节与节范围），`app/configs/loader.py` 增加 `LeafSplitterConfig`、`ArticleRange`、`ObligationTerms` 与 `load_leaf_splitter_config()`（162 行）。
- `app/leaf_splitter.py` → 同名包 `app/leaf_splitter/`：`pdf_reader.py`、`patterns.py`、`section_parser.py`、`attachments.py`、`domain_data.py`、`classifier.py`、`builder.py`、`__init__.py`。
- `app/l2/validator.py` → 同名包 `app/l2/validator/`：`contracts.py`、`parser.py`、`structure_checks.py`、`semantic_checks.py`、`plan_steps.py`、`gate.py`、`fallback_plan.py`、`replan_plan.py`、`__init__.py`。
- `app/l2/executor.py` → 同名包 `app/l2/executor/`：`types.py`、`plan_guard.py`、`batch_scheduler.py`、`step_runners.py`、`evidence.py`、`replan.py`、`replan_steps.py`、`single_demand.py`、`compound.py`、`orchestrator.py`、`__init__.py`。`PlanExecutor` 每次运行新建 `RunContext`，不再保存跨请求状态。
- `app/l2/planner.py` → 同名包 `app/l2/planner/`：`result.py`、`client.py`、`driver.py`、`__init__.py`；`app.l2.planner.L2Planner._complete` 仍是单测 patch 目标。
- `app/l2/models.py` → 同名包 `app/l2/models/`（`contracts.py`、`plan.py`、`facts.py`、`redaction.py`、`payloads.py`）；`app/l2/observer.py` → 同名包 `app/l2/observer/`（`observation.py`、`paths.py`、`observer.py`）。这两个文件原不在派工清单，但 `app/l2/` 行数门禁要求每个文件 ≤ 220 行，因此一并拆分。
- `app/keyword_modes/pipeline.py` → `pipeline.py`（197 行）+ `filters.py`（153 行，layer 1 结构化过滤）；未修改 `index_store.py` 与 `tokenize.py`。
- `app/configs/`、`app/a2a/`、`app/leaf_splitter/`、`app/l2/`、`app/keyword_modes/` 共 90 个 `.py` 文件，最大 208 行（`app/l2/executor/compound.py`），全部 ≤ 220 行。
- 新增 `tests/test_leaf_splitter.py`（6 项，合成文档覆盖 5 条切分规则与 5 类叶子）；`tests/test_config_loader.py` 增至 14 项。
- 全量脱机单测：436 通过、16 跳过、0 失败（基线 424 通过、16 跳过）。
- 切分输出与重构前逐字节一致：在同一份合成文本上对比叶子、复核行、清单与全部常量（62 片、5 条切分规则、5 类叶子），结果完全相同。

## 边界

- 第 1 批不修改 `app/query.py`、`app/retrieval.py`、`app/question_pipeline.py`、`app/leaf_splitter.py`、`app/l2/*`、`app/keyword_modes/*`、`Dockerfile`、`pyproject.toml`、`uv.lock`。
- 第 2 批不修改 `app/query.py`、`app/retrieval.py`、`app/question_pipeline.py`、`app/config.py`、`app/keyword_modes/index_store.py`、`app/keyword_modes/tokenize.py`、`Dockerfile`、`pyproject.toml`、`uv.lock`。
- 不修改运行中数据库，不 `git push`。
- 不删改断言让测试通过。

## 接手须知

- 行数按总行数（含空行）统计。派工说明里的 248、255、791 等数字是不含空行的计数，`main@bd5821d` 的总行数是 `machine.py` 310、`models.py` 357、`store.py` 885、`service.py` 452、`adapter.py` 363、`router.py` 310、`client.py` 302。
- `app.a2a.store` 与 `app.a2a.models` 已改为同名包，原导入路径不变。
- 单测依赖的符号必须保留：`app.a2a.store._POSTGRES_SCHEMA`、`app.a2a.service._worker_data_with_l1`、`app.a2a.adapter._accepts_l2_settings`、`app.a2a.adapter.inspect`、`app.a2a.router.PostgresTaskStore`、`app.a2a.card.CARD_CACHE_CONTROL`。
- `build_store` 仍在 `app/a2a/router.py`：单测 patch `app.a2a.router.PostgresTaskStore`，单独建 `store/factory.py` 只会多一层转发。
- 后续批次沿用同一模式：同名包 + `__init__.py` 兼容导出；真实逻辑拆到职责模块，不加透传包装。
- 第 2 批同样保持导入路径：`app.l2.validator`、`app.l2.executor`、`app.l2.planner`、`app.l2.models`、`app.l2.observer`、`app.leaf_splitter` 均可用原路径导入全部原符号（含私有辅助，例如 `scripts/l2_eval.py` 依赖的 `app.l2.validator._paths_for_demand`）。
- `app/keyword_modes/pipeline.py` 继续 re-export `LAYER1_PREDICATE`、`StructuredFilter`、`parse_structured`、`resolve_filter`，`bm25_mode.py`、`zh_mode.py` 与脚本不改。
- `app/configs/*.yaml` 靠 `Dockerfile` 的 `COPY app ./app` 进入镜像。若改为 wheel 安装，需要在 `pyproject.toml` 声明 package data；本次不改 `pyproject.toml`。
- `app/` 下仍超过 220 行的文件：`query.py`(1945)、`question_pipeline.py`(521)、`agent_graph.py`(285)、`retrieval.py`(284)、`main.py`(259) 属第 3 批；`ingest.py`(231) 未列入任何批次，需负责人确认归属。

## 验收命令

在目标工作树根目录执行：

```powershell
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q --ignore=tests/test_g1_data_contract.py
```

行数门禁见 [README.md](README.md)。
