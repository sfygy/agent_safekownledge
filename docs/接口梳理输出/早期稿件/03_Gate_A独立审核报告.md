# Gate A 独立审核报告

审核日期：2026-11-30。审核角色为独立技术审核，只核对接源码、梳理交付物和测试，不修改业务代码、测试代码，也不进入后续业务开发。

## 1. 审核版本及范围

| 项 | 内容 |
| --- | --- |
| 分支 | `接口梳理` |
| 审核时 HEAD | `42c574f39c142ffa7836186c2bd0d0d0d9ce9696` |
| 被审核报告所写提交 | `474f968` |
| 服务版本 | `0.1.0`（`app/main.py` 的 FastAPI `version`，Agent Card `version` 同为 `0.1.0`） |
| 审核对象 | `接口梳理参考/02_源码核查报告.md`、`接口梳理参考/01_安全经验知识智能体_接口梳理.xlsx`、`接口梳理输出/当前仓库接口源码核查.json` |
| 背景材料 | `接口梳理参考/定格开发基线.md`。其中未在源码中复核的接口清单不作为事实 |
| 源码范围 | 当前仓库实际注册的 HTTP 路由、A2A 任务层、知识问答与检索实现、已有测试 |
| 工作区 | 相对 HEAD，只有 `接口梳理参考/全量接口梳理与源码核查独立审核.md` 有未提交修改，内容是把审核材料指向本次的报告和 Excel。`app/`、`tests/` 无未提交修改 |

`474f968..42c574f` 的差异只有文档、审核脚本和梳理产物，没有 `app/` 或 `tests/`。因此报告里的源码行号仍然对得上当前业务代码，但“当前提交为 `474f968`”已经不是审核时的 HEAD。

## 2. 审核采用的证据

本次没有沿用核查报告的结论，而是重新读取注册点和关键实现，并做了只读运行核对。

- 源码：`app/main.py`、`app/a2a/router.py`、`app/a2a/models.py`、`app/a2a/service.py`、`app/a2a/adapter.py`、`app/a2a/store.py`、`app/a2a/machine.py`、`app/a2a/card.py`、`app/query.py`、`app/agent_graph.py`、`app/agent_invoke.py`、`app/ontology.py`、`app/retrieval.py`、`app/ingest.py`、`app/milvus_admin.py`、`app/storage_mapping.py`、`app/leaf_schema.py`。
- 运行时路由表：在临时 `A2A_SQLITE_PATH` 下导入 `app.main:app`。业务 `APIRoute` 10 条，A2A 路由器前缀为 `""`、路由 5 条，`/brain` Mount 1 条，框架入口 4 条。
- OpenAPI：`/openapi.json` 含 15 条路径，不含 `/brain` 和四个文档页。与“15 个 HTTP 路由声明”一致。
- 公共入口冒烟：TestClient 请求 `/health`、`/ready`、`/brain`、`/.well-known/agent-card.json`、`/docs`、`/redoc`、`/openapi.json`，均为 HTTP 200。名片 `Cache-Control` 为 `no-store`，`supportedInterfaces` 为 `HTTP+JSON` / `1.0`。
- 测试：`.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -q`。收集到 149 项，2.209 秒内全部通过。执行时 KingbaseES 容器 `kingbase` 处于运行状态，A2A SQLite 指向临时文件，没有使用项目内 `data/a2a_tasks.sqlite`。
- Excel：与 `接口梳理_1127.xlsx` 比较，5 个工作表的名称、顺序和表头一致。数据区非空行：接口总清单 20、字段明细 138、同义字段对照 8、交互通道 6、形态字典 11。
- Git：`git diff --name-status 474f968..HEAD` 未出现 `app/` 或 `tests/`。

样式 ID 未逐项复核，不作为通过或缺陷证据。

## 3. 接口数量独立核对结果

统计口径与被审核报告相同：一个 HTTP 路由声明算一条，`/brain` 的 StaticFiles Mount 算一条，框架自动入口各算一条。静态目录下的单个文件不重复计数。

| 类别 | 独立核对 | 报告 / Excel | 结果 |
| --- | ---: | ---: | --- |
| `app/main.py` 装饰器 | 10 | 10 | 一致 |
| `app/a2a/router.py` | 5 | 5 | 一致，默认前缀为空 |
| `/brain` Mount | 1 | 1 | 一致 |
| 框架入口 | 4 | 4 | 一致 |
| 合计 | 20 | 20 | 一致 |

十五条业务路径的方法和路径与源码、OpenAPI 一致：

| 方法 | 路径 | 处理函数 |
| --- | --- | --- |
| GET | `/health` | `health` |
| GET | `/ready` | `ready` |
| GET | `/v1/kb/leaves/{leaf_id}` | `kb_leaf` |
| GET | `/v1/admin/milvus/collections` | `milvus_collections` |
| GET | `/v1/admin/milvus/collections/{name}/sample` | `milvus_sample` |
| POST | `/v1/admin/milvus/search` | `milvus_search` |
| POST | `/v1/knowledge/search` | `knowledge_search` |
| POST | `/v1/knowledge/query` | `knowledge_query` |
| POST | `/v1/agent/safety_experience_kb/invoke` | `safety_experience_invoke` |
| POST | `/v1/kb/ingest` | `kb_ingest` |
| GET | `/.well-known/agent-card.json` | `agent_card` |
| POST | `/message:stream` | `message_stream` |
| POST | `/message:send` | `message_send` |
| GET | `/tasks/{task_id}` | `get_task` |
| POST | `/tasks/{task_id}:cancel` | `cancel_task` |

未发现第二套 FastAPI 应用、`add_api_route`、WebSocket、`include_in_schema=False` 或条件注册。`接口梳理_1127.xlsx` 中的外部平台接口没有被写进这 20 条。没有遗漏路由，也没有虚构路由。

`/v1` 路由没有鉴权依赖。A2A 四个任务路由在配置了 Bearer 时校验 `Authorization`，Agent Card 不校验。默认 `A2A_PUBLIC_URL` 为 `http://127.0.0.1:8000`，`mount_prefix` 得到空前缀；公开 URL 带路径时，五个 A2A 路由使用该路径前缀。这一点与报告一致。

## 4. 关键接口抽查结果

### 4.1 可以保留的结论

- A2A 五个路径、方法、`A2A-Version: 1.0`、消息接口的 `Content-Type: application/json`、可选 Bearer、名片 `Cache-Control: no-store` 与源码一致。
- 同一 `messageId` 走 `replayed`，`execute` 为假，不重复执行。新任务先 `begin` 再 `start`，流开始时任务已是 `TASK_STATE_WORKING`。
- 执行路径的 SSE 顺序是 task 帧、已落库的 artifactUpdate、终态 statusUpdate。关闭生成器不会取消后台线程。
- `out_of_scope` 保持顶层 `status=completed`，`output.answer_status=out_of_scope`，适配层写成 `TASK_STATE_COMPLETED` 且产物 `status=need_delegate`。
- `need_clarify` 可以由适配层映射为 `TASK_STATE_INPUT_REQUIRED`。`preflight_query` 能算出 `clarify`，图路由没有使用它。当前 `answer_question` 不主动产出 `need_clarify`。ISSUE-001 成立。
- SQLite 有 `tasks`、`messages`、`artifacts`。`trace_id` 写入 `tasks.trace_id`。启动时 `recover_interrupted` 把残留的 `SUBMITTED` 和 `WORKING` 标为失败，并写入 `interrupted_by_restart`。取消后的迟到 `finish` 在状态已是 `CANCELED` 时被丢弃。
- 工人入口和 A2A 默认执行器都进入 `answer_question`。检索接口直接调用 `search_leaves`，不经过问答图。入库和 Milvus 管理不经过问答图。
- 现行叶子读取返回 `KINGBASE_LEAF_FIELDS` 的 23 个字段。检索命中使用 `LEAF_COLUMNS` 的 15 个字段，再加 `path` 和 `score`。`docs/接口说明.md` 第 2.4 节把检索命中说成那 23 个字段再加 `path`、`score`。ISSUE-002 成立，且本阶段没有改接口。
- 知识检索路由没有捕获依赖异常。问答和工人入口在结果 `status=failed` 时返回 503。这些边界报告写对了。
- 测试矩阵里点名的用例在测试文件中存在。本次复跑 149 项通过，与报告中的数量和“已执行通过”相符。知识问答、检索、工人入口的 HTTP 成功路径确实没有独立的路由级矩阵，ISSUE-003 的覆盖判断可以保留。

### 4.2 抽查中不能保留的结论

字段明细和报告中的两条调用说明与源码不一致。具体问题、证据和分级见第 5 节。

## 5. 审核发现的问题及分级

### GA-01　P1　Milvus 三个只读接口的响应字段名写错

`字段明细` 把三个接口的结果数组都写成 `samples/hits/collections`。

实际返回：

- `list_collections` 返回 `{"collections": [{"name", "row_count", "fields"}]}`，没有顶层 `collection`。依据 `app/milvus_admin.py` 第 48–63 行。
- `sample_collection` 返回 `{"collection", "samples"}`。样本里向量被收成 `vector_dimension` 和 `vector_preview`。依据第 89–113 行。
- `search_collection` 返回 `{"collection", "query", "hits"}`，命中元素是 `leaf_id` 和 `score`。依据第 139–146 行。Excel 没有 `query`。

接口总清单的“输出内容”也沿用了这组含糊名字。后续若按字段表解析 Milvus 管理响应，会找不到实际键。

### GA-02　P1　任务读取和取消的响应体被写成 `{task: Task}`

`GET /tasks/{task_id}` 和 `POST /tasks/{task_id}:cancel` 返回 `Task.wire()`，顶层字段是 `id`、`contextId`、`status`、`artifacts`。依据 `app/a2a/router.py` 第 121–131 行和第 149–156 行，以及 `app/a2a/models.py` 第 124–141 行。

`POST /message:send` 才返回 `{"task": Task}`。依据 `SendMessageResponse.wire`，`app/a2a/models.py` 第 144–152 行。

Excel 把读取和取消的唯一出参写成 `task`。`message:send` 和 `message:stream` 在字段明细中没有出参行。流式成功帧是 `task`、`statusUpdate` 或 `artifactUpdate` 三选一，依据 `StreamEvent`，同文件第 171–185 行。接口总清单把读取和取消的输出写成 “Task”，这一层是对的，但字段明细与之矛盾。

### GA-03　P1　入库响应少了 `skipped_by_status`

`ingest_reviewed` 固定返回 10 个键：`status`、`approved`、`skipped`、`skipped_by_status`、`inserted`、`updated`、`unchanged`、`milvus_upserted`、`generated_leaf_ids`、`leaf_count`。依据 `app/ingest.py` 第 220–231 行。

字段明细只有 9 个出参，没有 `skipped_by_status`。`skipped` 只是各复核状态跳过数之和，不能代替分类明细。

### GA-04　P1　检索命中的元素字段没有进入字段表

`search_leaves` 的顶层确实是 `keyword` 和 `vector`。每个元素由 `LEAF_COLUMNS` 的 15 列加上 `path`、`score` 组成。依据 `app/retrieval.py` 第 25–41 行和第 131–135 行。

字段明细只登记了两个数组，没有元素字段。报告正文的 ISSUE-002 已经指出文档与这 15 列不一致，但 Excel 没有把源码中的 15 列加 `path`、`score` 记成检索契约。只看字段表时，检索响应仍然不可用。

现行叶子的 23 个字段名是齐的。这些字段以及入库统计、问答嵌套字段的类型被写成 `array/object/string` 或 `integer/string`，不能当作类型契约。类型问题单独记为 GA-07。

### GA-05　P1　`object_ids` 被写成进入本体路径

报告第 4 节写：“`ontology_pack` 和 `object_ids` 会进入本体路径”。

实际调用是：

- `adapt_worker` 和 `invoke_agent` 把 `entities.object_ids` 传给 `answer_question`。依据 `app/a2a/adapter.py` 第 107–120 行、`app/agent_invoke.py` 第 58–69 行。
- `answer_question` 用它调用 `preflight_query`，并放进图 state 和 `configurable`。依据 `app/query.py` 第 604–621 行。
- `path_ontology` 只把 `ontology_pack` 传给 `run_path1`。依据 `app/agent_graph.py` 第 102–116 行。
- `run_path1` 没有 `object_ids` 参数。依据 `app/ontology.py` 第 130–135 行。
- 图路由不读取 `preflight`。因此 `object_ids` 目前既不参与路径 1，也不改变检索结果。

`docs/接口说明.md` 第 284 行写的是“接收后不参与检索”，与源码相符，与核查报告这句不符。`ontology_pack` 会进入路径 1，这半句可以保留。

### GA-06　P1　`actor.user_id` 被写成进入业务调用

`validate_worker_input` 要求 `actor.user_id` 为非空字符串。`TaskService.submit` 把它取成 `_actor` 后丢弃，只把 `trace_id` 交给任务库。依据 `app/a2a/service.py` 第 118–129 行。

`adapt_worker._answer` 调用 `answer_question` 时只传问句、`ontology_pack` 和 `object_ids`。依据 `app/a2a/adapter.py` 第 107–120 行。`answer_question` 的参数列表没有用户字段，依据 `app/query.py` 第 582–591 行。工人入口同样不把 `user_id` 传进问答，只在响应里回传任务标识，依据 `app/agent_invoke.py` 第 64–86 行。

因此同义字段对照中的“当前仅参与校验和业务调用”，以及 ISSUE-004 的“进入适配和业务调用”，都多写了业务调用。准确说法是：请求里校验该字段，不传入问答函数，也不写入 SQLite 或 Artifact。

### GA-07　P2　多数字段的类型列是联合占位，不是实现类型

叶子 23 列都写成 `array/object/string`。入库计数字段写成 `integer/string`。问答的 `output.answer_status`、`paths_used`、`citations` 等写成 `object/string/array`。字段名大体能对上实现，类型列不能用于生成客户端或做联调断言。

问答信封本身的 `status`、`speech`、`output`、`cards` 类型是分开写的，这几行可以保留。

### GA-08　P2　工人响应在两张表之间不一致

`invoke_agent` 始终返回 `progress: {}` 和 `remote: {}`。依据 `app/agent_invoke.py` 第 77–87 行。字段明细有这两项。接口总清单的输出内容只写到 `cards`，没有 `progress` 和 `remote`。

### GA-09　P2　`historyLength` 目前不改变任务体

读取接口会解析 `historyLength`。`as_task` 构造 `Task` 时不填 `history`。依据 `app/a2a/service.py` 第 291–306 行。`Task.wire` 在没有历史时去掉该字段，依据 `app/a2a/models.py` 第 133–141 行。报告只把它写成可选查询参数，没有说明当前响应不会因此出现 `history`。

### GA-10　P2　部分调用方是推断，未标待确认

`web/brain.html` 实际请求 `/health`、`/ready` 和 `POST /v1/agent/safety_experience_kb/invoke`。A2A 由大脑调用来自《定格开发基线》和 A2A 设计，不是本仓库里的调用点。

入库、叶子读取、知识检索、知识问答和 Milvus 管理没有仓库内业务调用方。报告把它们写成“运维/知识库维护”或“独立业务”。核查指令要求无法由源码或既有契约确认的调用方标为待确认。基线说明了这些入口的用途，但没有确认仓库外的具体调用系统。

### GA-11　P2　版本标识和早期 JSON 已过期

`02_源码核查报告.md` 写当前提交为 `474f968`。审核时 HEAD 是 `42c574f`，该提交把报告、Excel 和指令文件一起纳入版本库。业务源码没有变，所以实现结论仍指向同一份代码，但版本句本身不准确。

`当前仓库接口源码核查.json` 仍写指令文件为 0 字节、`instruction_file_status` 为“空文件”。当前指令文件已有内容，并随 `42c574f` 入库。该 JSON 是更早一次扫描的快照，不能再用来判断指令是否为空。

### GA-12　P2　协议事件被写成业务进度

工人 `progress` 固定为 `{}`。A2A 产物里的 `progress` 固定为 `link=""`、`milestone=""`、`percent=0`。SSE 提供的是任务帧、产物帧和状态帧，不是逐步百分比。

形态字典将“进度·步骤”写成“支持 A2A”。这把协议层事件当成了业务进度能力。另外，幂等重放时流只发送 task 帧，不是每次都有 artifactUpdate 和 statusUpdate。

### GA-13　P2　检索接口对单字问句的行为未写入契约

`KnowledgeSearchRequest.query` 只要求至少一个字符，路由本身不再判断长度。关键词检索在去掉空白后不足两个字符时返回空列表，依据 `app/retrieval.py` 第 141–143 行。Milvus 管理检索则在路由层对去空白后不足两个字返回 400，依据 `app/main.py` 第 111–112 行。字段表没有区分这两处。

### GA-14　P2　范围外状态在报告第 3 节的措辞容易读错

第 3 节写“范围外问题进入 `out_of_scope`”。实现里顶层 `status` 仍是 `completed`，`out_of_scope` 在 `output.answer_status`。第 4 节的 A2A 映射写对了。只读第 3 节时，可能把顶层状态误认为 `out_of_scope`。

### GA-15　P3　就绪状态的判定条件比字段展示更窄

`/ready` 的 `status` 只看 `settings.llm_configured`：已配置为 `ready`，否则为 `degraded`。`kingbase_configured`、`milvus_configured` 和 `ontology_adapter` 只是并列展示，不参与 `status`。依据 `app/main.py` 第 27–37 行。报告写了“返回配置状态，不主动连接数据库”，没有写 `status` 的单一条件。

### GA-16　P3　状态机比适配器多允许一种终态组合

`apply_finish` 允许 `TASK_STATE_COMPLETED` 配上产物状态 `need_clarify`。依据 `app/a2a/machine.py` 第 33–36 行。默认适配器不会发出这个组合，它把 `need_clarify` 映射到 `TASK_STATE_INPUT_REQUIRED`。报告描述的是适配器路径，没有把这个枚举组合写成已实现业务。这不是缺陷认定，只是状态表还可以补一句“状态机允许、当前适配器不产生”。

以下内容核对后不列为缺陷：

- 路由数量、方法、路径和默认挂载前缀。
- ISSUE-001、ISSUE-002、ISSUE-003 对已知缺口的记录。
- 单进程 SQLite 启动回收的 RISK-005。这是部署约束，报告没有把它写成功能错误。
- 外部平台接口没有被当成本服务契约。
- `app/` 与 `tests/` 在梳理提交中没有被修改。

## 6. 每个问题的源码依据和影响范围

| 编号 | 依据 | 影响范围 |
| --- | --- | --- |
| GA-01 | `app/milvus_admin.py` 第 48–63、89–113、139–146 行；Excel `字段明细` 中三个 Milvus 路径的出参 | Milvus 管理联调和字段解析 |
| GA-02 | `app/a2a/router.py` 第 121–156 行；`app/a2a/models.py` 第 124–185 行 | 大脑读取任务、取消任务、发送与流式响应的解析 |
| GA-03 | `app/ingest.py` 第 220–231 行；Excel 入库出参 9 行 | 入库结果核对，尤其是按复核状态查看跳过原因 |
| GA-04 | `app/retrieval.py` 第 25–41、131–135、212–216 行 | 检索结果解析；与 ISSUE-002 的文档差异叠加 |
| GA-05 | `app/query.py` 第 180–201、582–621 行；`app/agent_graph.py` 第 102–116 行；`app/ontology.py` 第 130–135 行 | 后续 LangGraph 若以为 `object_ids` 已经进入路径 1，会漏接这条链路 |
| GA-06 | `app/a2a/service.py` 第 118–129 行；`app/a2a/adapter.py` 第 94–120 行；`app/query.py` 第 582–591 行；Excel 同义字段对照“用户身份”行 | 审计字段、用户追溯和 ISSUE-004 的联调结论 |
| GA-07 | Excel `字段明细` 的类型列；对照 `app/leaf_schema.py` 第 15–39 行和 `app/ingest.py` 第 220–231 行 | 由字段表生成的类型约束 |
| GA-08 | `app/agent_invoke.py` 第 77–87 行；接口总清单与字段明细 | 工人信封是否包含空进度和空 remote |
| GA-09 | `app/a2a/service.py` 第 291–306 行；`app/a2a/models.py` 第 133–141 行 | 断流后的任务读取是否期待历史消息 |
| GA-10 | `web/brain.html` 对三个路径的 `fetch`；其余入口无仓库内调用点 | 调用方不能直接写成已确认的外部系统 |
| GA-11 | `git rev-parse HEAD` 与 `git diff --name-status 474f968..HEAD`；JSON 的 `instruction_file_status` | 复查时的版本锚点，不影响当前业务字节 |
| GA-12 | `app/agent_invoke.py` 第 84 行；`app/a2a/adapter.py` 第 23、171–178 行；`app/a2a/service.py` 第 264–277 行 | 把 SSE 当成业务进度，或以为重放流也有终态帧 |
| GA-13 | `app/main.py` 第 40–42、122–126、111–112 行；`app/retrieval.py` 第 141–143 行 | 单字检索的状态码和空结果 |
| GA-14 | `app/query.py` 第 564–568、506–507 行；报告第 3 节与第 4 节 | 范围外结果的顶层状态 |
| GA-15 | `app/main.py` 第 27–37 行 | 就绪探针是否代表金仓和 Milvus 可用 |
| GA-16 | `app/a2a/machine.py` 第 33–36 行；`app/a2a/adapter.py` 第 138–140 行 | 状态机允许组合与适配器实际组合的差别 |

## 7. 必须修正的梳理文档内容

修正对象是梳理文档和 Excel，不是业务源码。修正后需要重新做 Gate A。路由总清单的 20 条可以保留。

1. 改 `02_源码核查报告.md` 第 4 节：`ontology_pack` 进入路径 1；`object_ids` 只进入 `preflight_query` 和图的 configurable，路径 1 和检索都不读取它。
2. 改同义字段对照的“用户身份”行、报告第 4 节和 ISSUE-004：`actor.user_id` 只做请求校验，不进入 `answer_question`，不写入任务表或 Artifact。
3. 按 `milvus_admin.py` 重写三个 Milvus 接口的出参。集合列表的数组名是 `collections`；抽样是 `samples`；向量检索是 `query` 和 `hits`，命中只有 `leaf_id`、`score`。删除 `samples/hits/collections` 这个合并字段名。
4. 重写 A2A 出参。`message:send` 的体是 `{"task": Task}`。`message:stream` 的帧是 `task`、`artifactUpdate`、`statusUpdate` 之一。`GET /tasks/{task_id}` 和取消接口的体就是 `Task`，顶层不是 `task`。
5. 入库出参补上 `skipped_by_status`。
6. 检索出参在 `keyword`、`vector` 之下列出 `LEAF_COLUMNS` 的 15 个字段以及 `path`、`score`。不要把叶子读取的 23 个字段抄进检索命中。
7. 报告第 3 节改为：范围外时顶层 `status` 仍是 `completed`，`output.answer_status` 为 `out_of_scope`。

## 8. 非阻断性建议

- 把叶子、入库统计和问答嵌套字段的类型写成源码中的实际类型，替换联合占位。
- 接口总清单的工人输出补上 `progress` 和 `remote`。
- 标明 `historyLength` 目前不产生 `history`。
- 对没有仓库内调用点、基线也没有点名外部系统的入口，调用方写“待确认”，并保留基线中的用途说明。
- 把报告中的提交号改为实际交付提交；JSON 若继续作为证据，应改掉“指令文件为空”的状态，或明确标注为早期快照。
- 形态字典把 A2A 进度改成“协议事件和固定空进度”，并注明幂等重放只有 task 帧。
- 补上单字检索返回空列表、`/ready` 的 `status` 只依赖 LLM 配置、状态机额外允许 `COMPLETED` + `need_clarify` 这三句边界。

这些建议不改变已经核对正确的路由清单。已知业务缺口 ISSUE-001 已经记录清楚，不因为澄清尚未实现而单独阻断。

## 9. 最终审核结论

**FAIL**

路由基线可信：20 个注册入口、方法、路径、默认前缀、A2A 五个接口的主流程、任务状态主路径、幂等、SSE 主顺序和持久化表，与当前源码一致。本次复跑 149 项测试通过。梳理过程没有修改 `app/` 或 `tests/`，也没有把外部平台接口写成本服务契约。

字段基线还不可信。Milvus 响应键、任务读取和取消的响应形状、入库的 `skipped_by_status`、检索命中字段，以及 `object_ids`、`actor.user_id` 的去向，在 Excel 或核查报告中有确定错误。这些内容会直接影响后续联调和 LangGraph 接线，必须先修正梳理文档，再重新审核。

本次审核到此停止，不修改上述梳理错误，也不进入业务开发。
