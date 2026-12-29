# LNG 安全知识问答智能体

智能体接收智能大脑转交的安全问题，检索知识库条款，返回结论与可核对的原文出处。
开发约束见 [操作手册](AGENTS.md)，源码与测试入口见 [模块地图](module.md)。

## A2A 1.0 任务交互

以 [新版大脑接入异构智能体接口标准](docs/契约/大脑与智能体交互协议/（新）大脑接入异构智能体接口标准_A2A1.0稿.md) 为准。

- 新任务首轮不带 `message.taskId`，智能体生成并返回 `taskId`。
- 同一业务的多轮补充沿用原任务，续跑时使用新的 `messageId`。
- `INPUT_REQUIRED` 只用纯文字追问缺失信息，等待补充后续跑。
- 最终答复用 `text` 块表达结论，用 `quote` 块标明引用原文和出处。
- 联调核对任务终态、Artifact 和引用内容，不能只看 HTTP 200。

## 运行模式

| 模式 | 选择与边界 |
| --- | --- |
| L1 | 默认主链路。理解问句，检索候选，核验证据后组织结论。 |
| L2 | `L2_PLANNER_ENABLED` 和 `L2_EXECUTOR_ENABLED` 默认均关闭。按需开启规划和执行，保留 L1 回退。 |
| Mock | [演示题库](app/configs/mock_qa.yaml) 的 `enabled` 默认关闭。开启并重启后优先匹配离线样例。 |

Mock 命中只说明演示配置生效，评测真实检索前须关闭。
任务续跑依赖任务状态，跨问题的会话记忆另有开关。

- [记忆配置](app/configs/memory.yaml) 默认 `enabled: false`，可用 `LNG_MEMORY_ENABLED` 覆盖。
- 开启后智能体在单个 Session 内自管理上下文，新 Session 不继承上一会话记忆。

## 技术与数据

- FastAPI 提供协议和知识服务，入口为 `app/main.py`。
- openGauss 7.0.0 使用 PG 兼容模式，保存条款原文与业务数据。
- 主库配置统一用 `OPENGAUSS_*`，任务库可用 `A2A_OPENGAUSS_DSN`。
- 数据库适配层支持 `psycopg2` 和 `psycopg` 双驱动。
- BGE-M3 生成向量，Milvus 召回候选，按 `leaf_id` 回查 openGauss。
- `MILVUS_COLLECTION` 本地评测指定 `clause_chunks_eval`，场站默认 `clause_chunks`。
- 正式知识库含 10 份资料、903 条叶子。核对两库数量与叶子 ID 集合。

## 权威干净单轮基线

[评测口径](docs/architecture/评测/结果/干净基线/README.md) 与 [原始指标](docs/architecture/评测/结果/干净基线/summary.json) 对应同一批 432 题。

- 关闭 L2 规划与执行、会话记忆和结论 LLM。
- 召回 `recall_limit=8`，截取 `limit=5`。
- Hit@5 = 99.07% (428/432)，MRR@5 = 0.957253。

## 文档优先级

按 [文档总索引](docs/README.md) 查阅，冲突时高优先级在前。

1. `docs/契约/` 规定对接协议与边界。
2. `docs/00_输入/` 保存原始需求和输入材料。
3. `docs/architecture/` 与 `docs/modules/` 同级，分别查总体设计和模块实施细节。
4. `docs/archive/` 仅供历史追溯。

后三个目录按接口、知识库、记忆、评测、部署、治理六个主题组织。

## 当前待办

- 按[v4.0切片接入开发方案](docs/modules/知识库/v4.0切片接入开发方案.md)落地切片规范 v4.0 的库表字段与检索映射。该方案是首期唯一开发总纲与步骤清单。
- 收尾飞书与真实大脑联调，核验追问续跑、任务终态和引用展示。
- 按发版节点使用仓外 `transfer.py` 选择性同步公司仓 `ExpertAgent`。
