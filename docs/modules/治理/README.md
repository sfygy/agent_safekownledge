效力：治理在研任务与过程记录。

# 代码结构治理与可维护性重构

本目录保存「代码结构治理与可维护性重构」的执行指导与任务说明。

| 文件 | 用途 |
| --- | --- |
| `代码结构治理与可维护性重构_执行指导.md` | 定稿执行指导（由讨论稿修订，5 处修正见其第 10 节） |
| `TASK.md` | 批次划分、当前进度、边界与验收命令 |

## 范围

- 结构性重构，不改变业务行为、外部 API、A2A 协议字段与数据库持久化语义。
- 按 4 批实施：第 1 批 A2A + 配置底座；第 2 批 `leaf_splitter` + `L2` + `keyword_modes`；第 3 批 `question_pipeline` + `query` 等；第 4 批全量回归与 1 次跨 Agent 独立只读审查。
- 第 1、2 批与检索分支 `LNG-035` 零重叠。

## 第 1 批之后的 `app/a2a/` 结构

| 模块 | 职责 |
| --- | --- |
| `constants.py` | 协议 Schema 常量、媒体类型、`TaskState`、状态集合 |
| `task_types.py` | `MachineError`、`TaskView`、`Step`、`_Task` |
| `transitions.py` | 纯状态转移规则（内存状态机与持久化存储共用） |
| `machine.py` | 内存状态机 `TaskMachine`，并兼容导出上述符号 |
| `models/` | 同名包：`channel.py`、`messages.py`、`tasks.py`、`card_models.py` |
| `store/` | 同名包：`protocol.py`、`records.py`、`sql_common.py`、`sql_rows.py`、`sql_reads.py`、`sql_intake.py`、`sql_outcomes.py`、`sqlite_store.py`、`postgres_store.py` |
| `service_types.py` | `AGENT_ID`、`DELEGATE_TEXT`、`ServiceError`、`Submission` 等 |
| `task_execution.py` | 任务执行、失败兜底、后台线程与等待 |
| `sse_stream.py` | SSE 事件轮询与流式迭代 |
| `service.py` | `TaskService`：提交、查询、取消、视图组装 |
| `worker_input.py` | Worker 输入校验 |
| `channel_mapper.py` | 渠道与 Worker 之间的映射 |
| `worker_result.py` | Worker 结果到任务状态与 Artifact 的映射 |
| `adapter.py` | `adapt_worker` 编排与回答调用，并兼容导出 |
| `http_helpers.py` | 请求头/参数校验、错误转换、阻塞式发送 |
| `router.py` | 五个 A2A 路由与存储装配 |
| `client_sse.py` | SSE 帧解析、单轮流结果、流不可用判定 |
| `client.py` | `A2AClient` 与渠道消息构造 |
| `card.py` | 从 `app/configs/agent_card.yaml` 组装名片 |

`app/configs/`：`loader.py`（YAML + Pydantic 校验 + 缓存）、`question_rules.py`（问题规则模型与加载）、`agent_card.yaml`、`leaf_splitter.yaml`、`question_rules.yaml`、`__init__.py`。

## 第 2 批之后的结构

| 模块 | 职责 |
| --- | --- |
| `app/leaf_splitter/pdf_reader.py` | PDF 文本提取与行清洗 |
| `app/leaf_splitter/patterns.py` | 条款行正则与中文数字 |
| `app/leaf_splitter/section_parser.py` | 条款与子条款切分 |
| `app/leaf_splitter/attachments.py` | 附件 1 风险等级矩阵与附件 2 检测方法 |
| `app/leaf_splitter/domain_data.py` | 从 `leaf_splitter.yaml` 读取文档元数据、词表与章节范围 |
| `app/leaf_splitter/classifier.py` | 叶子类型、关键词、义务与限值规则 |
| `app/leaf_splitter/builder.py` | 23 字段叶子装配与整篇切分入口 |
| `app/l2/validator/` | `contracts.py`、`parser.py`、`structure_checks.py`、`semantic_checks.py`、`plan_steps.py`、`gate.py`、`fallback_plan.py`、`replan_plan.py` |
| `app/l2/executor/` | `types.py`、`plan_guard.py`、`batch_scheduler.py`、`step_runners.py`、`evidence.py`、`replan.py`、`replan_steps.py`、`single_demand.py`、`compound.py`、`orchestrator.py` |
| `app/l2/planner/` | `result.py`、`client.py`、`driver.py` |
| `app/l2/models/` | `contracts.py`、`plan.py`、`facts.py`、`redaction.py`、`payloads.py` |
| `app/l2/observer/` | `observation.py`、`paths.py`、`observer.py` |
| `app/keyword_modes/filters.py` | 关键词检索 layer 1：结构化过滤与 SQL 谓词 |
| `app/keyword_modes/index_audit.py` | 侧表构建前后的只读快照（`leaf_snapshot`、`index_snapshot`） |

## 第 3 批之后的结构

| 模块 | 职责 |
| --- | --- |
| `app/question_pipeline/` | `rules.py`（YAML 规则数据）、`entities.py`、`decomposer.py`、`classifiers.py`、`path_router.py`、`planner.py` |
| `app/retrieval/` | `connection.py`、`leaves.py`、`keyword_search.py`、`layered_modes.py`、`vector_search.py` |
| `app/agent_graph/` | `state.py`、`nodes.py`、`paths.py`、`graph.py` |
| `app/query/` | `rules.py`、`switches.py`、`intent.py`、`question_types.py`、`vector_gate.py`、`ranking.py`、`selection.py`、`composer.py`、`context.py`、`semantics.py`、`preflight.py`、`graph_bridge.py`、`compound.py`、`parts.py`、`l2_abort.py`、`l2_attempts.py`、`l2_planning.py`、`l2_plan_parse.py`、`l2_execution.py`、`orchestrator.py` |
| `app/knowledge_routes.py` | 知识、叶子、Milvus 管理与入库路由（`APIRouter`） |
| `app/env.py` | 进程环境变量与 `.env` 读取 |
| `app/ingest_store.py` | 入库的 Kingbase 写入语句 |

## 验收

```powershell
# 行数门禁：app/ 下不得有超过 220 行的文件
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -c "import pathlib; bad=[(len(p.read_text(encoding='utf-8').splitlines()), p.as_posix()) for p in pathlib.Path('app').rglob('*.py') if len(p.read_text(encoding='utf-8').splitlines())>220]; print(bad or 'OK')"

# 全量脱机单测
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q --ignore=tests/test_g1_data_contract.py --deselect tests/test_a2a_postgres_integration.py
```
