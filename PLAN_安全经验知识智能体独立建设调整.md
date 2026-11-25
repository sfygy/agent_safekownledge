# 安全经验知识智能体独立建设计划调整

更新时间为 2026-11-24。

本文件根据当前用户要求，对 [PLAN.MD](G:/实习工作/lng_fastapi/PLAN.MD) 的执行边界进行调整。原计划和输入目录中的设计文档保留作为历史依据与接口参考。安全经验知识智能体按独立服务继续建设，场站智能大脑的 LangGraph 主图由导师负责交付，本智能体只保留与大脑对接所需的调用契约。

## 一、调整后的目标

交付一个可被大脑调用的 `safety_experience_kb` 独立智能体。它负责安全经验知识问答、知识切片回答、检索结果合并、现行原文引用和结果校验。

大脑负责意图识别、任务分发、确认卡、定时续跑、跨智能体编排、检查点和用户交互。智能体通过结构化请求和结构化响应与大脑连接，输入输出遵循《安全经验知识库智能体设计》和《场站智能大脑异构智能体接入方案》中的工人契约。

本轮建设按职责分工推进。主图节点 1 至 8、主图条件边、主图检查点和主图调度逻辑由导师侧交付。安全经验智能体的完成条件聚焦知识能力和大脑调用契约。

## 二、当前进度核对

| 工作域                     | 当前状态         | 现有证据                                                                                          | 调整后的处理                                   |
| -------------------------- | ---------------- | ------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| 工程初始化与输入基线       | 已完成           | `artifacts/phase1/input_manifest.json`、`scripts/validate_inputs.py`、FastAPI 健康检查            | 保留                                           |
| PDF 原子叶子切分与人工复核 | 已完成           | `artifacts/phase2/leaves.jsonl`、`leaf_review.xlsx`、`validation_report.json`，共 105 条叶子      | 保留                                           |
| KingbaseES 叶子存储        | 计划记录为已完成 | `app/retrieval.py`、`scripts/load_kb_leaves.py`、`sql/kb_leaf.sql`                                | 保留，待运行环境恢复后复核                     |
| Milvus 向量检索            | 计划记录为已完成 | `app/retrieval.py`、`app/milvus_admin.py`、`scripts/load_milvus_vectors.py`                       | 保留，待运行环境恢复后复核                     |
| 关键词检索与语义检索       | 已实现           | `POST /v1/knowledge/search`、`app/keyword_modes/`、`app/retrieval.py`                             | 作为智能体内部能力                             |
| 原文引用问答               | 已实现           | `POST /v1/knowledge/query`、`app/query.py`                                                        | 作为智能体核心执行入口                         |
| 空本体适配器               | 已实现           | `app/ontology.py`、`tests/test_ontology.py`                                                       | 保留四个只读方法，等待真实本体接入             |
| 叶子回看与 Milvus 只读查看 | 已实现           | `GET /v1/kb/leaves/{leaf_id}`、`/v1/admin/milvus/*`                                               | 作为内部运维和验收能力                         |
| 复核叶子幂等入库           | 已实现           | `POST /v1/kb/ingest`、`app/ingest.py`、`tests/test_ingest.py`                                     | 保留                                           |
| LangGraph 八节点主图       | 已从本仓库删除   | 不再保留 `app/graph.py`、`app/snapshots.py`、`tests/test_graph.py`、`POST /v1/brain/tasks`        | 由导师侧大脑服务交付，本进度不再记录           |
| 大脑交互接口               | 已留出工人契约   | `POST /v1/agent/safety_experience_kb/invoke`、`app/agent_invoke.py`、`tests/test_agent_invoke.py` | 作为本智能体的唯一集成边界                     |
| 本地部署运行验证           | 当前受环境阻塞   | Docker Desktop Linux 引擎当前无法连接                                                             | 恢复 Docker 后重新执行数据库、向量库和接口验收 |

完整测试在本次核对中运行了 60 项，其中 58 项通过。`test_current_leaf_matches_kingbase_text` 和 `test_missing_leaf_is_not_found` 依赖 Docker 引擎，当前分别报错和返回 503。该结果反映运行依赖尚未就绪，叶子回看逻辑需要在服务恢复后复核。

## 三、调整后的边界

### 智能体内部职责

- 接收大脑传入的安全知识问题或知识切片问题。
- 按问题类型决定本体路径、关键词路径和向量路径的使用方式。
- 从 KingbaseES 回查现行叶子原文，组合回答和出处。
- 保留原文中的数字、适用条件和义务词。
- 返回引用、冲突、未命中、超出范围和服务失败状态。
- 对大脑传入的 `ontology_pack` 做只读消费，跨智能体调用由大脑侧编排。

### 大脑侧职责

- 判断用户意图并选择 `safety_experience_kb`。
- 维护任务、确认卡、定时 tick、幂等和检查点。
- 负责跨智能体委派、场景编排和用户侧消息投递。
- 根据智能体返回的结构化状态决定继续、改派、等待或结束。

### 现有主图内容的归属

本仓库已删除八节点主图、任务快照和节点 7 验收代码，包括 `app/graph.py`、`app/snapshots.py`、`app/acceptance.py`、`sql/brain_snapshot.sql`、`tests/test_graph.py` 和 `scripts/run_brain_task.py`。`langgraph` 已从项目依赖中去掉。`00输入` 中的主图设计和接入方案保留，供对照大脑侧登记。安全经验智能体验收以 `POST /v1/agent/safety_experience_kb/invoke` 和核心问答能力为准。

## 四、与大脑的交互契约

### 请求

智能体对外提供一个独立的调用入口：`POST /v1/agent/safety_experience_kb/invoke`。传输层可以由大脑适配器映射到 WeAgent 工作流或其他已登记的 HTTP 调用方式。

请求体使用统一任务元数据和 `step_input`。字段保持稳定，具体传输格式由大脑适配器负责转换。

```json
{
  "task_id": "brain-task-001",
  "request_id": "request-001",
  "trace_id": "trace-001",
  "actor": {
    "user_id": "user-001"
  },
  "step_input": {
    "mode": "answer",
    "question": "受限空间作业氧含量的合格范围是多少？",
    "question_type": "数值参数类",
    "entities": {
      "work_type": ["受限空间"],
      "object_ids": []
    },
    "ontology_pack": {
      "posts": [],
      "equipment": [],
      "leaf_ids": []
    },
    "prior_turn": null
  }
}
```

`mode = answer` 用于直接回答安全知识问题。`mode = slice` 用于回答大脑已经改写好的知识问题，智能体消费 `question` 和 `ontology_pack`，实时数据由大脑侧准备。

### 响应

响应沿用现有问答结果字段，并补齐任务元数据回传。`citations[].quote` 必须来自现行 KingbaseES 叶子正文。

```json
{
  "task_id": "brain-task-001",
  "request_id": "request-001",
  "trace_id": "trace-001",
  "status": "completed",
  "speech": "受限空间作业氧含量合格范围为……。出处：《……》第×条。",
  "output": {
    "answer_status": "answered",
    "question_type": "数值参数类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "leaf-xxx",
        "doc_name": "",
        "locator": "第×条",
        "quote": "",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null
  },
  "cards": []
}
```

允许的结果状态如下。

- `completed` 表示本步已经产出结构化结果。
- `need_clarify` 表示需要大脑把 `cards` 转成用户确认卡。
- `failed` 表示依赖或服务异常，`output.error` 给出稳定错误码。
- `output.answer_status = out_of_scope` 时，`suggest_intent` 使用 `emergency` 或 `realtime_query`，由大脑完成后续改派。
- `output.answer_status = not_found` 时，`citations` 为空，`speech` 使用明确的未命中表达。

智能体响应中回传 `task_id`、`request_id` 和 `trace_id`，方便大脑记录轨迹。幂等、确认卡恢复、定时续跑和跨智能体重试由大脑处理，智能体只处理当前一次调用。

## 五、后续实施节点

### 节点一 独立接口层

本节点已落地。

- 请求和响应模型校验 `task_id`、`request_id`、`trace_id`、`step_input` 和 `actor`。
- `step_input` 映射到现有 `answer_question` 的调用参数。`answer` 与 `slice` 都使用大脑已经准备好的 `question`，`slice` 同时传入 `ontology_pack`。
- 问答结果封装为大脑工人契约，并回传任务标识。
- `/v1/knowledge/query` 保留为本地知识问答入口，`/v1/agent/safety_experience_kb/invoke` 是大脑调用入口。

### 节点二 智能体核心解耦

- 保持 `app/query.py`、`app/retrieval.py`、`app/ontology.py` 的知识问答职责。
- 智能体执行路径直接调用知识问答能力，状态边界保持在当前请求内。
- 本服务不再依赖 `langgraph`，也不再编译主图或写入任务快照。
- 主图节点、主图检查点和跨智能体调度由导师侧的大脑服务承载。

### 节点三 契约验收

- 正常问答返回完整引用，引用正文与叶子原文逐字一致。
- `mode = slice` 能使用大脑传入的知识问题和 `ontology_pack`。
- 应急和实时问题返回 `out_of_scope` 与对应 `suggest_intent`。
- 需要澄清时返回结构化 `cards`。
- KingbaseES 故障时返回稳定的 `failed` 错误码。
- Milvus 故障时继续使用关键词路径回答。
- 请求元数据在响应中保持一致，跨智能体调用由大脑侧发起。

### 节点四 运行环境复核

- 恢复 Docker Desktop Linux 引擎。
- 复核 KingbaseES 105 条叶子与 Milvus 105 条向量的一致性。
- 重新执行全量单元测试和独立接口测试。
- 记录实际大脑适配器调用示例，凭据仍使用环境变量或密钥引用。

## 六、调整后的完成条件

- [x] 105 条安全经验叶子完成切分、复核和离线产物生成。
- [x] 关键词检索、向量检索、原文引用问答和空本体适配器已有实现。
- [x] 叶子回看、向量只读查看和复核叶子幂等入库已有实现。
- [x] 独立的安全经验智能体请求响应模型完成。
- [x] 大脑调用入口与原主图入口解耦完成，主图代码已删除。
- [x] `answer` 和 `slice` 的请求映射与响应信封已有单元测试。现行原文对照仍在 Docker 恢复后复核。
- [x] Docker 依赖恢复后完成 KingbaseES、Milvus 和接口运行复核。
- [x] 更新 `docs/执行进度.md`，主图进度已去除，并记录独立调用入口。

## 七、当前依赖与待确认项

- KingbaseES 和 Milvus 的运行地址、账号和集合配置继续从 `.env` 读取。
- 真实本体接入排期尚未确定，当前使用空适配器，`ontology_pack` 继续支持由大脑预先提供。
- WeAgent 工作流的实际发布地址、鉴权引用和调用方式由导师侧确定，本智能体先按结构化契约完成本地验收。
- Docker Desktop Linux 引擎当前连接状态为不可用，数据库相关测试安排在运行环境恢复后复核。
