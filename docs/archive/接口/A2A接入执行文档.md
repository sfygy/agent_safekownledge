> 原件位置沿革：docs/A2A/ 为历史路径，调整副本与初建接口说明现同置于此，原协议见[契约登记](../../契约/README.md)。

# A2A 接入执行文档

本文件是 [docs/A2A/A2A接入执行文档.md](A2A接入执行文档.md) 的调整副本。它记录安全经验知识智能体作为 A2A 服务端的执行状态，以及这次按 [A2A 1.0 稿](../../契约/大脑与智能体交互协议/（旧）大脑接入异构智能体接口标准_A2A1.0稿.md) 调整后的口径。

工作规则见 [A2A接入开发指令.md](A2A接入开发指令.md)，模块和状态见 [A2A接入设计.md](A2A接入设计.md)。`docs/A2A/` 中的三份原文保留，后续实现以本目录为准。

## 调整说明

本目录是 A2A 1.0 口径。`docs/A2A/` 保留原文，不再作为实现依据。

适配层、内存状态机、SQLite 任务存储、协议模型、名片组装、五个接口和独立验收客户端已按本目录对齐。默认问答调用 `adapt_worker` 和现有 `answer_question`。进程启动会打开任务库并回收中断任务。

约束：

- 本仓库是厂家服务端。租约、熔断、检查点、节点 7 验收和接口 B 仍属于大脑。
- 知识检索和现有 `/v1` 接口保持原样。
- 一期只启动一个进程。多个 worker 共用 `data/a2a_tasks.sqlite` 时，启动回收会把其他进程正在执行的任务写成失败。
- 已对齐的适配层、状态机、SQLite 存储、协议模型、错误体和五个接口按代码书写。知识检索实现保持原样，路由只调用它。
- 1.0 稿第 11 节仍开放、且不影响本服务编码的事项，留在设计第 2 节已经写下的决定里，不另发明一套接口。

本目录三份文件的分工：指令写必须遵守的服务行为，设计写模块和状态迁移，本文件写已经做到哪里。

## 当前状态

更新时间：2026-11-27

当前工作节点：第 7 节点已完成。本目录计划内的服务端工作结束。

| 节点 | 内容 | 状态 |
| --- | --- | --- |
| 1 | 现有架构、接口契约和差异分析 | 已完成。后续口径改按 1.0 稿 |
| 2 | 模块、协议模型和任务存储设计 | 已按 1.0 稿修订到本目录设计 |
| 3 | Agent Card、Message、Task、Artifact、错误体 | 已完成模型、名片组装和错误体 |
| 4 | 五个接口和 SSE | 已挂载。首帧在执行前发出。终态和 `INPUT_REQUIRED` 后关流 |
| 5 | 业务适配 | 已接到路由。默认执行调用 `adapt_worker`。`need_clarify` 仍是 `TASK_STATE_INPUT_REQUIRED`，范围外仍是 `need_delegate` |
| 6 | 状态机、持久化、断流恢复、取消 | 内存状态机和 SQLite 已使用 `TASK_STATE_*`。澄清产物与 `TASK_STATE_INPUT_REQUIRED` 同一次提交。进程启动调用 `recover_interrupted`。取消后的完成结果不回写 |
| 7 | 模拟 A2A Client 端到端验收 | 已完成。`A2AClient` 只走 HTTP。验收注入问答结果，不依赖 KingbaseES |

## 服务端对齐后的行为

下面是本目录相对 `docs/A2A/` 原文、需要实现时遵守的服务行为。

| 主题 | 服务端行为 |
| --- | --- |
| 角色 | 大脑是客户端，本服务是服务端。不回调大脑 |
| 传输 | HTTP+JSON REST，`A2A-Version: 1.0`。不实现 JSON-RPC、gRPC |
| 路径 | 相对 `supportedInterfaces[].url` 的五个接口。不把 `/a2a/rest` 当作协议前缀 |
| 默认调用 | 新建和点卡恢复走 `POST /message:stream`。`POST /message:send` 同样实现 |
| 断流 | 断开不取消。已推送 Artifact 已落库。客户端用 `GET /tasks/{id}` 读取。不实现 SubscribeToTask |
| 幂等 | 同一 `messageId` 返回原任务。点卡和澄清续跑使用新 `messageId`、原 `task.id` |
| 编号 | `task.id` 由本服务生成。信封 `task_id` 不作为任务号 |
| 澄清 | `TASK_STATE_INPUT_REQUIRED`，`data.status=need_clarify`，然后关流 |
| 改派 | `TASK_STATE_COMPLETED`，`data.status=need_delegate`。本服务不调用其他智能体 |
| 完成 | `TASK_STATE_COMPLETED`，`data.status=completed`，`output` 为对象 |
| 名片 | `streaming=true`，`pushNotifications=false`，`extendedAgentCard=false`，`Cache-Control: no-store`。Bearer 的 `securityRequirements` 使用 `schemes` |
| 错误 | `google.rpc.Status`。`TaskNotFoundError` 为 404，`TaskNotCancelableError` 与 `UnsupportedOperationError` 为 400 |
| 排除 | Push、任务列表、Extended Agent Card、订阅、Webhook |

调用方边界沿用设计第 14 节：`lease_seconds`、熔断、`remote.handle`、接口 B 和节点 7 的卡片翻译不进入本服务。

## 与当前代码的差距

对照 2026-11-27 工作区里的 `app/a2a/`。

| 1.0 服务要求 | 代码现状 |
| --- | --- |
| 五个接口和 SSE | 已挂载。`POST /message:stream` 首帧是带 `id`、`contextId` 的 `task`。更新帧带 `taskId`、`contextId`。默认执行调用 `answer_question` |
| 线格式 `TASK_STATE_*` | 已实现：`TaskState` 的值就是协议枚举名 |
| 澄清停在 `TASK_STATE_INPUT_REQUIRED` 并保存产物 | 已实现：`adapt_worker` 返回该状态，`finish` 同一次写入 `status=need_clarify` 的产物 |
| 范围外 `need_delegate` | 已实现：`answer_status=out_of_scope` 时任务为 `TASK_STATE_COMPLETED`，`delegate_to` 取 `suggest_intent` |
| `card_reply` 拒绝进入问答 | 已实现，抛出 `WorkerInputError` |
| 完成态缺少对象 `output` | 已收成 `worker_failed` |
| 同一 `messageId` 不第二次执行 | SQLite 以 `message_id` 为主键。新连接读到的是已提交任务 |
| 取消后丢弃迟到的完成结果 | SQLite 在同一事务里保留已提交 Artifact，并丢弃取消之后的 `finish` |
| 重启回收 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING` | `app/main.py` 启动时调用 `recover_interrupted` |
| 第一帧前持久化、Artifact 先于推送 | 已实现。另一个连接在首帧之后、执行之前读到 `TASK_STATE_WORKING`。`artifactUpdate` 使用已经提交的 Artifact |
| 名片、版本头、Bearer、错误体 | 已接到路由。拉名片不校验版本。四个任务接口要求 `A2A-Version: 1.0`。配置令牌后先鉴权再查任务 |

`TASK_STATE_*` 和“澄清产物与 `TASK_STATE_INPUT_REQUIRED` 同一次写入”已经落在 `adapt_worker`、`TaskMachine.finish` 和 `SqliteTaskStore.finish`。路由默认调用 `adapt_worker`。范围外仍是 `need_delegate`，澄清仍停在 `TASK_STATE_INPUT_REQUIRED`。独立客户端已按开发指令第六节验收。

`tests/test_a2a_adapter.py`、`tests/test_a2a_machine.py` 和 `tests/test_a2a_store.py` 锁定上表里已经实现的行为，包括范围外、失败文本、取消后丢弃、澄清停在 `TASK_STATE_INPUT_REQUIRED`，以及重启后仍能读到 Artifact。

## 后续实现入口

设计第 15 节是实现顺序。进入路由前的复核点：用 1.0 稿第 2、4.2、6、7、12 节核对五个路径、Part、第一帧、`INPUT_REQUIRED` 关流、GET 返回已落库 Artifact，以及错误体。

完成标准：

- 名片和五个接口符合开发指令第四节、第六节。
- 断开原流之后，`GET /tasks/{id}` 返回同一 `task.id` 和最后一份完整 Artifact。
- 澄清请求得到 `TASK_STATE_INPUT_REQUIRED` 和 `need_clarify`；下一次新 `messageId` 在同一任务上继续。
- 同一个 `messageId` 的第二次请求不调用第二次问答。
- 现有知识问答测试和 `tests.test_agent_invoke` 仍通过。

适配层和状态机的对齐结果记在第五、第六节点。五个接口记在第四节点。路由已改走真实问答。独立客户端记在第七节点。本目录计划内的服务端工作结束。

## 已完成工作的记录

### 第一节点

已核对 `app/main.py`、`app/agent_invoke.py`、`app/agent_graph.py`、`docs/接口说明.md`。当时的结论仍然有效：问答图是一次无检查点执行；A2A 任务层放在问答外面；现有入口没有 A2A `messageId`、Artifact 和 SSE。

当时记录的可复用入口：

- `app.query.answer_question`
- `app.agent_invoke` 的业务载荷转换
- `app.agent_graph.get_agent_graph`
- 现有 `output`、`speech`、`status`、`cards`

当时的全量测试记录：`.\\.venv\\Scripts\\python.exe -m unittest discover -s tests -q` 共 70 项，68 项通过，2 项依赖 KingbaseES 容器。不依赖该容器的 41 项通过。该记录属于 2026-11-26，不是本次文档调整的验证。

### 第二节点

模块划分、SQLite、公开拉名片、四个任务接口的 Bearer、`returnImmediately` 的缺省等待、`contextId` 不一致返回 400、取消后丢弃同步问答结果、重启回收和 `google.rpc.Status` 错误体，已收进本目录设计。这些决定和 1.0 稿没有冲突，继续有效。

原文设计里的两处服务行为已在本目录改掉：同一 `messageId` 的工作中重连不再作为断流恢复手段；名片的 `securityRequirements` 改为 1.0 稿中的 `schemes` 结构，并写上 `extendedAgentCard=false`。

### 第三节点

`app/a2a/models.py`、`app/a2a/errors.py` 和 `app/a2a/card.py` 提供 1.0 线格式对象。没有新增路由，没有改问答。

已落地的行为：

- Part 恰好包含 `text`、`raw`、`url`、`data` 之一。旁边的未知字段不进入输出。`raw` 是 base64，解码后不超过 2 MiB。
- `role=user`、`state=working` 拒绝。任务状态使用 `TASK_STATE_*`。
- 入站消息至少一个 `mediaType=application/json` 的 `data` Part。`card_reply` 在校验阶段拒绝。空 `taskId` 按省略处理。`returnImmediately` 缺省保持缺省。
- 服务端状态消息带 `messageId`、`taskId`、`contextId` 和恰好一个 `text` Part。
- 流事件恰好包含 `task`、`statusUpdate`、`artifactUpdate` 之一。Artifact 不输出 `append`、`lastChunk`。`historyLength` 缺省或为 0 时，任务输出不带 `history`。正数取最近的这么多条；负数拒绝。
- 名片含 `supportedInterfaces`、`extendedAgentCard=false` 和 skill `description`，没有顶层 `url` 和顶层 `protocolVersion`。配置 Bearer 时 `securityRequirements` 使用 `schemes`，令牌不进入名片。响应头常量是 `Cache-Control: no-store`。
- 错误体含 `error.code`、`error.status`、`error.message` 和 `google.rpc.ErrorInfo`。`TASK_NOT_FOUND` 为 404，`TASK_NOT_CANCELABLE` 为 400。`reason` 不带 `Error` 后缀。

`A2A_PUBLIC_URL` 的默认值是 `http://127.0.0.1:8000`。交付时记录 `tests.test_a2a_models` 13 项通过。

### 第四节点

`app/a2a/router.py`、`events.py`、`auth.py` 和 `service.py` 挂上五个接口。`app/main.py` 启动时打开 SQLite 并调用 `recover_interrupted`。没有改 `answer_question`，也没有改现有 `/v1` 接口。

已落地的行为：

- `GET /.well-known/agent-card.json` 公开，响应头 `Cache-Control: no-store`。挂载前缀取 `A2A_PUBLIC_URL` 的路径。
- 四个任务接口要求 `A2A-Version: 1.0`。内容类型不符、参数不符、上下文不符分别返回对应的 `google.rpc.Status`。配置 Bearer 时先鉴权，401 不带任务号。
- 新消息先提交 `TASK_STATE_SUBMITTED`，再提交 `TASK_STATE_WORKING`，然后发送第一帧。第一帧含 `id`、`contextId` 和带 `messageId` 的 `ROLE_AGENT` 状态消息。
- 假执行返回固定完成态。`artifactUpdate` 在 Artifact 提交之后发送，并带 `taskId`、`contextId`。终态或 `TASK_STATE_INPUT_REQUIRED` 的状态帧之后关闭流。
- `POST /message:send` 的响应体是 `{ "task": ... }`。缺省等待终态或 `TASK_STATE_INPUT_REQUIRED`；显式 `returnImmediately=true` 在 `TASK_STATE_WORKING` 后返回。等待超时返回 504，任务继续。流式忽略该字段。
- 同一个 `messageId` 不第二次执行。`TASK_STATE_INPUT_REQUIRED` 接受新的 `messageId`。上下文不一致返回 400，任务不变。
- 取消写成 `TASK_STATE_CANCELED`，状态消息是「任务已取消」。之后的完成结果不回写。再次取消返回原任务。
- 进程启动把残留的 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING` 写成失败，并留下 `interrupted_by_restart`。

交付时记录 `tests.test_a2a_routes` 与 `tests.test_a2a_service` 通过；连同模型、状态机、适配层、存储、`tests.test_agent_invoke` 和 `tests.test_brain_page`，共 71 项通过。

### 第五节点

`app/a2a/adapter.py` 的 `adapt_worker` 已完成工人载荷和问答结果的转换，没有新增路由，没有改 `answer_question`。

已落地的行为：

- 校验 `schema`、`actor.user_id`、`contract` 和 `StepInput`。未登记的 `step_input` 字段忽略。
- `card_reply` 和信封 `task_id` 不进入问答。
- 输出 `lng.station.worker.output/v1`。
- `out_of_scope` 写成 `need_delegate`，任务状态为 `TASK_STATE_COMPLETED`。
- `need_clarify` 的任务状态为 `TASK_STATE_INPUT_REQUIRED`，产物 `status` 为 `need_clarify`。缺少对象 `output` 时写成 `{}`。
- 失败、未知状态和非对象入参按当时的测试收紧。

交付时记录 `tests.test_a2a_adapter` 12 项通过，`tests.test_agent_invoke` 6 项通过。

路由接入：`knowledge_executor` 调用 `adapt_worker`，再由它调用 `answer_question`。没有改检索实现。协议测试可以注入 `fake_executor`，因此不依赖 KingbaseES。正常回答、范围外和澄清都沿用适配层已经定下的状态。

### 第六节点

`app/a2a/machine.py` 的 `TaskMachine` 在内存中实现了：

- 新任务 `begin` 到 `TASK_STATE_SUBMITTED`，`start` 到 `TASK_STATE_WORKING`。`finish` 写入 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED` 或 `TASK_STATE_INPUT_REQUIRED`，并在同一次迁移保存 Artifact。任务状态与产物 `status` 不匹配时拒绝，任务保持 `TASK_STATE_WORKING`。
- 同一个 `messageId` 返回原任务。
- 只有 `TASK_STATE_INPUT_REQUIRED` 接受新的 `messageId`。`contextId` 不一致时拒绝。
- 执行中的另一条新消息拒绝。终态不重新打开。
- 取消立即变成 `TASK_STATE_CANCELED`，之后的 `finish` 丢弃产物，包括迟到的澄清产物。再次取消保持 `TASK_STATE_CANCELED`。已完成或失败不能取消。
- `recover_interrupted` 把残留的 `TASK_STATE_SUBMITTED` 和 `TASK_STATE_WORKING` 写成失败，并附上 `interrupted_by_restart` 产物。`TASK_STATE_INPUT_REQUIRED` 保持不变。

`TASK_STATE_REJECTED` 和 `TASK_STATE_AUTH_REQUIRED` 留在枚举中，没有迁移进入它们。没有 SSE，没有 HTTP 状态码。当时记录 `tests.test_a2a_machine` 12 项通过；连同适配层 12 项和 `tests.test_agent_invoke` 6 项，共 30 项通过。

`app/a2a/store.py` 的 `SqliteTaskStore` 把同一组迁移写进 WAL SQLite。`tasks`、`messages`、`artifacts` 按设计第 8 节建表。`state` 存 `TASK_STATE_*`。每次 `begin`、`start`、`finish`、`cancel`，以及每一个被重启回收的任务，各提交一次。`finish` 写入带 `artifactId` 和 `parts[].data` 的 Artifact。取消写成 `TASK_STATE_CANCELED`，状态消息正文是「任务已取消」；之后的 `finish` 不回写。`Authorization` 和 `bearer` 字段名拒绝写入。默认文件是 `data/a2a_tasks.sqlite`，已加入 `.gitignore`。进程启动还没有调用 `recover_interrupted`。

交付时记录 `tests.test_a2a_store` 11 项通过；连同状态机 12 项、适配层 12 项和 `tests.test_agent_invoke` 6 项，共 41 项通过。

### 第七节点

`app/a2a/client.py` 的 `A2AClient` 只调用名片、`message:stream`、`message:send`、`GET /tasks/{id}` 和取消。没有订阅方法，也不调用知识库。传入 `base_url` 时连接已启动的服务；测试传入进程内的 HTTP 客户端。

`tests/test_a2a_client.py` 按开发指令第六节验收：名片字段和 `Cache-Control: no-store`、Bearer 声明且令牌不出现在名片里、新建流的第一帧是带 `id` 和 `contextId` 的 `task`、终态后关流、缺省 `message:send` 等到完成、显式 `returnImmediately=true` 返回 `TASK_STATE_WORKING`、断开后 GET 仍能读到同一 Artifact 和工作中的任务、同一个 `messageId` 不另开任务、澄清停在 `TASK_STATE_INPUT_REQUIRED` 且 `options[].id` 可对账、新 `messageId` 沿原任务继续、范围外为 `need_delegate`、取消返回更新后的任务、401 不区分任务是否存在、错误体含 `google.rpc.ErrorInfo`。日志含 `agent_id`、`messageId`、`task.id`、`trace_id`、状态和 `reason`，不含令牌。问答结果由测试注入。

未注册的 `POST /tasks/{id}:subscribe` 返回 405，不返回任务流。

交付时记录 `tests.test_a2a_client` 8 项通过；连同路由、服务、模型、状态机、适配层、存储、`tests.test_agent_invoke` 和 `tests.test_brain_page`，共 82 项通过。

## 更新记录

| 日期 | 更新内容 |
| --- | --- |
| 2026-11-26 | 原文执行文档完成第一节点盘点和第二节点设计。细节保留在 `docs/A2A/A2A接入执行文档.md` |
| 2026-11-27 | 原文完成业务适配和内存状态机，协议路由未开始 |
| 2026-11-27 | 本目录按 A2A 1.0 稿调整三份副本。澄清改为同一任务上的 `TASK_STATE_INPUT_REQUIRED`；断流恢复改为 GET；名片补齐 `extendedAgentCard` 和 `securityRequirements.schemes`。当时未改代码 |
| 2026-11-27 | 适配层和内存状态机对齐 1.0：`need_clarify` 进入 `TASK_STATE_INPUT_REQUIRED` 并保存产物；状态值改为 `TASK_STATE_*` |
| 2026-11-27 | 增加 `SqliteTaskStore`。任务、消息和 Artifact 按次提交；重启后仍能读到失败 Artifact。未挂到进程启动 |
| 2026-11-27 | `finish` 拒绝任务状态和产物 `status` 的矛盾组合。本智能体的 `need_clarify` 仍进入 `TASK_STATE_INPUT_REQUIRED` |
| 2026-11-27 | 落地协议模型、名片组装和 `google.rpc.Status` 错误体。五个接口仍未挂载 |
| 2026-11-27 | `Task.wire` 的 `historyLength` 改为返回最近的消息，并拒绝负数 |
| 2026-11-27 | 挂载五个接口和 SSE。假执行不调用知识库。进程启动回收中断任务 |
| 2026-11-27 | `message:send` 的等待改到线程中。SSE 在返回前启动执行，断开不停止这次问答。失败时写入短句。一期写明单进程 |
| 2026-11-27 | 五个接口的默认执行改为 `adapt_worker`。范围外和澄清沿用已有状态 |
| 2026-11-27 | 增加独立 HTTP 客户端，按开发指令第六节验收。不订阅，不依赖 KingbaseES |
