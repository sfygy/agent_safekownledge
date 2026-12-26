# 模块地图与定向测试

从 `app/main.py` 查看 FastAPI 生命周期、路由挂载和就绪检查。
环境配置在 `app/config.py`，YAML 加载入口在 `app/configs/loader.py`。

## A2A 接入与持久化

| 排查点 | 入口 |
| --- | --- |
| Agent Card | `app/a2a/card.py`、`app/configs/agent_card.yaml` |
| HTTP 路由与 SSE | `app/a2a/router.py`、`app/a2a/sse_stream.py` |
| 消息和任务模型 | `app/a2a/models/messages.py`、`app/a2a/models/tasks.py` |
| 请求处理与任务执行 | `app/a2a/service.py`、`app/a2a/task_execution.py` |
| 状态机与迁移 | `app/a2a/machine.py`、`app/a2a/transitions.py` |
| 渠道输出与引用展示 | `app/a2a/channel_mapper.py`、`app/a2a/citation_display.py` |
| 存储接口 | `app/a2a/store/protocol.py` |
| 数据库实现 | `app/a2a/store/postgres_store.py`、`app/a2a/store/sqlite_store.py` |

## 会话记忆

- `app/configs/memory.yaml` 配置开关、窗口与缓存，`app/configs/memory.py` 校验环境覆盖值。
- `app/a2a/session_memory.py` 压缩轮次信息并利用历史改写问句。
- `app/a2a/store/turns.py` 处理轮次存储，迁移见 `sql/migrations/002_session_turns.sql`。

## L1 问答主链路

1. `app/query/orchestrator.py` 的 `answer_question` 统筹问答。演示分支读取 `app/configs/mock_qa.yaml`。
2. `app/question_pipeline/` 识别实体、拆分需求和路由，问句规则在 `app/configs/question_rules.yaml`。
3. `app/l1/path.py` 构建任务路径，`app/query/graph_bridge.py` 衔接 `app/agent_graph/graph.py`。
4. `app/retrieval/keyword_search.py` 检索关键词，`app/retrieval/vector_search.py` 召回向量候选。
5. `app/retrieval/leaves.py` 回查叶子原文，`app/fusion.py` 处理融合，`app/query/ranking.py` 排序。
6. `app/query/selection.py` 筛选引用，`app/citations.py` 处理证据，`app/conclude.py` 组装结论。

## 可选 L2

- `app/query/l2_attempts.py` 控制规划尝试与回退，开关定义见 `app/config.py`。
- `app/l2/planner/driver.py` 驱动规划，`app/l2/models/plan.py` 定义计划结构。
- `app/l2/validator/gate.py` 校验计划，`app/l2/executor/orchestrator.py` 编排执行。
- `app/l2/observer/observer.py` 观察执行结果，`app/l2/executor/replan.py` 处理重规划。

## 数据与运维

- openGauss 连接见 `app/db_connection.py`，双驱动适配见 `app/db_driver.py`。
- 对照 `app/db_schema.py` 的校验与 `sql/opengauss_safeqa.sql` 的建表定义。
- `app/storage_mapping.py` 定义存储映射，`app/text_embedder.py` 生成文本向量。
- `scripts/load_eval_documents.py` 导入评测文档，`scripts/load_milvus_vectors.py` 加载向量。
- `sql/dbeaver_leaf_queries.sql` 提供叶子查询示例，`scripts/run_lng_kb_eval_fresh.py` 执行检索评测。
- `web/a2a.html` 是协议工作台，`web/brain.html` 是大脑联调页面。

## 脱机定向测试

在仓库根目录用 PowerShell 设置解释器和参数，再按改动范围选择命令。

```powershell
$python = '.\.venv\Scripts\python.exe'
$options = '-B','-X','utf8','-m','pytest','-p','no:cacheprovider','-q','-rs'
# 协议与存储
& $python @options tests/test_a2a_models.py tests/test_a2a_machine.py tests/test_a2a_store.py
# L1 流式问答与演示
& $python @options tests/test_l1_a2a_stream.py tests/test_mock_qa.py
# L2 规划与执行
& $python @options tests/test_l2_planner.py tests/test_l2_validator.py tests/test_l2_executor.py
# 会话记忆
& $python @options tests/test_session_memory.py
# 数据契约与 SQL 示例
& $python @options tests/test_g1_data_contract.py tests/test_dbeaver_examples.py
```
