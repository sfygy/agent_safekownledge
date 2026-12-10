# 新版 A2A 协议迁移差异与一期实施方案

实施记录与联调草案 · LNG-013 · 2026-12-09 · 2026-12-10 并入负责人确认的知识问答续跑模式 · 基线 `feature/a2a-v1-workflow@180677add6d7aac3f69a8fcee073a3a29eec4e50`。

一期在 A2A 边界把旧 `worker.*` 迁移为 `channel.*`，复用现有 HTTP 路由、任务存储、L1/L2 执行和引用生成。对外有答复的每份 Artifact 只有一个 JSON data Part，`data.blocks` 中的每一块均为 `type=text`。文字块限制来自 item 15 的一期决定，交互规范仍列有 20 类内容块。`need_clarify` 和 `need_delegate` 都以纯文字 `TASK_STATE_INPUT_REQUIRED` 停在等人状态，不返回卡片或选项，也不触发自动改派。普通知识问答以临时 A2A Task 承载，`data.task_id` 可为 `null`，`session_id` 只做会话关联；补充和澄清在同一 Task 内以纯文字等待，用户补充沿用原 `taskId`/`contextId` 并换新 `messageId`，断流或重启后用 Get 恢复，成功后进入 `COMPLETED`，不改为只带 `session_id` 的独立请求。第一阶段已实现服务端，第二阶段已迁移客户端、工作台和本地探针，补充阶段已对齐部署前缀和 `need_delegate` 状态映射。目标大脑登记、网关部署和节点 6/7 验收待开展。

## 1. 依据与实施范围

| 引用 | 本地来源 |
| --- | --- |
| N | [新版 A2A 接口标准](../../../architecture/大脑与智能体交互协议/（新）大脑接入异构智能体接口标准_A2A1.0稿.md) |
| O | [旧版 A2A 接口标准](../../../architecture/大脑与智能体交互协议/（旧）大脑接入异构智能体接口标准_A2A1.0稿.md) |
| I | [大脑接入异构智能体交互规范](../../../architecture/大脑与智能体交互协议/大脑接入异构智能体交互规范.md) |
| C | [智能体名片接口与名片说明填写模板](../../../architecture/大脑与智能体交互协议/智能体名片接口与名片说明填写模板.md) |
| L | [现行 L2 A2A 接口说明](智能大脑与安全知识智能体A2A接口说明.md) |
| Codex | Orca item 15 e110、已完成评审 `ctx_fef0dc9ada87` |
| Claude | `C:/Users/10650/AppData/Local/Temp/lng013_a2a_protocol_review_20261209.md`，142–221 行记录 P0/P1，225–236 行列确认事项。该报告部分源码路径写作 `app/a2/a2a/`，本文以此基线的 `app/a2a/` 为准。 |

- **真实联调条件**。大脑组需确认第 6 节的对接项。业务办理需要大脑提供有效的 `scene`、`step_id`、`step_label`。目标环境验收需要接口地址、登记身份、鉴权与权限、办公网连通条件和节点 6/7 操作及取证权限。
- **已实现范围**。五条 REST、Agent Card、普通会话问答的临时 A2A Task、文字追问及续跑、幂等和取消、完整产物及 Get 恢复、本地工作台文字显示。工作台从服务端注入的 `A2A_PUBLIC_URL` 路径前缀请求 Agent Card、健康检查、Send、Stream 和 Get，根路径与带路径前缀的部署都有测试。服务识别非空业务号，待登记模板后开展任务视图映射。文件引用按入参结构校验，当前服务返回不支持附件消费。
- **排除项**。确认卡及回传字段 `card/card_reply`、需要人点选的交互、`handoff` 和自动改派、多智能体接力、多媒体内容提取与展示、非文字业务块、任务内二次授权、Push、Extended Card、List/Subscribe、JSON-RPC 和反向回调。`need_delegate` 不走改派，以 `TASK_STATE_INPUT_REQUIRED` 和纯文字状态消息结束本轮；改派的后续通道契约仍待大脑组。
- **交付物**。工作树包含 A2A 边界、客户端、工作台、探针和脱敏测试夹具。第 8 节记录实现及本地证据。L1 reporter、`StepInput`、L2 TaskPlan/ExecutionFact、重试降级、安全控制及内部引用契约沿用现有实现。

## 2. Agent Card 与五条 REST

路径相对于登记的 HTTP+JSON 接口基址，名片发现另需核对有部署前缀时的域名根路径。本地工作台由服务端注入 `A2A_PUBLIC_URL` 的路径前缀，按同一前缀请求 Agent Card、健康检查、Send、Stream 和 Get；带前缀部署另在路由层提供同一前缀下的健康检查。当前路由与版本、Bearer 检查可复用（`app/a2a/router.py:49–166,227–235`，`app/a2a/card.py:12`）。目标网关是否另在域名根暴露名片仍需实测。

| 方法与路径 | 一期约定 | 来源 |
| --- | --- | --- |
| `GET /.well-known/agent-card.json` | 启动或登记变更时拉取。请求带 `Cache-Control: no-store`。公开发现可无密钥，若内网要求鉴权，由注册表 `auth_ref` 指定。返回 JSON。 | N 108–119，C 7–15 |
| `POST /message:send` | 非流下发及续跑，返回 JSON `{"task":…}`。流式操作不受支持时沿用同一消息，传 `configuration.returnImmediately=true`，随后按返回的 Task ID 查询。大脑默认走 Stream。 | N 68–72、276–322，P1-4 |
| `POST /message:stream` | 流式下发/续跑。请求 `Accept: text/event-stream`，成功响应 `Content-Type: text/event-stream`。首帧是带 `id/contextId` 的 Task。 | N 367–388、415–442 |
| `GET /tasks/{id}` | 按 A2A Task ID 取 Task 快照及已持久化 Artifact。可带 `historyLength=0`。用于远程通道恢复。 | N 459–474 |
| `POST /tasks/{id}:cancel` | 节点 7 终止闸持有句柄时调用，请求体可空或 `{}`，成功返回更新后的 Task。 | N 478–487 |

REST 携带 `A2A-Version: 1.0`，有 JSON 请求体的操作使用 `Content-Type: application/json`。受保护操作通过 `Authorization: Bearer {key}` 认证，密钥只在 HTTP 头传送。网关须实测公共名片的版本头及鉴权例外（N 51–52、278、375、383，C 9–15）。

名片填写 `name/description/version`、`supportedInterfaces[].url/protocolBinding/protocolVersion`（`HTTP+JSON`、`1.0`）、`capabilities.streaming=true`、`pushNotifications=false`、`extendedAgentCard=false`、Bearer 的 `securitySchemes/securityRequirements`、实际支持的 `defaultInputModes/defaultOutputModes` 和探活 `skills`。顶层 `version` 是智能体版本。顶层 `description` 写安全知识问答的业务域、值班员常用问法和边界，包括不接设备控制、不写 DCS。大脑按顶层描述选人，技能只用于探活。至少声明 `application/json`，仅另行声明实际支持的 MIME。名片变化不重绑运行中的 Task。版本、接口与鉴权检查失败需打标或按新版规则熔断（N 110–119，C 15–105）。

## 3. 入站迁移与内部映射

Message 使用 `ROLE_USER`，`parts` 恰好一项，该项为 `{"mediaType":"application/json","data":{…}}`。文字和文件引用均在该 `data` 内。`InboundMessage` 校验单 JSON data Part，`ChannelInput` 校验外部字段和 schema。旧的 text/url/raw Part、Base64 和二进制载荷退出本期 Profile（N 129、141–184，I 71–136）。

| 旧 `lng.station.worker.input/v1` | 新 `lng.station.channel.input/v1` | 进内部边界后的处理 |
| --- | --- | --- |
| `schema` | `schema` 固定为新版值 | 外部入口按 schema 精确校验。内部模型照旧。 |
| `trace_id` | 无对应字段 | 由本地请求链路生成或关联日志。 |
| `actor.user_id/role/org` | `user_id` | `user_id` 映射本轮 actor；账号权限由大脑在下发前核验。旧角色和组织字段退出外部请求。 |
| `contract.intent/constraints/entity_binding/risk_level` | 无对应字段 | 按登记能力和本地策略执行。输入文字不能覆盖现有安全约束。 |
| `step_input.question` 或旧场景自由文本 | `text`，缺省语义为 `null` | 有效非空文本映射 `StepInput(mode="answer", question=text)`，沿用默认 `entities/ontology_pack`；`question_type/prior_turn` 由内部既有路径决定。大脑只传本轮文字。 |
| `step_input.images` 等场景素材 | `file[]`，缺省 `[]`；元素 `url/mediaType/filename` | 入参模型校验字段及 HTTP(S) URL。适配层对非空素材返回不支持，含文字的混合请求也如此。空文本且无可消费输入按参数错误处理。办公网签名及访问验证随素材能力启用。 |
| 平台信封业务号、会话及来源 | `task_id/session_id` | `data.task_id` 键始终存在。普通会话问答创建临时 A2A Task，业务号可为 JSON `null`。业务办理用非空业务号。绑定并原样回显收到的值。`session_id` 无来源用空字符串，只作关联日志，不作为续跑的通道键。参与人和来源会话可随轮次变化。 |
| A2A 包络中的任务与消息 | `message.taskId/contextId/messageId` | 新建省略 `taskId`，续跑携带原 A2A ID。可省略 `contextId` 由服务端推断，传入时须与 Task 一致。 |

新版可见素材清单为 JPEG/PNG、PDF、CSV、纯文本、Markdown；实际下发还须满足名片声明，WebP、音频见第 6 节。若以后启用某种素材，签名 URL 拉取失败应形成该轮失败。（O 189–236，N 162–184、312–319，`app/agent_invoke.py:18–47`，`app/a2a/adapter.py:130–196`，`app/l2/executor.py:160–249`）

### 3.1 知识问答续跑模式（负责人已确认）

普通知识问答不并入业务任务视图，但仍以 A2A Task 承载，保证补充、澄清和恢复都在同一通道内完成。

| 环节 | 一期约定 |
| --- | --- |
| 首次问答 | 省略 `message.taskId`，`data.task_id` 保留为 JSON `null`，`data.session_id` 只做会话关联。服务端创建临时 A2A Task，首帧返回 `task.id` 和 `contextId`。 |
| 等待补充/澄清 | 需要补充或澄清时，同一 A2A Task 暂停为 `TASK_STATE_INPUT_REQUIRED`。追问只写在 `status.message.data.text`，以纯文字下发；不发 `confirm`/`clarify` 卡，不返回 `options`。`need_delegate` 同样只发纯文字状态消息，见第 4 节。 |
| 用户补充 | 保留原 `taskId` 和 `contextId`，生成新的 `messageId`，以同一 Task 继续下发。服务端只在原 Task 处于 `TASK_STATE_INPUT_REQUIRED` 时接受，继续读取该 Task 已持久化的上下文；`contextId` 传入时必须与任务一致。 |
| 断流或重启后的恢复 | 用 `GET /tasks/{id}` 取回已持久化的状态和 `artifacts[]`；`INPUT_REQUIRED` 任务在重启后保留，可继续 Get 或按上表续跑。 |
| 完成 | 补充完整并给出答复后，同一 Task 进入 `TASK_STATE_COMPLETED`；临时任务可在业务号为 `null` 的情况下关闭。 |

- 续跑不得改成只带 `session_id`、不带原 `taskId` 的独立请求。这样会丢失已持久化上下文，也会把一次问答拆成两条通道。
- 新版标准 §0.1 写“会话里的问答不建通道”。临时 A2A Task 是负责人为本服务一期确认的偏差，只用于问答与续跑，不改写业务任务视图。
- 追问文字属于 `status.message`，不占用 `blocks`；成功答复仍遵守第 4.1 节的 `type=text` 约束。

## 4. 出站迁移与节点 7 文本呈现

每份 Artifact 的 `parts` 是单个 `application/json` data Part，`data.schema=lng.station.channel.output/v1`。`blocks` 是该 JSON 内的有序业务数组。一期有答复时应有至少一个文字块，例如 `{"type":"text","style":"body","content":"核对结果……"}`。可选顶层 `text` 给现场短句。业务办理还需 `template.scene/step_id/step_label/artifacts`，使用已登记的模板。普通会话问答的办理记录挂会话，无须填写业务任务视图（N 266，P0-1）。

一期 `type=text` 约束只作用于业务字段 `data.blocks[].type`。新版要求每次 SSE 更新发送完整 Artifact，并以 `Task.artifacts[]` 表达可累计多份的产物列表。Get 返回同样的 Task 结构（N 83、129、236、321、438–439、463）。产物历史保留及多份产物的窗口展示细节待大脑组确认。

### 4.1 一期文字块收敛条款（负责人已确认）

- 供应方可以只实现 `type=text`。本服务端一期只输出这种文字块，不增加其他 block type 的生产或类型支持，其他块也不作为一期服务端输出或验收要求。
- 交互规范里的其余块没有统一文案字段。工作台若收到结构完整、但 `type` 不是 `text` 的块，只把该块的 JSON 原文用纯文本显示，不猜测字段含义，不解析 HTML 或脚本。
- 同一份 Artifact 里已通过校验的 `type=text` 块仍按原序显示。这是窗口降级，不是服务端能力。
- 大脑组只需按上述子集联调；若后续要扩展其他块，另行约定字段和验收。

| 旧 `lng.station.worker.output/v1` | 新版对应与本期处理 |
| --- | --- |
| `schema/status` | 更换 schema。由外层 `Task.status.state` 表达出口，边界保持内部状态判定可用，去除对外的旧 `data.status`。 |
| `output` | 从内部答案、引用与来源选择可显示内容，按顺序生成 `blocks[type=text]`，保留文档名、条款号等引用文字。办理业务用 `template` 填登记步骤和产物引用。 |
| `speech` | 短句可映射至可选 `data.text`，完整可视文字进入 blocks。 |
| `progress` 及 L1 路径、L2 计划/进度产物 | 保留内部结构。按 N 423、438、448，过程进度短句写入 `status.message.data.text`，在线上结构中位于 `status.message.parts[0].data.text`。新业务结果使用完整的 `channel.output/v1` Artifact。过程消息的独立 schema 待大脑组确认。 |
| `options` | `need_clarify` 本期返回 `TASK_STATE_INPUT_REQUIRED` 和状态消息里的文字追问。内部选项保留。新版 `clarify/confirm/form` 交互留待后续。 |
| `delegate_to` | 负责人已确认 `need_delegate` 映射为 `TASK_STATE_INPUT_REQUIRED`。不附 `template`，不返回卡片或选项，不触发自动改派。状态消息以纯文字说明超出问答范围，与 `need_clarify` 共用等人续跑机制，Task 保留可查、可取消。 |
| 新 `task_id` | 从原入站业务号复制。 |

节点 6 下发并记录首帧句柄。节点 7 先验 TaskState、业务号、单 Part、schema、块数组及模板约束，再按 blocks 原序交给窗口渲染，节点 8 按大脑编排投递。文字支持 `body/bullets/numbered/emphasis`；编号步骤按 `steps[].content` 渲染，对 `risk=true` 醒目标识，允许受限 Markdown，禁止原始 HTML 和设备操作按钮。顶层短句与正文分工，重放时按 `artifactId` 去重。按上述收敛条款，非文字块只由工作台转成 JSON 纯文本展示，不记为本服务端的一期验收失败；本智能体正常答复仍只发 `type=text`。节点 7 的验收失败不得触发平台 `finish`，处理口径见 P1-8。（O 240–282，N 190–268、432–451，I 159–192、218–222、357–361，`app/a2a/adapter.py:210–266`，`app/a2a/machine.py:117–196`，Codex）

## 5. TaskState、持久化与恢复

下表省略状态值的 `TASK_STATE_` 前缀。标准的完整状态语义适用于设计评审，text-only 之外的出口按第 6 节门槛处理。

| 状态 | 流和大脑处理 |
| --- | --- |
| SUBMITTED / WORKING | 保持执行。租约到点可断流，本步仍 `running`，厂商继续跑。 |
| INPUT_REQUIRED | 本轮结束流，保留 Task 通道。本期 `need_clarify` 和 `need_delegate` 都以 `status.message.data.text` 纯文字停在 `INPUT_REQUIRED`，不发卡片或 `options`。用户补充时复用原 Task 和 Context，换新 `messageId`；同一 Task 续跑，不接受只凭 `session_id` 的独立请求。下一步用 Get 可恢复状态与产物。标准等人场景的任务窗口卡和平台回执待后续联调。 |
| COMPLETED | 核验产物后对业务任务回执 `finish`，关闭该通道并更新进行中列表。 |
| FAILED / REJECTED / CANCELED | 关流。分别处理本轮失败、拒绝和显式终止；按节点 3 或终止闸路径处理。 |
| AUTH_REQUIRED | 关流并保留句柄。二次授权不进入一期。 |

1. 大脑先记录提交意图和稳定 `messageId`。首帧 Task 持久保存 `remote.handle`（包含远端 Task/Context 标识），同号快照更新状态。服务端事务性地绑定去重记录、Task 和接收消息，同一条重试复用 `messageId` 并返回同一 Task；对同 ID 不同 payload 或不同 Task 绑定拒绝执行，具体错误体见第 6.2 节 P1-13。新一轮续跑复用 Task，换新 `messageId`，`contextId` 若传入必须与原 Task 一致。同 Task 多轮消息的 `taskId`/`contextId`/`messageId` 关联和冲突校验列入第 7.1 节待核验项。首帧前断流尚无句柄时，仅按原消息幂等重试。
2. 按新版要求先持久化每份对外 Artifact，再通过 SSE 的 `artifactUpdate` 发送完整内容，不使用 `append/lastChunk`。使用稳定的 `artifactId`。Get 的 `artifacts[]` 返回已持久化的对外产物，SSE 与 Get 的结果按 ID 归并。参见 P1-7。
3. 已有句柄断流后用 `GET /tasks/{id}` 恢复，租约到期不触发取消。200 合并状态和产物；400 区分请求错误；401/403 保留诊断并打标；404 作废原句柄，交大脑处置；5xx、超时或断连保留原句柄并按约定重试。任务列表和任务视图读大脑办理记录。恢复时不得因未知结果再次新建，具体 Get 开关和触发器见 P0-6。服务重启后，`INPUT_REQUIRED` 任务保留，可继续 Get 或按原 `taskId`/`contextId`、新 `messageId` 续跑；`SUBMITTED`/`WORKING` 按现有收尾标记失败。
4. 节点 7 终止闸或平台结束任务时，持有句柄才取消。显式取消和完成竞态由存储层决定唯一终态；取消成功后忽略迟到结果，重复取消不再次执行副作用。已完成、失败、已取消或不可取消可回 400，已清除或找不到可回 404。
5. HTTP 错误使用 `error.code/status/message/details`，A2A 特有错误带 `google.rpc.ErrorInfo` 和 `reason`。404 对应 `TASK_NOT_FOUND`；版本、素材、操作不支持和不可取消等返回 400（如 `CONTENT_TYPE_NOT_SUPPORTED`、`TASK_NOT_CANCELABLE`）；认证/授权失败为 401/403，打标并熔断，避免永久拉黑；无效远端响应或临时故障用协议对应错误及 500/503。开流前报 HTTP 错误，已接收并开始执行后的业务失败走已持久化的 FAILED。

来源见 N 51–54、326–357、432–451、459–503，O 52、532–554。任务服务与存储层保留内部 worker 诊断，HTTP 出口以 `Task.status` 与 `channel.output/v1` 表达。第一阶段已覆盖异常回退、重启收尾、取消消息和历史快照。

## 6. 决策状态

负责人已确认一期仅 `type=text`（item 15 e112），并确认普通会话问答开临时 A2A Task、业务号可空、暂缓确认卡与自动改派，以及 `need_delegate` 与 `need_clarify` 共用纯文字 `INPUT_REQUIRED`。负责人进一步确认知识问答在同一 A2A Task 内续跑：用户补充保留原 `taskId`/`contextId`、换新 `messageId`，继续读取已持久化上下文，断流或重启后用 Get 恢复，成功后 `COMPLETED`，不得改为只带 `session_id` 的独立请求。负责人明确 Artifact 按新版原文处理。

本节按三类分列，避免把已确认口径重复当成未决：

- **6.1 负责人已确认**：一期按此实施，不再作为待决项。
- **6.2 仍需大脑组确认**：目标联调前闭环，不阻断本地实现。
- **7.1 实现待验收（待执行工作）**：已有实现或夹具，但尚未在目标环境核验。

### 6.1 已确认（一期按此实施）

| 项 | 分歧与依据 | 一期决定 | 确认来源 |
| --- | --- | --- | --- |
| P0-1 会话问答通道 | 问答不建通道 vs Card 远程问答示例（N 35、40、266，I 28–30，C 19–20、79）。 | 普通会话问答创建临时 A2A Task。首条 Message 省略包络的 `taskId`，保留 `data.task_id` 键（问答为 `null`），会话关联用 `data.session_id`。办理记录挂会话，无业务任务视图。 | 负责人 |
| P0-1b 知识问答续跑 | N §0.1 写会话问答不建通道，但问答需要补充与恢复；N 252–262、441 要求 `INPUT_REQUIRED` 后用原 `taskId` 续跑。 | 同一临时 A2A Task 内续跑：暂停为 `INPUT_REQUIRED`，只用 `status.message.data.text` 纯文字追问，不发卡片或 `options`；用户补充保留原 `taskId`/`contextId`、换新 `messageId`，继续读取已持久化上下文；断流或重启后用 Get 恢复；成功后 `COMPLETED`。不得改成只带 `session_id` 的独立请求。 | 负责人（2026-12-10） |
| P0-2 改派与通道基数 | 单业务单通道单智能体 vs 改派（N 32、40、254，O 38）。 | 一期排除 `handoff` 与自动改派，不另开改派通道。 | 负责人（一期范围） |
| P0-3 续跑不引入卡片 | N 388 要翻译成 card，N 168–180 无字段，I 206–208 只定义出站块。 | 一期排除确认卡、`card/card_reply` 和需要人点选的交互，保留 Task 续跑基础机制。 | 负责人（一期范围） |
| P0-4 INPUT_REQUIRED 兼义 | 等人和改派共用状态，续跑要求同 Task（N 252–262）。 | `need_clarify` 与 `need_delegate` 都停在 `INPUT_REQUIRED`，只用 `status.message.data.text` 发纯文字。用户补充时复用原 Task 和 Context，换新 `messageId`。 | 负责人（item 15 最新口径） |
| need_delegate 终态 | N 254 要求改派用 `INPUT_REQUIRED` + 停步 `template`，但本期不做改派。 | `need_delegate` 不附 `template`，不返回卡片或选项，不触发自动改派；状态消息说明超出安全知识问答范围。 | 负责人（item 15 最新口径） |
| P0-5 业务号必填与 null | N 177、281 要求业务号，N 32、292 允许或展示 null。 | `data.task_id` 键始终存在。业务办理用非空串，临时问答允许 JSON `null`，Artifact 原样回显。 | 负责人 |
| P1-4 Send 响应 | N 278 写 SSE，N 321 是 JSON。 | 保留 Send 的 JSON `{"task":…}`、Stream 的 SSE 及非法参数的 `400 INVALID_ARGUMENT`。 | 负责人；本地已验证 |
| P1-7 Artifact 基数 | N 236、438–439 约束每份 Artifact 的 Part 和推送方式。N 321、463 使用 `artifacts[]`，同一 Task 可累计多份完整产物。L 224–231 有多类内部产物。 | 过程短句按 N 423、438、448 走 `status.message.data.text`，新业务结果走完整 `channel.output/v1` Artifact。按 `artifactId` 归并多份产物。 | 负责人（按新版实施） |
| 一期文字块 | I 159–180、N 245 为多块目录，I 359 仅限流式增量文字。I 321 允许未知 `type` 在窗口降级为文字。 | 供应方可只实现 `type=text`。服务端一期只输出该类型，不扩展其他块，也不把其他块列为验收要求。工作台把收到的非 text 块序列化为 JSON 纯文本，保留同级合法文字。 | 负责人；大脑组按此子集联调 |
| Schema 切换 | 旧实现读取 worker schema（L 573）。 | 当前分支的客户端、工作台和探针已切换 channel schema。旧存量句柄留在对应旧 Profile 完结。 | 负责人；本地已验证 |
| 部署前缀 | 工作台原本写死站点根路径，`A2A_PUBLIC_URL` 带路径时 Card、Send、Stream、Get 打错。 | 服务端向工作台注入同一挂载前缀，工作台据此请求 Agent Card、健康检查、Send、Stream 和 Get；带前缀部署另在该前缀下提供健康检查。根路径和带前缀均有路由测试。 | 负责人；本地已实现 |

### 6.2 仍需大脑组确认（不阻断本地实现）

下表只列目标联调仍需大脑组闭环的事项。6.1 已确认的同 Task 续跑、临时 A2A Task、text-only 和 `need_delegate` 纯文字映射不再列入。

| 项 | 仍待确认的矛盾 | 当前实现或不阻断原因 |
| --- | --- | --- |
| P0-1 临时 Task 保留与清理 | 临时问答 A2A Task 的创建窗口、保留时长、清理与查询范围。创建方式和续跑方式已由负责人确认。 | 临时 Task 可查、可取消，业务号保持 `null`。 |
| P0-2 / P1-1 改派与业务模板 | 改派另开通道或旧通道退出；登记模板的 `scene/step_id/step_label` 与节点 7 消费口径。 | 一期不做改派，也不在没有登记模板时编造业务模板字段；非空业务号当前返回 `400 UNSUPPORTED_OPERATION`。 |
| P0-3 未来卡片字段 | 后续扩展 `confirm/clarify/form` 与 `card_reply` 的回传字段和语义。一期已确认只用纯文字追问。 | 一期排除卡片；本条只约束后续扩展，不影响当前同 Task 文字续跑。 |
| P0-6 Get 调度 | 断流、租约或 Send 降级后由谁在何时发起 Get，环境关闭出站 Get 时如何记录待恢复。 | 续跑已确认用同一 Task；本地运行器按既有句柄查询，开关归大脑组。 |
| P1-13 Task/Context/message ID 冲突错误体 | `taskId`、`contextId`、`messageId` 关联不一致或跨 Task 绑定时，用哪个错误码、`reason` 和 HTTP 状态。 | 状态机已有 `context_mismatch`、`busy`、`closed` 拒绝；对外映射待双方确认。 |
| 失败/拒绝分流与原因载体 | 失败和拒绝时如何分流、原因放在状态消息还是错误体。 | 失败/拒绝仍走现有 FAILED/REJECTED；超出范围已按纯文字 `INPUT_REQUIRED` 单独处理。 |
| P1-3 过程消息 schema | `status.message.data.text` 是否另定固定 schema。 | 当前只发 `data.text`，不声明额外字段。 |
| P1-5/12 MIME | WebP、音频是否进入一期可下发清单。 | 本智能体一期未启用附件消费，不声明 WebP/音频。 |
| P1-7 多产物历史与节点 7 展示 | 同一 Task 多份完整产物的保留时长、顺序与窗口展示口径。 | 当前按 `artifactId` 归并、同 ID 原位更新；累计已实现，展示口径待定。 |
| P1-8 验收失败 | 节点 7 验收不通过时如何回报、是否触发平台 `finish`。 | 一期要求保存远端事实与诊断，不推进业务完成，待大脑组口径。 |
| P1-9 AUTH_REQUIRED | 标准保留句柄的后续处置和人工接管方式。 | 一期停流保留句柄，标待人工，无自动授权续跑。 |
| P1-10 Artifact 与状态优先级 | 状态与产物同时出现时以谁为准。 | 当前以 TaskState 决定流程，状态与产物不匹配报验收失败。 |
| P1-11 幂等 | 服务端按 `messageId` 去重与首帧丢失的检查点要求。 | 本地保留事务去重和句柄绑定，覆盖并发与重试。 |
| 旧句柄清退 | 目标部署选择及旧 Profile 句柄的清退时机。 | 旧句柄保持原 Profile 完结，不影响新通道。 |

### 6.3 文档与联调记录（非待决）

- P1-6 文档名称和交叉引用由本文来源表对应实际文件，后续统一规范标题，不作为协议决策。
- P1-4 的目标网关实际响应、名片是否暴露在域名根路径及鉴权例外，属于目标环境实测项。
- 真实大脑节点 6/7、目标鉴权、Kingbase/Milvus 与窗口截图仍需在目标环境取证。

## 7. 实施顺序、待执行工作与验收

1. 第一阶段已迁移 Card、A2A 模型和适配器、服务与落库出口，覆盖正常答案、失败、重启和取消，并保留旧数据及旧句柄隔离。
2. 第二阶段已切换客户端、工作台、联调脚本和 Gate D2 SSE 验证。回归覆盖 Send、Stream、续跑、Get、取消和文字渲染。补充阶段让工作台按 `A2A_PUBLIC_URL` 的路径前缀请求，并把 `need_delegate` 映射为纯文字 `INPUT_REQUIRED`。
3. 目标环境验收依赖第 6 节的对接条件。登记 Card，实测节点 6 下发、智能体回传、节点 7 验收展示。证据记录版本、路径、脱敏请求和响应、Task/Artifact 对账及实际窗口截图。

### 7.1 待执行工作（实现待验收）

以下各项已有本地实现或夹具，但尚未在目标环境完成核验，不作为已验收结论。

| 待执行项 | 核验口径 | 本地现状 |
| --- | --- | --- |
| Task/Context/message ID 关联与冲突校验 | 新建返回 `task.id`/`contextId`；续跑 `message.taskId` 对应原 `task.id`，`contextId` 必须一致，`messageId` 每轮新值；同 `messageId` 重试返回同一 Task；跨 Task 绑定、上下文不一致、终态或忙碌续跑按约定拒绝。 | 状态机已有绑定及 `context_mismatch`/`busy`/`closed` 拒绝；对外错误体待目标联调确认（P1-13）。 |
| 上下文持久化与重启后 Get/续跑 | `INPUT_REQUIRED` 任务重启后仍可 Get 状态与 `artifacts[]`，并能用原 `taskId`/`contextId`、新 `messageId` 继续；`SUBMITTED`/`WORKING` 按现有收尾标记失败。 | 本地 `lng-postgres` 已完成跨进程演练：`INPUT_REQUIRED` 重启后可 Get 并续跑到 `COMPLETED`，`WORKING` 重启后为 `FAILED`。目标环境仍待验收（见文末任务存储调整）。 |
| `INPUT_REQUIRED` 纯文字等待与回传 | `need_clarify`/`need_delegate` 只写 `status.message.data.text`，无卡片、`options`、`template`；窗口只显示文字；用户补充按同 Task 续跑，不改为 session-only 请求。 | 服务端与工作台已实现并有用例；目标窗口回传待联调。 |
| 同 Task 多 Artifact 的 Get 与节点 7 展示 | 同一 Task 累计多份完整 Artifact，SSE 与 Get 按 `artifactId` 归并、不丢历史；节点 7 按序展示并保留引用文字。 | 本地夹具覆盖归并；多份产物的展示与顺序口径待大脑组确认（P1-7）。 |
| 真实节点 6/7 联调 | 目标环境登记 Card，节点 6 下发、智能体回传、节点 7 验收与窗口展示，含一次 `INPUT_REQUIRED` 纯文字追问和续跑、一次 Get 恢复。 | 仅有本地模拟与探针，目标环境证据待补。 |

### 7.2 验收用例

| 验收用例 | 可观察结果 |
| --- | --- |
| 拉名片、版本和鉴权 | Card MIME、路由和业务描述符合登记；认证成功，错误版本、401/403 有对应错误和诊断。前缀部署能发现名片。工作台按同一前缀请求名片、健康检查、Send、Stream 和 Get。 |
| `stream` / `send` 新建与输入负例 | 单 JSON data Part 的有效 `channel.input/v1` 可驱动问答；首帧有 Task ID/Context ID，Send 返回 JSON。零或多 Part、旧 schema、空输入、未启用素材返回约定错误。 |
| 普通会话问答 | 首次省略 `message.taskId`，保留 `data.task_id: null`，会话关联看 `data.session_id`。首帧返回临时 A2A Task ID，业务结果原样回显 `null`，办理记录挂会话。需要补充时同一 Task 进入 `INPUT_REQUIRED`，只发纯文字追问；补充后同 Task 换新 `messageId` 续跑，成功后 `COMPLETED`。缺少 `data.task_id` 键按约定报参数错误。 |
| 文本与模板 | 会话 Artifact 单 Part，本服务端仅 text blocks，引用可在正文定位。工作台按原序显示合法文字，标识编号步骤中的风险行，以文本插入收到的 HTML 字符。收到的非 text 块只显示 JSON 原文。当前非空业务号以 `400 UNSUPPORTED_OPERATION` 暂停。登记模板后验证节点 7 的业务视图。 |
| 幂等、续跑与跨用户 | 同消息并发、首帧前丢失和重试只产生同一 Task 及一次执行；现有 Task 能校验 context 和业务号。经确认的续跑夹具用原 Task、新消息 ID，不以会话或参与人变化另开通道，也不接受只带 `session_id` 的独立请求；`contextId` 不一致、跨 Task 绑定或非 `INPUT_REQUIRED` 状态续跑被拒绝。人工卡片闭环留待后续。 |
| 一期范围外请求 | 卡片字段走参数校验。超出问答范围时返回 `TASK_STATE_INPUT_REQUIRED`，只在 `status.message.data.text` 给纯文字原因，不返回卡片、选项或 `template`，不触发自动改派。本地探针记录状态和文字原因。卡片投递、真正改派及失败或拒绝分流待大脑组确认。 |
| 进度与 Artifact | 进度短句出现在 `status.message.data.text`。业务结果以完整 `artifactUpdate` 发送，每份产物只有一个 `application/json` data Part，业务块均为 text，无 `append/lastChunk`。用同一 Task 的多份完整产物验证 `artifacts[]` 累计和按 ID 归并。 |
| 断流、租约与重启 | 首帧后断流任务可继续，Get 的 `artifacts[]` 与 SSE 已持久化产物的 ID 和数据一致，并补回断流期间提交的产物。终态一致，按 ID 去重。服务重启后 `INPUT_REQUIRED` 任务仍可 Get，并用原 `taskId`/`contextId`、新 `messageId` 续跑。超时及 5xx 保留句柄，404 按约定处理。 |
| 取消、异常与错误体 | 运行中取消进入 CANCELED；迟到答复不得覆盖终态。重复取消无额外副作用，未知任务、不可取消、素材不支持有约定的 HTTP 状态及 ErrorInfo。内部失败可通过 Get 复查。 |
| 真实大脑节点 6/7 | 目标环境实测 Card 登记、节点 6 下发、Artifact 回传与节点 7 验收，以及真实窗口的文字展示。分别留存正常与恢复证据，记录待确认的非一期能力。本地模拟仅作为前置验收。 |

## 8. 本地交付记录

- 第一阶段在临时 SQLite 与注入执行器下验证 A2A 边界。报告 `C:/Users/10650/AppData/Local/Temp/lng013-worker-task_3761d1682f4b.md` 记录 119 项测试及 51 个子测试通过，并记录一期工作树基线。
- 第二阶段客户端与工作台读取完整 `task`、`statusUpdate`、`artifactUpdate`。SSE 快照、产物更新及 Get 返回的产物按 `artifactId` 归并，重复 ID 更新原位。已有句柄时，断流后的自动恢复用 `GET /tasks/{id}?historyLength=0`。工作台收到仍在处理的快照后可继续查询。工作台本地流式租约为 90 秒，Get 请求时限为 10 秒。
- 工作台显示 `status.message.parts[0].data.text`、文字追问和有序业务块。`body`、`bullets`、`numbered`、`emphasis` 通过 DOM 文字呈现，编号风险行带文字和颜色标识。出处随原文字块展示。非 text 块只以 JSON 纯文本降级，不隐藏同级合法文字。非空业务号等待登记模板，用户补充文字用原 Task 和 Context 生成新消息。
- `scripts/run_brain_a2a.py` 独立测试 JSON Send、SSE、停读后 Get、重放、澄清续跑、取消和错误。`scripts/verify_brain_a2a.py` 额外核对文字出处。`--require-llm-plan` 和 `--expect-l2-plan` 给出 CLI 参数错误，规划来源核验使用服务端诊断。Gate D2 SSE 验证过程文字、完整 Artifact、最终状态及 Get 对账，使用 `--capture` 时写到指定路径。
- 第二阶段定向回归通过 147 项测试和 57 个子测试，Playwright 工作台通过 2 项测试，三个探针的 `--help` 和 `git diff --check` 均通过。命令、范围及工作树记录见 `C:/Users/10650/AppData/Local/Temp/lng013-worker-task_80992b30c588.md`。
- 补充阶段（item 15）：工作台在服务端注入 `A2A_PUBLIC_URL` 的路径前缀，Card、健康检查、Send、Stream、Get 都按该前缀请求；本地服务在带前缀时提供同前缀健康检查，根路径行为不变。`need_delegate` 映射为 `TASK_STATE_INPUT_REQUIRED`，只发 `status.message.data.text` 纯文字，不附 `template`、卡片、选项或自动改派；`app/a2a` 的执行器、状态机、存储和路由同步收敛。
- 补充阶段定向回归通过 150 项测试、1 项跳过和 62 个子测试；Playwright 工作台与页面通过 9 项测试，覆盖根路径和 `/services/safety-kb` 前缀的 Card、健康检查、Send、Stream、Get 路由、文字块降级和 `need_delegate` 输入等待。跳过的 1 项是未配置实时基址的 Gate D2 HTTP 用例。
- 第二阶段的 HTTP 和浏览器验证使用本地夹具。真实 Kingbase/Milvus Gate D2 与目标大脑节点 6/7 留待对应环境实测。目标联调仍需确认 P0-6、P1-1/2、P1-3、P1-7/8 和 P1-13 的 Get 调度、模板、过程字段、产物消费及 ID 冲突错误体口径。
- 2026-12-10 本轮只并入负责人确认的知识问答续跑口径和待执行项，不改变实现、测试与探针结论。已确认、实现待验收和需大脑组确认三类状态以第 6、7 节为准。

## 任务存储调整（2026-12-10）

负责人决定：A2A 任务持久化改为 PostgreSQL。SQLite 保留给无库单测和显式切回。

- 表为 `a2a_tasks`、`a2a_messages`、`a2a_artifacts`。`a2a_messages.seq` 是 `BIGINT GENERATED ALWAYS AS IDENTITY`，查询按 `seq` 排序。`a2a_artifacts` 的主键是 `(task_id, seq)`。
- 配置为 `A2A_POSTGRES_DSN` 与 `A2A_STORE_BACKEND`。后端留空时，DSN 非空用 PostgreSQL，否则用 SQLite。显式 `postgres` 要求 DSN 非空；显式 `sqlite` 使用 `A2A_SQLITE_PATH`。口令不写入仓库。
- 存储使用单个 `psycopg` 连接，不引入连接池。写事务对已有任务行加 `FOR UPDATE`。进程关闭时释放自己打开的连接。
- 查询、取消，以及同一 Task 进入 `INPUT_REQUIRED` 后的续跑，仍依赖这份持久化。`recover_interrupted(channel_only=True)` 只把 channel 上的 `SUBMITTED`/`WORKING` 标为失败。
- KingbaseES 继续保存知识叶子和原文。Milvus 继续保存向量。这两项不在本次调整内。
- 本地容器是 `lng-postgres`（`postgres:16.15`，`127.0.0.1:5432`，库 `lng_kb`）。建表前该库 `public` 下没有用户表。
- 跨进程实测：澄清问题停在 `INPUT_REQUIRED`。重启后 `GET` 仍是该状态和原文；用原 `taskId`/`contextId`、新 `messageId` 补充后进入 `COMPLETED`（`reason=continued`）。另一条停在 `WORKING` 的任务重启后为 `FAILED`，文案是「任务因服务重启中断」。测试行已删除，表结构保留。目标环境验收仍待开展。
