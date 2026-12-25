> 原件位置沿革：docs/A2A/ 为历史路径，调整副本与初建接口说明现同置于此，原协议见[契约登记](../../契约/README.md)。

# Gate A · Composer 实施方案

**版本**：V1.0（Gate A 草案）  
**日期**：2026-12-02  
**开发基线**：`06e29ddc55e20eba4a1334f43e61977528e73910`  
**范围**：L1 任务路径与执行进度可观测化（MVP），不含 L2、真实本体检索、正式大脑联调契约

---

## 当前实现分析

### 1. 端到端调用链（A2A → 问答结果）

```mermaid
sequenceDiagram
    participant Client as 大脑 / a2a.html
    participant Router as app/a2a/router.py
    participant Svc as TaskService
    participant Store as SqliteTaskStore
    participant Adp as adapt_worker
    participant Q as answer_question
    participant G as LangGraph

    Client->>Router: POST /message:stream 或 /message:send
    Router->>Svc: submit → store.begin/start
    Note over Store: TASK_STATE_WORKING
    Router->>Svc: spawn(后台线程)
    Router-->>Client: SSE task 帧（首帧）
    Svc->>Adp: knowledge_executor(data)
    Adp->>Q: answer_question(question, ontology_pack, …)
    Q->>Q: understand_question（路由 / 拆分 / 澄清）
    alt 复合问句 len(demands)>1
        Q->>G: 每子问 _invoke_graph（串行）
        Q->>Q: _answer_compound 合并
    else 单问
        Q->>G: _invoke_graph → get_agent_graph().invoke
    end
    Q->>Q: attach_conclusion（可选 LLM）
    Adp->>Adp: _adapt_result → WorkerAdaptation
    Svc->>Store: finish(终态, 单一 Artifact)
    Svc-->>Client: SSE artifactUpdate + statusUpdate
```

**HTTP 层要点**（`router.py`）：

- 流式：`message:stream` 在 `submit` 后 `spawn` 后台执行，主协程 `watch()` 轮询 Store 中新落库的 `artifacts`，编码为 `artifact_frame`；任务进入终态后再发 `status_frame`。
- 非流式：`message:send` 默认 `wait_for` 至终态；联调页 `web/a2a.html` 当前固定调用 `/message:send`，**不消费 SSE**。
- 幂等、澄清续跑、取消语义与 `docs/A2A/A2A接入设计.md` 一致；取消在 `finish` 锁内与 `TASK_STATE_CANCELED` 互斥。

**适配层**（`adapter.py`）：

- 单次同步调用 `answer_question`；产物中 `progress` 恒为 `{"link":"","milestone":"","percent":0}`。
- 业务 `status` 与 A2A `TaskState` 映射已完备（含 `need_delegate`、`need_clarify`、`failed`）。

**问答主链**（`query.py` + `question_pipeline.py` + `agent_graph.py`）：

| 阶段 | 位置 | 行为 |
|------|------|------|
| 范围分流 | `classify_query` / `understand_question` | `emergency`、`realtime_query` 不进图；`clarify` 在图内 `need_clarify` 节点 |
| 复合问句 | `answer_question` → `_answer_compound` | **图外**按 `plan.demands` 串行多次 `_invoke_graph`，再合并引用与 `sub_questions` |
| 单问检索 | `agent_graph` | `classify` 再次调用 `understand_question`；`knowledge_qa` 时 **并行** `path_ontology` + `path_keyword` + `path_vector` → `compose` |
| 路径 1 | `ontology.run_path1` | 默认 `EmptyOntologyClient`；`ran` 由 `path1_should_run` 决定，结果写入 `output.ontology`，**不单独对外环节** |
| 结论 | `conclude.attach_conclusion` | 在 `answer_question` 末尾同步执行，无独立对外步骤名 |

**持久化与 SSE 现状**（`store.py` + `machine.py` + `service.py`）：

- 仅有 `finish`：在 `WORKING` 下追加 **一个** Artifact 并 **同时** 迁移到终态；**无**「执行中追加中间产物」API。
- 设计文档 §8 提到的 `events` 表在基线 SQLite **未实现**；断流续取依赖 `artifacts` 序号与 `_poll` 的 `seen` 指针，对 L1 中间进度 **可复用同一机制**，无需先建 `events` 表。
- `agent_invoke.py` 的 REST 工人入口 `progress` 固定 `{}`，本期以 A2A 为主；REST 可在 Gate B 末段按需镜像，非阻塞。

### 2. 与 L1 目标的差距对照

| 任务书条目 | 基线现状 |
|------------|----------|
| T01 主体检索前返回任务路径 | 无路径结构；检索与理解在同一次 `invoke` 内瞬间完成 |
| T02 真实步骤进度 | `progress.percent` 始终为 0 |
| T03 SSE 时序：路径 → 进度 → 最终成果 | 仅 task →（最多 1 个）artifact → status |
| T04 页面展示路径与进度 | 页面用 `message:send`，无逐步事件区 |
| L1-02 关键词/向量并行可观测 | 图内并行，外部不可见 |
| L1-04 复合问句路径一致 | 仅有结果级 `sub_questions`，无执行级路径 |

### 3. 本体相关（本期边界内）

- **已具备**：`path1_should_run`、澄清（指代未消解）、`ontology_pack` 对齐标志、`output.ontology` 元数据（`adapter`/`ran`/`leaf_ids`）。
- **本期不做**：OAL、远程本体、路径 1 **不纳入**对外任务路径与进度权重（任务书 §四）。
- **最小兼容**：基线空适配器下职责/案例类仍会 `ran=true` 但无 `leaf_ids`，证据由路径 2/3 承担——与业务口径一致，**不要求**为 L1 改本体逻辑。
- **待观察（非阻塞）**：若产品要求对「必须依赖本体但 pack 为空」给出明确话术，可在 `compose` 或结论前增加一句说明；当前以 `not_found` / 澄清为主，不列为 Gate B 前置。

### 4. 可复用资产

- **问句四项 + 路由**：`QuestionPlan`、`Demand`、`split_demands`、`decide_paths` — 任务路径生成的权威输入。
- **LangGraph**：节点边界清晰，适合通过 `config["configurable"]["l1_reporter"]` 注入轻量回调，不必改图拓扑。
- **A2A**：`artifact_frame` + SQLite 顺序 `seq` + 后台 `spawn` + `watch` 轮询 — 中间产物走 **追加 Artifact、保持 WORKING** 即可。
- **progress 语义**：工人输出已有 `link` / `milestone` / `percent` 字段，大脑设计文档与其一致。

---

## 推荐实施方案（MVP）

### 1. 设计原则

1. **业务环节级**路径，与任务书典型路径对齐，不虚构 LangGraph 内部节点名为对外步骤。
2. **真实进度**：步骤开始/结束由实际代码路径触发，禁止定时器伪进度。
3. **兼容**：终态 Artifact 的 `output`/`speech`/`citations` 与基线一致；新增中间 Artifact 不得被误判为任务完成（`status` 与 `TaskState` 分离）。
4. **最小侵入**：新增 `app/l1/` 包承担路径与上报；`query.py` / `agent_graph.py` 仅增加可选 reporter 参数；A2A 层增加 `append_artifact`。
5. **path_1 静默**：对外路径与 `percent` 计算均 **不含**「本体检索」步骤；图内仍执行 `path_ontology`（保持检索行为不变）。

### 2. 任务路径生成（T01）

**生成时机**：`answer_question` 内首次 `understand_question` 完成之后、任何 `_invoke_graph` / 检索调用之前。

**生成函数**（拟 `app/l1/path.py`）：

- 输入：`QuestionPlan`、`step_input.question`（仅用于展示）。
- 输出：`TaskPath`（见下文数据结构）。
- 规则摘要：

| `plan.route` | 对外步骤（顺序） |
|--------------|------------------|
| `knowledge`，单 demand | `understand` → `retrieve`（含并行 kw+vec）→ `evidence` → `answer` |
| `knowledge`，多 demand | `understand` → `split` → `sub_retrieve:*`（每子问一步）→ `merge` → `answer` |
| `clarify` | `understand` → `clarify` |
| `emergency` / `realtime_query` | `understand` → `scope` |
| 图内 `need_clarify`（单问指代） | 与上 `clarify` 相同（在 `_invoke_graph` 返回前上报） |

`retrieve` 对外展示为 **一步**，内部分同步子状态 `keyword` / `vector`（并行），用于 L1-02 验收与页面展示，**不拆成两个顶层环节**以免与大脑环节级粒度冲突。

**首包时机（L1-01）**：路径确定后立即 `append_artifact`（类型见数据结构），再进入检索。复合问句在 `split` 标记完成后、第一个 `sub_retrieve` 之前发出路径 Artifact。

### 3. 执行事件采集（T02）

**Reporter 接口**（拟 `app/l1/reporter.py`）：

```python
class L1Reporter(Protocol):
    def on_path(self, path: TaskPath) -> None: ...
    def on_step_start(self, step_id: str, *, milestone: str) -> None: ...
    def on_step_end(self, step_id: str, *, milestone: str) -> None: ...
    def on_parallel(self, group: str, branch: str, state: str) -> None: ...  # keyword|vector, running|done
```

**挂点**：

| 位置 | 事件 |
|------|------|
| `answer_question` | `on_path`；复合：每子问 `sub_retrieve:{i}` start/end；`merge` |
| `agent_graph.path_keyword` / `path_vector` | `on_parallel("retrieve", …)` |
| `agent_graph.compose` | `evidence` start；检索相关 end |
| `attach_conclusion` 前后 | `answer` start/end（无 LLM 时仍上报 answer，与证据拼句合并为一步） |
| `need_clarify` / `out_of_scope` 节点 | 对应短路步骤 end |

**进度计算**（`app/l1/progress.py`）：

- 对当前 `TaskPath.steps` 中状态为 `done` 或 `skipped` 的步骤按权重求和；`retrieve` 内 kw、vec 各半权重，双分支均 `done` 后该步记为完成。
- `percent = round(100 * completed_weight / total_weight)`，终态 Artifact 强制 `100`。
- 每次 `on_step_end` / 并行分支完成时追加 **进度 Artifact**（见下节）。

A2A 专用：`A2aTaskReporter(task_id, store)` 将上述事件转为 `store.append_artifact`。

### 4. A2A SSE 改造（T03）

**状态机扩展**（`machine.py` + `store.py`）：

- 新增 `apply_append(task, artifact)`：仅在 `WORKING` 下追加 Artifact，**不改变** `TaskState`。
- 中间产物 `artifact["status"]` 暂定：
  - `task_path`：仅承载路径，不含业务问答 `output` 的正文答案；
  - `progress`：仅承载 `progress` + 轻量 `output`（如 `{"kind":"step","step_id":"retrieve","state":"running"}`）。
- 终态仍仅通过 `finish` 写入 `completed` / `need_clarify` / `need_delegate` / `failed`。

**执行链调整**（`service.py` + `adapter.py`）：

- `_execute` 向 executor 传入 `publish: Callable[[dict], None]`（闭包内调 `store.append_artifact`）。
- `adapt_worker` 拆为：`validate` + `run_worker_with_l1(data, publish)`；`publish` 为 `None` 时行为与基线一致（单 artifact finish）。
- `watch` / `_poll` **无需改协议**：新 `artifactUpdate` 自然按 `seq` 流出。

**预期 SSE 时序（正常问答）**：

```text
task (WORKING)
artifactUpdate (status=task_path)
artifactUpdate (status=progress, link=understand, percent↑)
artifactUpdate (status=progress, retrieve/keyword+vector…)
artifactUpdate (status=progress, evidence, answer…)
artifactUpdate (status=completed, output 与现网一致, percent=100)
statusUpdate (COMPLETED)
```

澄清/超范围：路径 Artifact 后 1～2 个 progress，再以 `need_clarify` / `completed(need_delegate)` 结束。

**载荷（本地暂定，待大脑确认）**：

路径 Artifact 的 `data.output`：

```json
{
  "kind": "task_path",
  "route": "knowledge",
  "compound": false,
  "steps": [
    {"id": "understand", "name": "任务理解", "order": 1},
    {"id": "retrieve", "name": "关键词与向量检索", "order": 2, "parallel": ["keyword", "vector"]},
    {"id": "evidence", "name": "证据汇总", "order": 3},
    {"id": "answer", "name": "答案生成", "order": 4}
  ]
}
```

仍包在 `lng.station.worker.output/v1` 外壳内，以复用 Part / 持久化校验；是否拆独立 schema 列入「必须确认」。

### 5. 可视化（T04，Gate C）

- `web/a2a.html`：默认改为 `POST /message:send` + 并行 **`/message:stream`**（或用 stream 为主、send 作对比）；增加「任务路径」「步骤状态」「进度条」「SSE 原始事件」面板；终态答案区逻辑保留。
- 不引入前端框架；消费逻辑与现有 `getArtifactData` 解耦（遍历全部 artifacts，按 `status` 分类）。

### 6. 与 `query.py` 复合逻辑的配合

- 路径在 **外层** `answer_question` 生成，子问列表来自 `plan.demands`，与 `_answer_compound` 循环索引一致，满足 L1-04。
- 避免路径与执行不一致：compound 路径中的 `sub_retrieve:{i}` 与 `for demand in plan.demands` **共用同一 i**。
- `classify` 节点二次 `understand_question`：MVP **不消除**；路径以首次 `understand_question` 为准。若极少数边界导致图内走错支，记录为已知限制，不做 Gate B 前重构（非阻塞）。

---

## 核心数据结构与交互时序

### 数据结构（本地暂定）

```python
@dataclass(frozen=True)
class TaskPathStep:
    id: str
    name: str
    order: int
    parallel: tuple[str, ...] = ()  # 仅 retrieve 等步骤
    status: Literal["pending", "running", "done", "skipped"] = "pending"

@dataclass(frozen=True)
class TaskPath:
    route: str  # knowledge | clarify | emergency | realtime_query
    compound: bool
    steps: tuple[TaskPathStep, ...]
```

中间 Artifact（`progress`）：

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "progress",
  "output": { "kind": "step_event", "step_id": "retrieve", "state": "running" },
  "progress": { "link": "retrieve", "milestone": "关键词与向量检索", "percent": 35 },
  "speech": "",
  "options": [],
  "delegate_to": null
}
```

### 单问知识检索时序

```mermaid
sequenceDiagram
    participant R as L1Reporter
    participant Q as answer_question
    participant G as LangGraph
    participant St as TaskStore

    Q->>Q: understand_question
    Q->>R: on_path
    R->>St: append task_path
    Q->>R: on_step_end(understand)
    R->>St: append progress
    Q->>G: invoke
    G->>R: parallel keyword running
    G->>R: parallel vector running
    G->>R: parallel branches done
    G->>R: evidence / answer
    R->>St: append progress (多次)
    Q->>St: finish completed artifact
```

---

## 预计修改文件

| 文件 | Gate | 变更类型 | 说明 |
|------|------|----------|------|
| `app/l1/path.py` | B | 新增 | 由 `QuestionPlan` 生成 `TaskPath` |
| `app/l1/progress.py` | B | 新增 | 权重与 percent |
| `app/l1/reporter.py` | B | 新增 | 协议 + `A2aTaskReporter` |
| `app/a2a/machine.py` | B | 修改 | `apply_append` |
| `app/a2a/store.py` | B | 修改 | `append_artifact` 事务 |
| `app/a2a/service.py` | B | 修改 | executor 注入 `publish` |
| `app/a2a/adapter.py` | B | 修改 | L1 感知执行入口 |
| `app/query.py` | B | 修改 | reporter 钩点（compound/answer 边界） |
| `app/agent_graph.py` | B | 修改 | 检索/汇总节点上报 |
| `tests/test_l1_*.py` | B | 新增 | 路径、进度、store append |
| `tests/test_a2a_service.py` | B | 扩展 | 多 artifact SSE 顺序 |
| `web/a2a.html` | C | 修改 | stream + 路径/进度 UI |
| `tests/test_a2a_page.py` | C | 扩展 | 页面关键 DOM/脚本断言 |

**暂不修改**：`question_pipeline.py`（只读）、`ontology.py`（静默 path1）、设计文档 `00输入/`、大脑主图。

---

## 开发任务划分

### Gate B（后端，建议顺序）

1. **B1 存储与状态机**：`apply_append` + 单测（WORKING 追加、CANCELED 忽略、finish 互斥）。
2. **B2 L1 核心**：`path.py` / `progress.py` / 内存 Reporter 单测（对照任务书四条典型路径）。
3. **B3 业务钩点**：`query.py`、`agent_graph.py` 接入可选 Reporter；无 Reporter 时回归与原行为一致。
4. **B4 A2A 串联**：`adapter` + `service._execute` + 假执行器集成测；验证 SSE 帧序 ≥ L1-01～03。
5. **B5 真实执行器抽检**：本地对接 Kingbase/Milvus（或现有 test doubles）跑 L1-06、L1-10 抽检。

### Gate C（页面与审核）

6. **C1** `a2a.html` stream 与展示面板。  
7. **C2** Grok 独立验收用例对齐；Composer 修复差异项。

### Gate D

8. 回归 `tests/test_query.py`、`tests/test_a2a_*.py`、任务书 §十 全表勾选验收记录。

---

## 核心测试方案

| 编号 | 测试层级 | 要点 |
|------|----------|------|
| L1-01 | 集成 | 第一个 `artifactUpdate` 在 keyword 调用前：`status=task_path`，且 `retrieve` 未 `done` |
| L1-02 | 单测+集成 | 同一步 progress 事件含 `parallel` 子状态；keyword/vector 均完成后 `retrieve` 记 done |
| L1-03 | 集成 | `completed` 之前至少 2 条 `progress` artifact，`percent` 单调不降 |
| L1-04 | 单测 | compound 路径 `sub_retrieve` 数量 = `len(demands)`，与 mock invoke 次数一致 |
| L1-05 | 回归 | 澄清/超范围用例输出与基线 diff 仅多 artifacts |
| L1-06 | 回归 | 指代澄清、空本体 pack；无强行 `answered` |
| L1-07 | 回归 | 幂等重放、cancel、断流后 `GET /tasks`、重启 `recover_interrupted` |
| L1-08 | 回归 | 终态 `output` 字段集合与基线快照一致 |
| L1-09 | 手工/Cypress 级 | 页面路径与进度与 SSE 一致（Gate C） |
| L1-10 | 全量 pytest | CI 原有套件无新增失败 |

**建议新增文件**：

- `tests/test_l1_path.py`：路径生成表驱动（正常/复合/澄清/应急/实时）。
- `tests/test_l1_a2a_stream.py`：`fake_executor` + 可控 reporter，断言 `iter_events` 帧类型序列。
- `tests/test_a2a_store.py`：追加 `test_append_while_working`。

---

## 必须确认的事项

以下项在 **Gate B 编码前** 建议项目负责人 / 大脑组拍板；本方案采用右侧暂定值，可直接开工，联调前可替换。

| # | 事项 | Composer 暂定 | 风险若不定 |
|---|------|----------------|------------|
| 1 | 中间 Artifact 的 `data.status` 枚举是否增加 `task_path`、`progress` | 增加，且 **不** 触发终态 | 与 `_OUTCOME_STATUS` / 大脑消费规则冲突时需改映射 |
| 2 | 任务路径载荷是否独立 schema | 复用 `output.kind=task_path` | 大脑解析器需同步 |
| 3 | `progress` 中间帧是否带空 `speech` | 不带业务 speech，仅 milestone | UI 误把 progress 当最终回答 |
| 4 | 复合问步子步骤命名 | `sub_retrieve:0`… 与 `sub_questions` 顺序一致 | L1-04 验收争议 |
| 5 | `attach_conclusion` 是否单独环节 | 并入 `answer` 一步 | 进度粒度与演示预期 |
| 6 | REST `/invoke` 是否同步展示 progress | 本期不改，A2A 优先 | 大脑若只调 REST 看不到进度 |
| 7 | 设计文档 `events` 表 | 本期不建，artifacts 序号足够 | 若坚持 events 表需追加工期 |
| 8 | 正式联调字段名（`link` 取值表） | 使用上表 `step.id` | 大脑 DAG 展示映射 |

---

## 小结

基线已具备完整的问句理解、LangGraph 并行检索、复合问句外层编排与 A2A 单产物 SSE；L1 的 MVP 关键是 **在 WORKING 期间追加路径与进度 Artifact**，并通过 `app/l1` 将 `QuestionPlan` 与真实执行钩点连接，同时保持终态业务出参不变。Gate B 以存储追加与 Reporter 为主线，Gate C 补齐 stream 可视化；本体能力保持静默，不扩大为 OAL 建设。

**本阶段不修改业务源码**；本文档提交后等待人工确认统一方案，再进入 Gate B。