# LNG 安全经验知识库 MVP 建设计划

## Summary

完成路径 2 和路径 3 的可运行服务。本服务是安全经验知识智能体，按工人契约接受大脑调用，不实现场站智能大脑的 LangGraph 八节点主图。

- 路径 2 使用 KingbaseES 关键词检索。
- 路径 3 使用 Milvus＋bge-m3 语义检索。
- DeepSeek 使用 OpenAI 兼容接口，模型名由 `LLM_MODEL` 配置，当前环境为 `deepseek-v4.1-flash-1017`。
- DBeaver 直接查看 KingbaseES，并通过审计表和只读接口查看 Milvus 内容。
- 路径 1 只保留本体客户端接口和空适配器，不阻塞本期交付。

依据：[安全经验知识库智能体设计.md](<G:/实习工作/lng_fastapi/00输入/安全经验知识库智能体设计.md>)、[LangGraph主图设计.md](<G:/实习工作/lng_fastapi/00输入/LangGraph主图设计.md>)、[V1.4 技术架构](<G:/实习工作/lng_fastapi/00输入/智能LNG接收站智能化平台技术架构_V1.4.pptx>)。

## 当前执行状态

更新时间为 2026-11-25，当前阶段为 **阶段二：PDF 叶子切分与 JSONL 校验**。阶段一已完成。阶段二已完成叶子切分、人工复核、金仓入库、向量入库、两条检索路径、原文引用问答、按叶子 ID 回看原文、Milvus 只读查看、复核叶子的幂等入库、路径 1 的空本体适配器、DBeaver 只读查看说明，以及面向大脑的一次调用接口。Docker Desktop Linux 引擎恢复后，已复核金仓 105 条现行叶子与 Milvus 105 条向量的叶子 ID 一致。模拟大脑已完成正常回答、`slice`、`out_of_scope`、`not_found` 和依赖失败五类接口验收。八节点主图、主图检查点和 `POST /v1/brain/tasks` 已从本仓库去除。

已验证的环境事实如下。

- Docker Desktop 29.9.2 和 Docker Compose 5.6.1 可用。
- 本地已有 KingbaseES 镜像 `kingbase_v009r001c010b0004_single_x86:v1`，暴露端口为 54321。
- 本地已有 Milvus 3.0.2、etcd 和 MinIO 镜像。
- `.env` 已配置 LLM Base URL、模型名和 API Key。密钥不写入日志和代码。
- 当前模型配置为 `deepseek-v4.1-flash-1017`，服务从环境变量读取模型名，不在代码中固化模型版本。
- 本机 Hugging Face 缓存存在 `BAAI/bge-m3`。
- 当前仓库原先只有设计文档和输入资料，没有可运行的 FastAPI 或 LangGraph 代码。

阶段一的完成条件如下。

- [x] 工程目录、依赖声明和配置入口建立。
- [x] PDF、问题示例、资料整理模板和设计文档完成基线校验。
- [x] 生成不包含密钥的输入清单和校验报告。
- [x] FastAPI 健康检查入口可启动。
- [x] 阶段进度和阻塞项写入 `docs/执行进度.md`。

阶段一已完成，开始对《国家管网集团站场设备设施泄漏管理细则.pdf》执行叶子切分和 JSONL 校验。

阶段一复核证据：

- 项目解释器：`.venv\\Scripts\\python.exe`，Python 3.12.7（解释器由现有 Conda 安装提供，依赖安装在项目 `.venv`）。
- 基线命令：`.\\.venv\\Scripts\\python.exe scripts\\validate_inputs.py`。
- 输入清单：`artifacts/phase1/input_manifest.json`，API Key 只记录是否配置，不记录密钥内容。
- API 验证：`GET /health` 返回 `status=ok`；`GET /ready` 返回 `status=ready`，LLM、bge-m3 路径、KingbaseES 和 Milvus 配置均已识别。

阶段二工作节点一为 **PDF 原子叶子切分与 JSONL 校验**，已完成以下事项：

- [x] 按设计文档拆分 34 个条款，正文生成 88 条叶子。
- [x] 附件 1 按 4×3 风险矩阵生成 12 条叶子，附件 2 按检测方法生成 5 条叶子。
- [x] 共生成 105 条 UTF-8 JSONL 叶子，字段集合包含设计文档字段和新增的 `title_name`，当前为 23 个字段。
- [x] 生成稳定 `leaf_id`，稳定键为文档版本加 `locator`，105 条 ID 和 `locator` 均唯一。
- [x] 生成叶子人工复核清单、Excel 复核工作簿、切分清单和持久化校验报告。
- [x] 将条款标题保留在子叶子 `text` 和 `keywords` 中，避免“密封点确定原则”等语义上下文丢失。
- [x] 将章和节拼接写入 `title_name`，例如第三章下的第一节写为“第三章 管理内容第一节 密封点管理”。

工作节点一的产物如下：

- `artifacts/phase2/leaves.jsonl`
- `artifacts/phase2/leaf_review.jsonl`
- `artifacts/phase2/leaf_review.xlsx`
- `artifacts/phase2/leaf_manifest.json`
- `artifacts/phase2/validation_report.json`

工作节点一的验证命令为：

```powershell
.\\.venv\\Scripts\\python.exe scripts\\split_leaves.py
.\\.venv\\Scripts\\python.exe scripts\\validate_leaves.py
```

阶段二叶子人工复核已通过。`artifacts/phase2/leaf_review.xlsx` 中 105 条叶子的 `复核状态` 均为「通过」，复核人为 ygy，复核日期填写为 11.24，切分结论和字段修订为空。

阶段二 KingbaseES 表结构已经建立，105 条叶子已写入 `lng_kb.kb.kb_leaf`。字段取设计文档第 6.6 节的全部字段，并在此基础上补充 `title_name`。复核表里的页码、切分规则、复核状态等列不入库。

阶段二 Milvus 集合 `clause_chunks` 已写入 105 条向量。集合只保留主键 `leaf_id` 和正文 `text` 的 1024 维向量，不保存正文本身。抽查命中后回查 KingbaseES，正文一致。

阶段二路径 2 和路径 3 已可检索。关键词检索走 `kb.kb_leaf`，向量检索走 `clause_chunks` 后按 `leaf_id` 回查金仓原文。接口是 `POST /v1/knowledge/search`。

阶段二原文引用问答已可调用。接口是 `POST /v1/knowledge/query`。阶段二当时是同一次请求内先后调用路径 2 和路径 3，并行和题型限制见阶段三。`speech` 引用金仓原文，不改写叶子里的数字和义务词。

阶段二面向大脑的调用入口是 `POST /v1/agent/safety_experience_kb/invoke`。请求使用 `task_id`、`request_id`、`trace_id`、`actor` 和 `step_input`。`step_input.mode` 取 `answer` 或 `slice`。响应按工人契约返回 `status`、`speech`、`output`、`progress`、`cards` 和 `remote`，并回传上述三个标识。幂等、确认卡、定时续跑和跨智能体调度由大脑负责。

阶段二可以按叶子 ID 回看现行原文。接口是 `GET /v1/kb/leaves/{leaf_id}`，正文来自 `kb.kb_leaf.text`。

阶段二可以只读查看 Milvus。集合列表、抽样和向量检索都不返回条款正文。

阶段二可以幂等导入复核通过的叶子。接口是 `POST /v1/kb/ingest`。重复导入按原 `leaf_id` 更新，不新增叶子 ID。正文未变化时不重算向量。

阶段二路径 1 使用空本体适配器。四个只读方法不访问真实本体。空结果不进入引用，条款正文仍来自金仓。

阶段二可以按 DBeaver 指南用只读用户 `kb_reader` 查看金仓叶子正文。示例连接不保存真实密码。Milvus 仍走只读接口，不作为引用。下一工作节点是本地部署运行手册。

人工复核工作簿按页码、`title_name` 和 `locator` 对照 PDF，复核结论填写在 `复核清单` 页的 `复核状态`、`切分结论`、`字段修订`、`复核人` 和 `复核日期` 列。正文或标签修订时保持 `locator` 不变，叶子 ID 可以继续沿用。

## Key Changes

### 文档加工

处理《国家管网集团站场设备设施泄漏管理细则.pdf》。

- 按实施细则的原子条款切分。
- 含“（一）”“（二）”的条款拆成独立叶子。
- 嵌套编号继续拆分。
- 附件 1 按风险矩阵单元切分。
- 附件 2 按检测方法切分。
- 输出严格符合设计文档中的 JSONL 字段。
- 生成稳定的 `leaf_id`、文档哈希、导入批次和人工复核清单。
- 当前文档按管理制度类、细则/办法、集团级、设备和安全业务域处理。

### KingbaseES 和 Milvus

KingbaseES 保存完整叶子正文、标签、版本和导入记录。`kb.kb_leaf` 的列是设计文档第 6.6 节字段，再补充 `title_name`。

Milvus 集合使用 `clause_chunks`，只保存主键 `leaf_id` 和正文 `text` 的向量。不保存正文，也不保存 `leaf_type`、作业种类等过滤字段。召回结果必须用 `leaf_id` 回查 KingbaseES 原文，Milvus 不作为引用出处。

KingbaseES 本节点已建立：

- `kb.kb_document`
- `kb.kb_leaf`
- `kb.kb_ingest_batch`
- `kb.v_kb_leaf_overview`

后续仍保留的查看视图：

- `brain.kb_vector_audit`
- `brain.v_kb_vector_overview`
- `brain.v_kb_ingest_status`
- `brain.v_kb_search_trace`

主图检查点由大脑服务维护，不在本仓库建表。

### FastAPI

提供以下接口。

- `POST /v1/kb/ingest`
- `POST /v1/knowledge/search`
- `POST /v1/knowledge/query`
- `POST /v1/agent/safety_experience_kb/invoke`
- `GET /v1/kb/leaves/{leaf_id}`
- `GET /v1/admin/milvus/collections`
- `GET /v1/admin/milvus/collections/{name}/sample`
- `POST /v1/admin/milvus/search`
- `GET /health`
- `GET /ready`

大脑调用入口遵循《场站智能大脑异构智能体接入方案》的工人契约。本服务处理当前一次 `step_input`，返回结构化 `output` 和 `speech`。应急和实时问题返回 `out_of_scope` 与 `suggest_intent`，由大脑改派。本仓库不编译八节点主图。

### DBeaver 查看能力

KingbaseES 使用官方 JDBC 驱动连接。

```text
Driver: com.kingbase8.Driver
URL: jdbc:kingbase8://127.0.0.1:54321/lng_kb
Port: 54321
Database: lng_kb
```

KingbaseES 官方文档确认了 `com.kingbase8.Driver`、`jdbc:kingbase8` 和默认端口 `54321`。DBeaver 支持手动加载 JDBC 驱动。[KingbaseES JDBC](https://docs.kingbase.com.cn/cn/KES-V9R1C10/quick_start/access_tool/java/jdbc/)、[DBeaver 驱动管理](https://dbeaver.com/docs/dbeaver/Driver-Manager/)

DBeaver 官方支持列表没有 Milvus 条目，因此 Milvus 通过两种方式查看。

- 在 DBeaver 中查询 `brain.kb_vector_audit`、`brain.v_kb_vector_overview` 和 `brain.v_kb_search_trace`。
- 通过 Milvus REST API 或 SDK 查看真实集合、向量实体和检索结果。Milvus 默认本地服务地址为 `localhost:19530`。[DBeaver 支持数据库列表](https://dbeaver.com/docs/team-edition/Supported-databases/)、[Milvus 连接文档](https://milvus.io/docs/connect-to-milvus-server.md)、[Milvus REST API](https://milvus.io/docs/restful_api.md)

新增交付文件。

- `docs/DBeaver查看指南.md`
- `deploy/dbeaver-data-sources.example.json`
- KingbaseES 只读用户配置
- DBeaver 查询示例 SQL

### 部署和文档

提供本地 Docker Compose 配置。

- FastAPI 安全经验知识智能体
- Milvus
- etcd
- MinIO
- KingbaseES 外部连接或授权镜像
- 可选的检查点数据库兼容配置

新增并维护以下文档。

- `docs/总体架构建设方案.md`
- `docs/执行进度.md`
- `docs/测试总结.md`
- `docs/部署运行手册.md`
- `docs/DBeaver查看指南.md`

## Test Plan

### 数据加工测试

- 条款、子条款、嵌套编号和附件切分。
- JSONL 字段完整性。
- `leaf_id` 稳定性。
- 重复导入幂等。
- 废止叶子过滤。
- 文档叶子数量与人工复核清单一致。

### 检索测试

覆盖问题类型示例中的前 10 类知识问题。

- 条款规定
- 数值参数
- 流程步骤
- 职责归属
- 是否判定
- 概念原理
- 比较差异
- 查找定位
- 物料设备属性
- 案例经验

覆盖 7 类问法。

- 口语或别称
- 错误前提
- 否定式
- 复合提问
- 多轮追问
- 指代模糊
- 极简紧急

### 数据库和 DBeaver 测试

- DBeaver 能连接 KingbaseES。
- DBeaver 能查询叶子正文和出处。
- `kb_vector_audit` 数量与 Milvus 实体数量一致。
- Milvus 返回的 `leaf_id` 能在 KingbaseES 中回查。
- 检索轨迹能显示关键词路径、向量路径和最终引用。
- 只读用户无法修改业务表和向量审计表。

### 边界测试

- 没有案例叶子时返回 `not_found`。
- 数值冲突时输出冲突引用。
- Milvus 不可用时路径 2 仍可工作。
- KingbaseES 不可用时返回明确错误状态。
- 应急、实时、统计、控制类问题不由本服务回答。

## Assumptions

- 本期不接入真实华为本体和 WeAgent。
- Embedding 使用本地 `bge-m3`。
- KingbaseES 已可通过 DBeaver 连接。`lng_kb.kb.kb_leaf` 已写入 105 条叶子，列为设计文档字段加 `title_name`。
- DBeaver 配置文件只提供占位符，不写入真实密码或 API Key。
- 当前 Docker 已加载 KingbaseES 镜像，启动容器前需要确认持久化目录和本地端口未被占用。
- DBeaver 需求已纳入当前计划，KingbaseES 使用 JDBC 连接，Milvus 使用审计视图和只读管理接口查看。
- 向量库只保留主键 `leaf_id` 和正文 `text` 的向量。`title_name` 是相对设计文档补充的叶子属性，写入 KingbaseES，不写入 Milvus。

## 阶段三 智能体内部工作流

本服务内用一张 LangGraph 编排一次知识问答。图在 `app/agent_graph.py`，不挂检查点，也不中断等待。`answer_question` 组初始状态并调用这张图。入口、工人信封和 `speech` 拼接保持原样。

知识问答同时启动三条路径：

- 路径 1 调用现有空本体适配器。概念题和比较题仍立即返回 `ran: false`。异常时 `leaf_ids` 和 `aligned` 为空，不阻断另外两路。路径 1 的空结果和 `leaf_ids` 不进入引用。
- 路径 2 为金仓关键词检索。失败时返回 `failed` / `kingbase_unavailable`，异常文本不进入 `speech`。
- 路径 3 为向量召回后回查金仓。检索失败时不写入 `vector`。检索跑通后，即使筛选掉全部向量命中，`paths_used` 仍保留 `vector`。

路径 3 每次知识问答都启动。下面三类只作召回：向量叶子必须同时出现在路径 2 中，才进入合并和引用。仅向量命中的叶子不进入 `citations`，其正文中的数字也不会写进回答。

- 条款规定类（无标记时的默认类）
- 数值参数类
- 物料设备属性类

其余七类允许引用回查成功的向量叶子：流程步骤类、概念原理类、比较差异类、案例经验类、职责归属类、是否判定类、查找定位类。数值题仍优先使用带 `limit_value`、`limit_unit`、`limit_condition` 的路径 2 叶子。

`speech` 仍先贴金仓原文，再写出处，不改写叶子里的数字和义务词。

大脑的八节点主图、主图检查点和 WeAgent 工作流仍不在本仓库。LangGraph 只编排本智能体这一次问答。
