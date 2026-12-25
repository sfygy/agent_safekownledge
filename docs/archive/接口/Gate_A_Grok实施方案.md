> 路径注记：正文保留当时位置，参见[迁移对照](../../README.md)。

# Gate A：L1 任务路径与执行进度实施方案


| 项   | 内容                                                |
| --- | ------------------------------------------------- |
| 阶段  | Gate A，只定方案                                       |
| 作者  | Grok 4.7，独立分析                                     |
| 基线  | `06e29ddc55e20eba4a1334f43e61977528e73910`        |
| 工作区 | `review/l1-grok-6`，HEAD 与基线相同                     |
| 任务书 | 工作区文件标为 V1.0。执行说明写 V1.2，仓库内没有另一份 V1.2             |
| 范围  | MVP。复用现有问答、LangGraph、A2A、SQLite、SSE。不进入 L2，不改业务源码 |


本方案独立阅读任务书、参考文档和基线源码后写出。未读取其他 Agent 的方案。Gate A 不修改 `app/` 与 `web/`。

本地暂定载荷只供本智能体采集、持久化和页面展示。它不是大脑联调契约。正式字段名、消费规则和验收口径，联调前另行确认。

---

## 1. 当前实现分析

### 1.1 从 A2A 请求到问答结果

流式主通道是 `POST /message:stream`。非流式 `POST /message:send` 走同一套受理和执行，差别只在等待方式和响应体。

```text
POST /message:stream
  router._read_send
    A2A-Version: 1.0、JSON、Bearer、SendMessageRequest
  TaskService.submit
    取 data Part（lng.station.worker.input/v1）
    validate_worker_input
    SqliteTaskStore.begin     新建为 SUBMITTED；同 messageId 为重放
    SqliteTaskStore.start     新建任务进入 WORKING
  后台线程 TaskService.run / _execute
    knowledge_executor = adapt_worker
      answer_question
        understand_question          问句四项与路由
        单问：图 invoke
        复合：按子问顺序逐次图 invoke，再合并
        可选 attach_conclusion
        _prepend_premise
      映射成一条工人出参
    SqliteTaskStore.finish     写入唯一业务 Artifact，并离开 WORKING
  TaskService.watch
    第一帧：受理时的 Task 快照
    之后每 10ms 读库：有新 Artifact 就发 artifactUpdate
    状态进入终态或 INPUT_REQUIRED，且没有新 Artifact 时，发 statusUpdate 并结束
```

`adapt_worker` 把 `step_input.question`、`entities.object_ids`、`ontology_pack` 交给 `answer_question`。信封里的 `question_type` 不覆盖本地分类，图内 `classify` 会再调用一次 `understand_question`。

`POST /v1/knowledge/query` 和 `POST /v1/agent/safety_experience_kb/invoke` 直接调用 `answer_question` / `invoke_agent`，不经过 A2A 任务库。`invoke_agent` 的 `progress` 现在是空对象 `{}`。

### 1.2 问句理解与外层执行

`understand_question`（`app/question_pipeline.py`）在任何检索之前完成这些判断：

1. `classify_query`：应急、实时，或十类知识问句。应急、实时立刻返回，不拆问、不检索。
2. `split_demands`：按顿号、分号拆出多个带问点的子问。
3. 每个子问做十类、否定、错误前提、条件约束，并用 `decide_paths` 决定路径 1 是否要跑。路径 2、路径 3 对知识问句始终为真。
4. 任一子问设备指代未消解，且没有 `object_ids`、没有位号时，整句 `route = clarify`。

`answer_question`（`app/query.py`）的外层分支：


| `understand_question` 的结果 | 实际执行                                                     |
| ------------------------- | -------------------------------------------------------- |
| `knowledge` 且子问多于 1       | `_answer_compound`：按列表顺序对每个子问 `_invoke_graph`，再分配引用、拼接话术 |
| 其余，包括澄清、应急、实时、单问知识        | 对整句 `_invoke_graph` 一次                                   |


复合子问是顺序执行，不是并行。子问图内部不再调用 `answer_question`，因此每个子问不会单独做一次外层结论收束。整句最多在全部子问合并后调用一次 `attach_conclusion`，再按整句做错误前提前缀。

否定式和错误前提不单独改路由。它们留在知识问句上，由选叶和话术处理。

### 1.3 图内真实调度

`app/agent_graph.py` 的图没有检查点，也不中断。

```text
START → classify
  clarify          → need_clarify → END
  应急 / 实时      → out_of_scope → END
  knowledge_qa     → path_ontology、path_keyword、path_vector 一起调度
                     三者都结束后 → compose → END
```

知识问答时，`route_after_classify` 一次返回三个节点名，汇合边是 `compose`。这是源码里的并行扇出。本体节点和关键词、向量在同一组调度里。`path_ontology` 内部再按 `should_run_path1` 决定是否真的对齐；不需要时 `ran` 为 false，节点仍然被调用。

`compose` 调用 `answer_from_hits`：合并命中、选择引用、处理冲突、组装 `speech`。关键词抛错时直接返回 `kingbase_unavailable`，不再组装回答。向量抛错时 `vector_ok` 为 false，回答继续使用关键词结果。

图的并行是否在墙钟上重叠，取决于已安装的 LangGraph 运行时。当前分析环境没有可导入的 `langgraph` 包，Gate A 未做运行时探针。路径关系先按这段扇出写；Gate B 第一步用阻塞桩核对，校正规则见第 2.2 节。

### 1.4 已经能复用的 A2A 机制


| 机制         | 现有行为                                                                   | L1 用法                               |
| ---------- | ---------------------------------------------------------------------- | ----------------------------------- |
| 五个接口       | 发现、流式、非流式、查询、取消都已实现                                                    | 不新增路由，不改路径和鉴权                       |
| 任务状态机      | `SUBMITTED → WORKING → COMPLETED / FAILED / INPUT_REQUIRED / CANCELED` | 不增加状态。进度期间保持 `WORKING`              |
| `finish`   | 追加一条 Artifact，同时离开 `WORKING`                                           | 只用于最终业务结果                           |
| Artifact 表 | `task_id + seq`，提交后 `GET /tasks/{id}` 能读到                              | 中间路径和进度也追加到这张表                      |
| SSE        | `task`、`artifactUpdate`、`statusUpdate` 三选一；先持久化，再由 10ms 轮询读出           | 中间结果继续走 `artifactUpdate`            |
| 断流         | 关闭 SSE 不取消后台线程                                                         | 保持。已提交的中间 Artifact 用 GET 续取         |
| 幂等         | 相同 `messageId` 不二次执行；重放流只有一帧任务快照                                       | 保持                                  |
| 取消         | `WORKING` 可取消；之后到达的 `finish` 丢弃结果                                      | 保持。取消后不再追加中间 Artifact               |
| 重启恢复       | 仍处于 `SUBMITTED` / `WORKING` 的任务写成失败                                    | 保持。已写入的中间 Artifact 留在失败 Artifact 之前 |


现有轮询已经会把新 Artifact 按 `seq` 推出去，终态 `statusUpdate` 单独作为最后一帧。因此不需要新的事件通道。缺的是：在 `WORKING` 期间追加 Artifact 的存储方法。今天只有 `finish` 能写 Artifact，而它一定会结束任务。

`status.message` 的服务端消息只能有一个 `text` Part。A2A 1.0 稿第 6.3 节还要求大脑把 `status.message` 文本累积进本轮 `speech`。进度和任务路径放进状态消息，会和最终话术混在一起。结构化中间结果放 Artifact。

当前最终工人 Artifact 的 `progress` 固定为 `{"link":"","milestone":"","percent":0}`。`data.status` 仍是 `completed` / `need_clarify` / `need_delegate` / `failed`，并决定 `TaskState`。页面 `web/a2a.html` 现以 `POST /message:send` 一次取回 JSON，并用最后一条 Artifact 展示业务结果。它还没有读取 SSE。

### 1.5 本体相关意图现在怎么处理

已有能力：

- `path1_should_run` / `decide_paths` 按设计表决定路径 1 要不要跑。概念原理、比较差异不跑；职责归属、案例经验必跑；其余类型看对象、位号、环境条件或已对齐的 `ontology_pack`。
- 指代未消解时走 `need_clarify`，检索节点不会进入。
- 默认客户端是 `EmptyOntologyClient`。`run_path1` 不访问远程本体，不返回条款正文。
- `compose` 把 `ontology` 放进 `output`，不把 `leaf_ids` 写入 `citations`，也不用它改写 `speech`。路径 1 为空时，关键词和向量照常回答。这与设计文档第 3 节“路径 1 为空不阻断另外两条”一致，也与 `docs/智能体一版执行进度.md` 的现网口径一致。

尚未实现的行为：没有“必须依赖本体、而当前证据不足，就明确无法确认”的拒绝分支。空适配器的 `aligned` 为空，不会触发这句拒绝。若把空结果当成证据不足并拒绝回答，现有能由关键词和向量回答的问题会被改掉。

这条差异不阻塞路径采集。本期不改 `app/ontology.py` 的检索行为，不接入 OAL，不做关系遍历。本体节点继续在图内静默执行，不进入对外任务路径，也不进入进度分母。

### 1.6 和 L1 目标之间的缺口

1. 任务理解已经发生在 `answer_question` 前半段，但没有任何结构被返回。
2. 关键词和向量的开始、结束只存在于节点函数内部，调用方要等整图返回。
3. 复合子问的顺序执行在 `_answer_compound`，不在图节点里。只给图加回调，看不到外层路径。
4. SSE 在业务函数返回后才出现第一条业务 Artifact，中间没有进度帧。
5. `finish` 不能在保持 `WORKING` 的同时保存中间产物。

---

## 2. 推荐实施方案

### 2.1 采集点

新增一个很小的模块 `app/task_observability.py`，负责三件事：根据 `QuestionPlan` 生成路径、通过上下文把采集器交给本次执行、把路径和进度写成字典。

`TaskService._execute` 在调用现有 `executor(data)` 之前绑定采集器，执行结束后解除。采集器的默认实现把字典交给 `SqliteTaskStore.append_working`。没有绑定采集器时，所有发布函数直接返回。这样：

- `POST /v1/knowledge/query` 和 `invoke_agent` 的响应体保持原样。
- `fake_executor` 不调用 `answer_question`，不会写出中间 Artifact。现有“三帧 SSE”测试继续成立。
- 图节点可能跑在别的线程上。`answer_question` 在调用线程上读取采集器，放进图的 `config["configurable"]`。节点从 `config` 取，不依赖上下文跨线程传播。

`Executor` 的签名维持 `(data) -> WorkerAdaptation`。测试里的假执行器不用改签名。

### 2.2 任务路径在哪里生成

只在 `answer_question` 里，`understand_question` 返回之后、`_answer_compound` 或 `_invoke_graph` 之前，同步生成并提交路径。图内的第二次 `understand_question` 不再发布路径。

提交使用现有 SQLite 事务，返回之后才进入图。检索函数一进入，库里已经有这条路径。SSE 仍由 10ms 轮询把已提交的行推给客户端。

路径按 `QuestionPlan` 的真实分支生成，一步对应后面真会执行的业务动作。已经在 `understand_question` 里做完的判断，在路径快照里标成完成，不再演一遍。

#### 单问知识问答

叶子步骤固定为五步：


| id           | 名称    | 关系                                        | 对应代码                                                          |
| ------------ | ----- | ----------------------------------------- | ------------------------------------------------------------- |
| `understand` | 任务理解  | 无前驱；发布路径时已完成                              | `understand_question`                                         |
| `keyword`    | 关键词检索 | 依赖 `understand`，与 `vector` 同组 `retrieve`  | `path_keyword`                                                |
| `vector`     | 向量检索  | 依赖 `understand`，与 `keyword` 同组 `retrieve` | `path_vector`                                                 |
| `aggregate`  | 证据汇总  | 依赖 `keyword` 和 `vector`                   | `answer_from_hits` 中的合并、选引用、冲突判断                              |
| `answer`     | 答案生成  | 依赖 `aggregate`                            | `compose_speech`，以及其后的 `attach_conclusion`、`_prepend_premise` |


`path_ontology` 不在表内。配置了结论模型时，结论收束算在 `answer` 里面，不另增一步。没有错误前提标记时，`_prepend_premise` 会立即返回，这一下仍算在同一步里，不单列。

证据汇总和答案生成的分界，就是 `answer_from_hits` 里“引用和冲突已经确定”与“开始组装 `speech`”这两处。它们是同一函数里的先后语句，路径按这个顺序记录。

#### 复合知识问答

`route == knowledge` 且 `len(demands) > 1`。


| id                | 名称         | 关系                                            |
| ----------------- | ---------- | --------------------------------------------- |
| `understand`      | 任务理解与子问拆分  | 发布时已完成。步骤上带每个子问文本                             |
| `sub-{n}-keyword` | 子问 n 关键词检索 | 子问 1 依赖 `understand`；子问 n 依赖子问 n-1 的关键词和向量都完成 |
| `sub-{n}-vector`  | 子问 n 向量检索  | 与该子问的关键词同组 `sub-{n}`，前驱与上表相同                  |
| `merge`           | 合并证据与答案    | 依赖最后一个子问的关键词和向量                               |


子问序号从 1 开始，顺序与 `plan.demands` 一致。每个子问图里的 `compose` 不另报对外步骤；子问检索步骤在对应节点返回时完成，`merge` 在全部 `_invoke_graph` 返回后开始，并包住引用分配、话术拼接、一次外层结论和整句前提前缀。

任一子问在外层已被判成澄清时，`route` 是 `clarify`，整句走澄清路径，不进入 `_answer_compound`。

#### 澄清


| id               | 名称     | 发布路径时                                        |
| ---------------- | ------ | -------------------------------------------- |
| `understand`     | 任务理解   | 已完成                                          |
| `identify_gap`   | 识别缺失信息 | 已完成。`_needs_clarify` 已经给出 `route=clarify`    |
| `return_clarify` | 返回澄清请求 | 未执行。随后由 `need_clarify` / `clarify_result` 完成 |


这条路径没有检索步骤。

#### 超出知识域

应急和实时各用自己的 `route`：`emergency` 或 `realtime_query`。


| id               | 名称     | 发布路径时                       |
| ---------------- | ------ | --------------------------- |
| `understand`     | 任务理解   | 已完成                         |
| `judge_scope`    | 范围判断   | 已完成。`classify_query` 已经给出分流 |
| `return_handoff` | 返回分流建议 | 未执行。随后由 `out_of_scope` 完成   |


最终业务结果保持今天的映射：`answer_status=out_of_scope`，`TaskState=COMPLETED`，`data.status=need_delegate`。

#### 并行关系的校正规则

方案按图的扇出，把同一子问里的关键词和向量写成同一个 `parallel_group`。Gate B 第一步用两个同时阻塞的检索函数核对：

- 两个函数能够同时停在入口：保留 `parallel_group`。
- 运行时实际串行调用：去掉 `parallel_group`，改成按真实调用顺序的 `depends_on`，汇合点仍然是 `aggregate` 或下一个子问。事件时间戳记录真实起止。

复合子问保持顺序依赖，不因为设计文档里的“各自一组”而标成并行。

### 2.3 执行事件

采集器只接收明确的步骤事件，不挂 LangGraph 的通用回调，避免把 `classify` 和 `path_ontology` 报出去。


| 位置                                   | 事件                                                        |
| ------------------------------------ | --------------------------------------------------------- |
| `answer_question` 发布路径               | 一条任务路径。其中已完成步骤的状态写在快照里                                    |
| `path_keyword` / `path_vector` 入口和返回 | 对应叶子步骤开始、完成；关键词异常为失败                                      |
| 向量节点捕获异常并返回                          | 步骤完成，并带 `vector_ok: false`。任务继续                           |
| 单问 `compose`                         | `aggregate` 开始和完成；成功组装话术前发出 `answer` 开始                   |
| 单问 `answer_question` 末尾              | 结论和前提处理之后，`answer` 完成                                     |
| 澄清 / 分流外层                            | 包住 `_invoke_graph`，记录 `return_clarify` 或 `return_handoff` |
| `_answer_compound`                   | 进入每个子问前把子问序号放进 `configurable`；全部返回后记录 `merge`             |
| `path_ontology`、`classify`           | 不发事件                                                      |


关键词失败时不开始 `aggregate` 和 `answer`。任务以现有 `failed` / `kingbase_unavailable` 结束。

取消后存储层拒绝新的中间 Artifact。正在进行的金仓或 Milvus 调用仍等它返回，返回后的 `finish` 继续按今天的规则丢弃。本期不把取消做成检索中断。

### 2.4 进度

进度只统计对外叶子步骤。`parallel_group` 是关系，不是额外的一步，不重复计入分母。

```text
已完成数 = state 为 completed 的叶子步骤数
percent = 100                当已完成数等于计划数，且本次是成功收尾
percent = 已完成数 * 100 // 计划数    其余情况
```

成功收尾包括：正常回答、澄清、分流建议。失败和取消不到 100。开始事件只改步骤状态，不增加已完成数，所以百分比不变。向量降级算完成，因为它沿现有业务继续回答。

中间进度 Artifact 的 `percent` 保持小于 100。最后一步完成后，不再另写一条 100% 的进度 Artifact。100 写在最终工人 Artifact 的现有 `progress` 上，并且只在本次执行绑定了采集器、计划已经发布、结果属于成功收尾时写入。

没有采集器时，`adapt_worker` 继续写 `{"link":"","milestone":"","percent":0}`。直接调用适配器的现有测试因此不用改。`invoke_agent` 的空对象 `progress` 也不改。

`link` 使用步骤 `id`。`milestone` 使用固定短句，例如“关键词检索已完成”“向量检索未取回结果，回答继续使用关键词”。里程碑不放入问句正文，也不放入 `speech`。

### 2.5 SSE 与最终结果

一次成功的流式调用，帧顺序是：

1. `task`：受理时的快照，`TASK_STATE_WORKING`，`artifacts` 仍为空。沿用现在的“正在检索安全经验知识。”
2. `artifactUpdate`：任务路径。`schema` 为 `lng.local.task_path/v0`。
3. 零条或多条 `artifactUpdate`：进度。`schema` 为 `lng.local.task_progress/v0`，`percent` 小于 100。
4. `artifactUpdate`：最终业务结果。`schema` 仍为 `lng.station.worker.output/v1`。成功时 `progress.percent` 为 100。
5. `statusUpdate`：`COMPLETED`、`INPUT_REQUIRED` 或 `FAILED`。发送后关闭流。

任务在第 4 帧之前保持 `WORKING`。中间 Artifact 没有工人出参的 `status`，也不能被读成任务完成。最终业务 Artifact 始终是该次执行追加的最后一条，终态消息继续从它的 `speech` 取文本。

`message:send` 仍等待任务离开 `WORKING` 后一次返回 Task。返回体里会带上已经持久化的路径、进度和最终 Artifact。`returnImmediately` 仍立即返回当时的快照，不改为等待路径生成。

相同 `messageId` 的重放仍只回一帧任务快照，快照里包含已保存的全部 Artifact，不会再执行，也不会把旧 Artifact 再推成 `artifactUpdate`。

`GET /tasks/{id}` 按 `seq` 返回全部 Artifact。断流后续取使用这个接口，不新开订阅。

### 2.6 持久化

在 `TaskStore` 和 `SqliteTaskStore` 增加 `append_working(task_id, body) -> Step`：

- 仅当状态为 `WORKING` 时插入一行 Artifact，状态不变。
- 状态已是 `CANCELED` 时返回 `ignored`，不插入。
- 其他状态按现有 `MachineError("invalid_state")` 拒绝。
- 复用 `_insert_artifact` 的换行、`artifactId` 和密钥字段拒绝。
- 一次调用一个事务。并行节点各自追加时，由现有库锁串行提交，`seq` 递增。

不修改 `apply_finish` 的状态配对规则，不修改取消和重启恢复的状态迁移。

### 2.7 本体

本期对本体的决定：

- 保留 `decide_paths`、`path1_should_run`、对象抽取和指代澄清。
- 保留图内 `path_ontology` 与空适配器。
- 知识证据足够时，关键词和向量按今天的规则回答。
- 缺设备指代时继续返回澄清，不检索。
- 对外路径和进度分母不收录本体步骤。
- 最终 `output.ontology` 仍原样返回。
- 不新增“证据不足，无法确认”的拒绝出口。空适配器不能代表本体证据不足。

没有必须先改才能做 L1 的本体缺陷。`app/ontology.py` 不在本期修改列表里。

### 2.8 页面

页面放在 Gate C，仍使用 `web/a2a.html`，不引入前端框架，不新增页面。

- 主操作改为读取 `POST /message:stream` 的 `text/event-stream`。
- 展示任务路径、每步状态、当前 `link` 和 `percent`。
- 按到达顺序保留原始 SSE 帧。
- 业务结果只取 `schema == lng.station.worker.output/v1` 的 Artifact，展示原有 `speech`、引用和 `output`。
- 请求 JSON、响应 JSON 保留。
- 页面文案继续出现 `/message:send`，现有 `tests/test_a2a_page.py` 的字面断言可以保留；另补对流式区域的断言。

折叠规则：先读路径快照里的步骤状态，再按进度 Artifact 覆盖对应步骤，最后用工人 Artifact 的 `progress` 覆盖当前进度。重连时对 `GET` 结果做同一次折叠。

---

## 3. 核心数据结构与交互时序

### 3.1 本地暂定结构

任务路径：

```json
{
  "schema": "lng.local.task_path/v0",
  "kind": "task_path",
  "route": "knowledge",
  "steps": [
    {
      "id": "understand",
      "name": "任务理解",
      "state": "completed",
      "depends_on": [],
      "parallel_group": null
    },
    {
      "id": "keyword",
      "name": "关键词检索",
      "state": "pending",
      "depends_on": ["understand"],
      "parallel_group": "retrieve"
    },
    {
      "id": "vector",
      "name": "向量检索",
      "state": "pending",
      "depends_on": ["understand"],
      "parallel_group": "retrieve"
    },
    {
      "id": "aggregate",
      "name": "证据汇总",
      "state": "pending",
      "depends_on": ["keyword", "vector"],
      "parallel_group": null
    },
    {
      "id": "answer",
      "name": "答案生成",
      "state": "pending",
      "depends_on": ["aggregate"],
      "parallel_group": null
    }
  ],
  "progress": {"link": "understand", "milestone": "任务理解已完成", "percent": 20}
}
```

`route` 取 `knowledge`、`compound`、`clarify`、`emergency`、`realtime_query`。复合步骤可带 `sub_question`，值是该子问文本。

进度：

```json
{
  "schema": "lng.local.task_progress/v0",
  "kind": "task_progress",
  "progress": {"link": "keyword", "milestone": "关键词检索已完成", "percent": 40},
  "step": {"id": "keyword", "state": "completed"}
}
```

步骤状态使用 `pending`、`started`、`completed`、`failed`。向量降级时 `state` 为 `completed`，并增加 `"detail": {"vector_ok": false}`。

最终业务 Artifact 的字段集合不变：`schema`、`status`、`output`、`progress`、`speech`、`options`、`delegate_to`。成功且存在采集计划时，只把 `progress` 写成最后一步的真实值，`percent` 为 100。`output` 里的 `paths_used` 仍表示关键词和向量证据路径，与本次任务路径不是同一份数据。

### 3.2 时序

```mermaid
sequenceDiagram
  participant Client as 调用方
  participant SSE as message:stream
  participant Store as SQLite
  participant QA as answer_question
  participant Graph as 单问图

  Client->>SSE: POST message:stream
  SSE->>Store: begin + start
  SSE-->>Client: task，WORKING，无 Artifact
  SSE->>QA: 后台执行
  QA->>QA: understand_question
  QA->>Store: append_working 任务路径
  Store-->>Client: artifactUpdate 任务路径
  QA->>Graph: invoke
  par 关键词与向量
    Graph->>Store: append_working 关键词开始/结束
    Graph->>Store: append_working 向量开始/结束
  end
  Store-->>Client: artifactUpdate 进度，percent 小于 100
  Graph->>QA: compose 完成
  QA->>Store: finish 工人出参，percent 100
  Store-->>Client: artifactUpdate 最终业务结果
  Store-->>Client: statusUpdate 终态或 INPUT_REQUIRED
```

复合问句把图的调用放进子问循环。子问 2 的检索事件依赖子问 1 两个检索步骤都已完成。澄清和分流不进入 `par` 段。

---

## 4. 预计修改文件


| 文件                                  | 变更                                |
| ----------------------------------- | --------------------------------- |
| `app/task_observability.py`         | 新增。路径生成、采集器、空实现                   |
| `app/a2a/store.py`                  | 增加 `append_working`               |
| `app/a2a/service.py`                | 在 `_execute` 中绑定和解绑采集器            |
| `app/a2a/adapter.py`                | 有采集计划且成功收尾时，把最终 `progress` 写成 100 |
| `app/query.py`                      | 发布路径；复合、澄清、分流、结论和前提的步骤边界          |
| `app/agent_graph.py`                | 关键词、向量和单问汇总的步骤边界；本体节点不发布          |
| `tests/test_task_observability.py`  | 新增。纯路径与百分比                        |
| `tests/test_a2a_store.py`           | `WORKING` 追加、取消忽略、终态拒绝            |
| `tests/test_a2a_progress_stream.py` | 新增。阻塞检索下的 SSE 顺序                  |
| `web/a2a.html`                      | Gate C。消费 SSE 并展示路径和进度            |
| `tests/test_a2a_page.py`            | Gate C。补充流式展示断言                   |


明确不改：

- `app/ontology.py`、`app/retrieval.py`、`app/conclude.py`、`app/question_pipeline.py` 的判定规则
- `app/a2a/machine.py` 的状态迁移、`app/a2a/router.py` 的五个路由、`app/a2a/events.py` 的帧类型
- `app/a2a/models.py`。本地载荷放在现有 `data` Part 内，模型不认识业务 schema
- `app/main.py`、`app/agent_invoke.py`
- `00输入/` 下的原始设计，以及大脑主图

`events.py` 不需要新帧类型。现有 `artifact_frame` 能包装新 Artifact。

---

## 5. 开发任务划分

确认本方案后再进入 Gate B。顺序如下。

1. **存储**  
 实现 `append_working` 和存储测试。此时业务执行还不发布事件。
2. **并行探针**  
 用阻塞的关键词和向量函数调用现有图。重叠则采用第 2.2 节的 `parallel_group`；串行则按真实调用顺序改依赖。探针结果写进实现，不单独扩题。
3. **纯路径**  
 实现 `build_path`。覆盖单问、复合、澄清、应急、实时。断言没有本体步骤，复合子问是顺序依赖。
4. **接入执行**  
 按第 2.3 节的位置发布事件。无采集器时 `answer_question` 的返回值与今天一致。
5. **A2A 绑定**  
 `_execute` 绑定采集器。`adapt_worker` 只在有计划的成功收尾写入 100。假执行器和无采集器调用保持空进度。
6. **流式验收测试**  
 使用假检索，不依赖金仓、Milvus 和真实本体。断言第 3 节的帧顺序、检索入口处路径已入库、终态前已有进度帧、失败和取消不到 100。
7. **原有回归**  
 `tests/test_query.py`、`tests/test_question_pipeline.py`、`tests/test_agent_graph.py`、`tests/test_ontology.py`、`tests/test_a2a_*.py`。假执行器场景仍是三帧。
8. **Gate C 页面**  
 后端帧稳定后再改 `web/a2a.html`。用本地服务走一遍单问、复合、澄清和分流，确认页面读的是 SSE 而不是只渲染最终 JSON。
9. **Gate D**  
 跑上述测试，并在本地服务上用真实 SSE 复核一条正常问答。记录基线 SHA、命令和结果。不在本阶段合并或推送。

---

## 6. 核心测试方案

测试使用注入的检索函数和内存中的临时 SQLite。不断言金仓或 Milvus 的命中内容。


| 编号    | 场景                       | 断言                                                                                                                                    |
| ----- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| L1-01 | 单问，检索函数在入口阻塞             | 函数被调用时，路径 Artifact 已提交。客户端在检索函数返回前能读到 `lng.local.task_path/v0`。路径位于任何进度帧和工人 Artifact 之前                                               |
| L1-02 | 两个检索函数都阻塞                | 按第 5 节探针的结果断言并行或真实顺序。两条都有开始和结束。汇合发生在 `aggregate` 之前。本体节点即使执行，也不产生步骤事件                                                                 |
| L1-03 | 同上，先不释放检索                | 至少一条 `task_progress` 到达时，工人 Artifact 还不存在，任务仍是 `WORKING`                                                                              |
| L1-04 | 两个子问，第二个检索入口检查第一个已返回     | 路径中的子问文本与 `split_demands` 一致。子问 2 依赖子问 1 的两个检索步骤。最终 `sub_questions` 仍由现有合并逻辑产生                                                        |
| L1-05 | 未消解指代；应急；实时              | 检索函数调用次数为 0。澄清以 `INPUT_REQUIRED` 和 `need_clarify` 结束。分流以 `COMPLETED` 和 `need_delegate` 结束。`speech`、`options`、`suggest_intent` 与当前规则相同 |
| L1-06 | 概念原理、职责归属、带位号的数值问句、未消解指代 | 路径 1 的 `ran` 仍按现表出现在 `output.ontology`。对外步骤没有本体 id。空适配器下，有关键词证据的问题仍返回引用。未消解指代仍澄清。不新增拒绝回答                                              |
| L1-07 | 重放、断流、取消、立即返回、重启恢复       | 同 `messageId` 不二次执行。关闭流后任务继续，GET 能看到已提交的路径。取消后的 `finish` 不写入业务 Artifact，百分比不到 100。`returnImmediately` 仍返回调用当时的 Task                   |
| L1-08 | 成功、未命中、冲突、澄清、分流、库失败      | 工人 `output`、`speech`、`options`、`delegate_to` 和 `data.status` 的对应关系不变。无采集器时 `progress` 仍是全空。有采集器且成功时百分比为 100，失败时小于 100                 |
| L1-09 | 页面                       | 流式帧能驱动路径、当前步骤、百分比、原始帧和最终引用。业务区不把 `task_path` 或 `task_progress` 显示成回答                                                                  |
| L1-10 | 第 5 节第 7 步的原有测试集         | 假执行器流仍是 `task`、一条 `artifactUpdate`、一条 `statusUpdate`。问答单测的话术和引用不因采集器缺省而变化                                                             |


补充两条边界：

- 关键词抛错：向量步骤可以结束，`aggregate` 不开始，任务 `FAILED`，`output.error` 为 `kingbase_unavailable`，百分比小于 100。
- 向量抛错：该步骤以 `vector_ok=false` 完成，最终回答仍可由关键词生成，成功时百分比为 100。

---

## 7. 必须确认的事项

1. **任务书版本。** 当前执行依据是工作区里标为 V1.0 的任务书。执行说明写的是 V1.2。若 V1.2 还有额外条款，需要先补文件，再决定本方案是否调整。
2. **本地载荷。** Gate B 按 `lng.local.task_path/v0` 和 `lng.local.task_progress/v0` 实现。这两个名字是本智能体内部暂定结构，不作为大脑联调契约发布。
3. **大脑如何挑选 Artifact。** 一次任务会有多条 Artifact。业务结果是 `lng.station.worker.output/v1` 那一条，成功执行时它位于最后。中间两条本地 schema 没有工人 `status`。若大脑把每一条 Artifact 都按工人出参做注册表校验，联调会失败。正式消费规则确认前，页面和测试只按 schema 区分。
4. **最终** `progress`**。** 有采集计划且成功收尾时，最终工人 Artifact 的 `progress.percent` 写 100，`link` 和 `milestone` 写最后一步。中间进度小于 100。无采集器时这三个字段保持今天的空值。若要求最终 Artifact 的 `progress` 必须继续全空，以实现联调样例的字节级一致，需要改这一处：100 改为紧挨最终 Artifact 之前的单独进度帧，同时页面和 `_status_text` 继续只把工人 schema 当业务结果。
5. **L1-06 的拒绝口径。** 本期保留识别、路径选择和指代澄清，不新增“本体证据不足，无法确认”。空路径 1 继续不阻断关键词和向量。若这一条必须做成新的拒绝出口，它会改变现有答案，需要单独确认后再做最小改动。
6. **状态消息。** 进度不写入 `status.message`。第一帧工作文案和终态 `speech` 保持现有来源，避免被大脑累积进用户可见话术。

以上六条里，第 4 条和第 5 条会改变实现。其余四条按本方案的默认做法执行，联调前再对大脑确认。

---

Gate A 到此结束。业务源码未修改。确认本方案后，再按第 5 节进入 Gate B。