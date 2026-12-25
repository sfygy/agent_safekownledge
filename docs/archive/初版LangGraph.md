> 路径注记：正文保留当时位置，参见[迁移对照](../README.md)。

---
name: 智能体内部 LangGraph
overview: 只在安全经验知识智能体内部用 LangGraph 编排现有问答步骤。大脑工人契约、本地问答入口和检索规则保持原样，不恢复大脑八节点主图。
todos:
  - id: add-langgraph-dep
    content: 在 pyproject.toml 主依赖加入 langgraph 并确认可导入
    status: pending
  - id: build-internal-graph
    content: 新增 app/agent_graph.py：分类、范围路由、三路径并行、汇总，不挂检查点
    status: pending
  - id: wire-answer-question
    content: answer_question 改为调用内部图，保持签名、注入点和返回字典
    status: pending
  - id: tests-and-progress
    content: 补图拓扑测试，跑现有问答与工人契约测试，更新执行进度一句
    status: pending
isProject: false
---

# 安全经验智能体内部引入 LangGraph

大脑侧接口和环节不动。`POST /v1/agent/safety_experience_kb/invoke` 的请求体、响应信封，以及本地 `POST /v1/knowledge/query` 的入参和出参都保持现在的字段。不恢复 `POST /v1/brain/tasks`、八节点主图、任务快照和检查点。

LangGraph 只替换 [`app/query.py`](../../app/query/__init__.py) 里 `answer_question` 的**调用顺序**。分类、本体、关键词、向量、引用组装仍用现有函数，回答内容不改。

## 内部图

一次请求进图、一次出图，不挂 checkpointer，不 `interrupt`。路由用代码，不用模型选边。

```mermaid
flowchart TD
  startNode([START]) --> classify
  classify -->|应急或实时| outOfScope[out_of_scope]
  classify -->|指代未消解| needClarify[need_clarify]
  classify -->|知识问答| pathOntology[path_ontology]
  classify -->|知识问答| pathKeyword[path_keyword]
  classify -->|知识问答| pathVector[path_vector]
  pathOntology --> compose
  pathKeyword --> compose
  pathVector --> compose
  outOfScope --> endNode([END])
  needClarify --> endNode
  compose --> endNode
```

- `classify` 先读本地问句。应急、实时直接到 `out_of_scope`，指代未消解到 `need_clarify`，都不检索。
- 三条路径并行写互不重叠的状态键：本体结果、关键词命中、向量命中及 `vector_ok`。
- 关键词异常仍返回 `kingbase_unavailable`；向量异常仍降级为只走关键词。合并、选引用、冲突和 `speech` 继续走 `answer_from_hits`。
- 大脑已传入的 `question_type` 仍不覆盖本地分类，与现在 [`app/agent_invoke.py`](../../app/agent_invoke.py) 的行为一致。

## 改动范围

- 新增 [`app/agent_graph.py`](../../app/agent_graph/__init__.py)：`StateGraph`、`build_graph()`、按次 `invoke`。检索函数和本体客户端从 `config["configurable"]` 注入，方便现有测试打桩。
- [`app/query.py`](../../app/query/__init__.py) 的 `answer_question` 改为组初始状态并调用这张图，函数签名和返回字典不变。`answer_from_hits`、`classify_query` 等纯函数留在原处。
- [`app/agent_invoke.py`](../../app/agent_invoke.py) 和 [`app/main.py`](../../app/main.py) 的路由、模型、状态码不动。`invoke_agent` 仍只做信封映射。
- [`pyproject.toml`](../../pyproject.toml) 主依赖增加 `langgraph`。安装后用现有测试确认可导入。
- 在 [`docs/执行进度.md`](智能体一版执行进度.md) 补一句：LangGraph 只在本智能体内部编排，大脑主图仍不在本仓库。

## 明确不做

- 复合拆问、否定式、错误前提和指代澄清在问答流水线内用确定性规则处理，不新增大脑主图节点，也不交给大模型判定。
- 不把条款正文写入图状态持久化，不建金仓检查点表。
- 不把 `/v1/knowledge/search`、入库、Milvus 管理改成图节点。

## 验收

- 现有 `tests/test_query.py`、`tests/test_agent_invoke.py` 保持通过，注入的假检索函数仍然生效。
- 新增图测试：应急问题不到达检索节点；知识问题三条路径都执行；图的最终 `speech`、`output`、`status` 与当前 `answer_question` 规则一致。
- 路由集合仍只有工人入口 `/v1/agent/safety_experience_kb/invoke`，没有 `/v1/brain/tasks`。