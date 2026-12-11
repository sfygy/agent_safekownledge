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

`app/configs/`：`loader.py`（YAML + Pydantic 校验 + 缓存）、`agent_card.yaml`、`__init__.py`。

## 验收

```powershell
# 行数门禁
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -c "import pathlib; bad=[(len(p.read_text(encoding='utf-8').splitlines()), p.as_posix()) for d in ('app/configs','app/a2a') for p in pathlib.Path(d).rglob('*.py') if len(p.read_text(encoding='utf-8').splitlines())>220]; print(bad or 'OK')"

# 全量脱机单测
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q --ignore=tests/test_g1_data_contract.py
```
