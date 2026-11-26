# 大脑接入异构智能体接口标准 · A2A 版（初稿）

状态：讨论稿。厂家侧 **只实现 A2A 1.0** 规范已有接口。  
读者：大脑组、厂家接入方。

---

## 0. 范围

本标准约束 **大脑节点 6 子智能体群↔ 远程智能体**。

| 角色                                         | 本标准里叫什么 |
| ------------------------------------------ | ------- |
| 智慧大脑 **节点 6 子智能体群**                        | A2A 客户端 |
| 办公网上的厂家智能体（及已发布 A2A 的服务）清华动态风险研判 / 深小智 / … | A2A 服务端 |

**厂家只认一个号：A2A 任务（Task）** `task.id`。

本期传输采用 A2A 1.0 的 **HTTP+JSON REST**（`A2A-Version: 1.0`）。不要求厂家再实现 JSON-RPC协议、gRPC协议。

一期年底前 **必选** 流式**Streaming** `message/stream`。

一期 **不要求（预留接口，不调试）**：

推送通知**Push Notifications**（智能体执行状态变了主动通知）、任务（Task）列表（`GET /tasks`）、扩展名片（Agent Card）、智能体互相直接调用、对已有任务（Task）再订阅 `POST /tasks/{id}:subscribe`。

### 0.1 三层编号（不要混，给大脑组，厂家可跳过）

| 层              | 号               | 谁用      | 干什么                                                       |
| -------------- | --------------- | ------- | --------------------------------------------------------- |
| 平台 ↔ 大脑（A/B/C） | 信封 `task_id`    | 平台、大脑主图 | 一场场站任务。同时是 LangGraph 检查点 `thread_id`                      |
| 大脑内部           | `remote.handle` | 仅大脑适配器  | 检查点里存的 **对方任务（Task）号**。厂家看不到这个字段名                         |
| 大脑 ↔ 厂家（本标准）   | A2A `task.id`   | 双方      | 厂家任务（Task）。路径、`message.taskId`、SSE 里的 `taskId` **只允许用这个** |

下文若写 `a2a_task_id`，就是 A2A 的 `task.id`，方便和信封 `task_id` 区分。  
**禁止：** 把信封 `task_id` 当作 A2A 任务（Task）号发给厂家；厂家也不要用信封号建自己的任务（Task）。一场场站任务里可以先后有多张厂家任务（Task）（换 `agent_id` 或本步重派），检查点还是同一个 `task_id`。

---

## 1. 公共约定

    A2A协议规范正文：[A2A Protocol Specification](https://a2a-protocol.org/latest/specification/)。下表「规范」列指向该页具体小节。

| 项       | 约定                                                                                                                                                                                                                   | 规范                                                                                                                                                                                                                                                                                                                                                                                                                |
| ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 大脑发现智能体 | `厂家提供发现接口 GET` {server_domain}`/.well-known/agent-card.json`                                                                                                                                                         | [§8 名片（Agent Card）发现](https://a2a-protocol.org/latest/specification/#8-agent-discovery-the-agent-card)、[§8.2 Well-Known URI](https://a2a-protocol.org/latest/specification/#82-discovery-mechanisms)                                                                                                                                                                                                              |
| 版本头     | `A2A-Version: 1.0`（REST 调用必带）                                                                                                                                                                                        | [§3.2.6 服务参数 `A2A-Version](https://a2a-protocol.org/latest/specification/#326-service-parameters)`、[§3.6 版本协商](https://a2a-protocol.org/latest/specification/#36-versioning)、[§3.6.1 客户端必须带版本](https://a2a-protocol.org/latest/specification/#361-client-responsibilities)、REST 头传输见 [§11.2](https://a2a-protocol.org/latest/specification/#112-service-parameter-transmission)                                   |
| 鉴权      | 在名片（Agent Card）中声明；实际密钥放 HTTP 头，如 `Authorization: Bearer {key}`。密钥不进 JSON 体。大脑持有注册表 `auth_ref`，线下发给厂家；`401` / `403` 打标后按第 3 节熔断间隔再拉名片复核，不永久熔断                                                                        | [§7.3 客户端鉴权过程](https://a2a-protocol.org/latest/specification/#73-client-authentication-process)、名片字段 [§4.4.1](https://a2a-protocol.org/latest/specification/#441-agentcard) `securitySchemes`、方案对象 [§4.5.1 SecurityScheme](https://a2a-protocol.org/latest/specification/#451-securityscheme)、Bearer 见 [§4.5.3 HTTPAuthSecurityScheme](https://a2a-protocol.org/latest/specification/#453-httpauthsecurityscheme) |
| 超时      | 厂家A2A服务端不用关注。单次占用（含 SSE）不超过注册表 `lease_seconds`。到点客户端断开流，工人出口记 `running` 或 `failed`，不把连接挂过整场应急。第一帧已拿到的任务（Task）号，大脑必须先存下来再继续读流                                                                                         | `lease_seconds` 是场站注册表，规范无此字段。断开 SSE 见 [§11.7 REST Streaming](https://a2a-protocol.org/latest/specification/#117-streaming)、[§3.5.2 流式事件投递](https://a2a-protocol.org/latest/specification/#352-streaming-event-delivery)                                                                                                                                                                                          |
| 幂等      | 「本步已提交」与 `remote.handle` **同一检查点事务**写入，在发出第一次建任务（Task）之前。已有对方任务号则只查询或恢复，不新建。同一逻辑步骤的任何重发（含断连重试、降级 `message:send`）**必须复用同一** `messageId`（建议 `{信封 task_id}:{agent_id}:{本步序号}`，只作去重键，厂家不当场站任务号）。厂家按 A2A 用 `messageId` 去重 | [§3.3.1 Idempotency](https://a2a-protocol.org/latest/specification/#331-idempotency)（Get 天然幂等；Send 可用 `messageId` 去重；Cancel 可重复）                                                                                                                                                                                                                                                                                  |
| 红线      | 对方不得要求向 DCS/SIS/ESD 下发。建议类控制必须回到主图确认闸                                                                                                                                                                                | 场站约束，规范无对应小节                                                                                                                                                                                                                                                                                                                                                                                                      |
| 互调      | 对方需要另一个场景智能体时，产物里给 `need_delegate`，由节点 3 再派                                                                                                                                                                          | 场站约束，规范无对应小节                                                                                                                                                                                                                                                                                                                                                                                                      |

---

## 2. 接口清单（A2A 1.0）

本期传输绑定：[§11 HTTP+JSON/REST](https://a2a-protocol.org/latest/specification/#11-httpjsonrest-protocol-binding)。下文 REST 路径均相对名片（Agent Card）的 `url`，**不**再写场站习惯前缀 `/a2a/rest`。资源名按规范，见 [§11.3](https://a2a-protocol.org/latest/specification/#113-url-patterns-and-http-methods)。三套绑定名称对照：[§5.3 Method Mapping](https://a2a-protocol.org/latest/specification/#53-method-mapping-reference)。JSON-RPC 仅作对照，本期不要求实现，见 [§9](https://a2a-protocol.org/latest/specification/#9-json-rpc-protocol-binding)。

| #   | 能力                    | REST                               | 本期                    | 规范                                                                                                                                                                                                                                                                                      |
| --- | --------------------- | ---------------------------------- | --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | 拉名片（Agent Card）（发现）   | `GET /.well-known/agent-card.json` | 必选                    | [§8.2](https://a2a-protocol.org/latest/specification/#82-discovery-mechanisms)、对象 [§4.4.1 AgentCard](https://a2a-protocol.org/latest/specification/#441-agentcard)                                                                                                                      |
| 2   | 下发本步 / 恢复任务（Task）（非流） | `POST /message:send`               | 必选（厂家要实现；大脑默认不走这条）    | 操作 [§3.1.1 Send Message](https://a2a-protocol.org/latest/specification/#311-send-message)、REST [§11.3.1](https://a2a-protocol.org/latest/specification/#1131-message-operations)、JSON-RPC [§9.4.1](https://a2a-protocol.org/latest/specification/#941-sendmessage)                      |
| 3   | 下发本步 / 恢复任务（Task）（流式） | `POST /message:stream`             | **必选。大脑下发与点卡恢复默认走这条** | 操作 [§3.1.2 Send Streaming Message](https://a2a-protocol.org/latest/specification/#312-send-streaming-message)、REST SSE [§11.7](https://a2a-protocol.org/latest/specification/#117-streaming)、JSON-RPC [§9.4.2](https://a2a-protocol.org/latest/specification/#942-sendstreamingmessage) |
| 4   | 查询任务（Task）            | `GET /tasks/{id}`                  | 必选。断流后续跑用查询，不另订阅流     | 操作 [§3.1.3 Get Task](https://a2a-protocol.org/latest/specification/#313-get-task)、REST [§11.3.2](https://a2a-protocol.org/latest/specification/#1132-task-operations)、JSON-RPC [§9.4.3](https://a2a-protocol.org/latest/specification/#943-gettask)                                     |
| 5   | 取消任务（Task）            | `POST /tasks/{id}:cancel`          | 必选                    | 操作 [§3.1.5 Cancel Task](https://a2a-protocol.org/latest/specification/#315-cancel-task)、REST [§11.3.2](https://a2a-protocol.org/latest/specification/#1132-task-operations)、JSON-RPC [§9.4.5](https://a2a-protocol.org/latest/specification/#945-canceltask)                            |

厂家 **不要反过来调大脑**，也没有回调 URL。大脑是 A2A 客户端，厂家是服务端：执行结果写在这张任务（Task）上，由大脑来读。规范：[§3.1.2 流式出参](https://a2a-protocol.org/latest/specification/#312-send-streaming-message)、[§3.2.3 Stream Response](https://a2a-protocol.org/latest/specification/#323-stream-response)、[§4.1.7 Artifact](https://a2a-protocol.org/latest/specification/#417-artifact)、[§3.1.3 Get Task](https://a2a-protocol.org/latest/specification/#313-get-task)。

**连接还在**（大脑正在读 `POST /message:stream`）：厂家在同一条 SSE 上推帧。

1. 第一帧给任务号：`task`（`id` + `working`）。
2. 过程中可推 `statusUpdate`（给人看的短文本）。
3. **结构化结果**放 `artifactUpdate` 的 `data` Part（工人输出 JSON）。
4. 最后把状态打成 `completed` / `failed` / `input-required`，然后关流。

验收看关流前 **最后一帧完整 Artifact**，不是每一帧半成品。大脑收到终态后离开节点 6，再自己调平台接口 B；厂家看不见接口 B。

**大脑已经断开**（租约到时间）：厂家继续把结果写进这张任务的状态和 Artifact，**不要 cancel**。推过的 Artifact **必须已经落库**，随后 `GET /tasks/{id}` 须能返回与最后一帧完整 Artifact 一致的内容。大脑如何再来 GET 见第 10 节。一期不用 Push Notifications，厂家不用主动 POST 到大脑。

| 谁   | 做什么                          |
| --- | ---------------------------- |
| 厂家  | 实现 SSE 出参；查询时能返回同一份 Task     |
| 大脑  | 读流或 GET；翻译成工人出口，再走接口 B       |
| 不是  | 厂家调大脑、调即时通讯、调 `callback_url` |

给用户看的话放 `status.message`；给大脑节点 7 验收的结构放 Artifact。只回一段散文、任务却标成 `completed`，验收会判不合格。

接口清单之外的 A2A 能力一期不调（规范有、场站不调）：

| 能力                      | 规范                                                                                                                                                                                            |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 推送通知 Push Notifications | [§3.5.3](https://a2a-protocol.org/latest/specification/#353-push-notification-delivery)、创建配置 [§3.1.7](https://a2a-protocol.org/latest/specification/#317-create-push-notification-config)     |
| 列任务列表（Task）             | [§3.1.4 List Tasks](https://a2a-protocol.org/latest/specification/#314-list-tasks)、REST `GET /tasks`、JSON-RPC [§9.4.4](https://a2a-protocol.org/latest/specification/#944-listtasks)          |
| 扩展名片（Agent Card）        | [§3.1.11 Get Extended Agent Card](https://a2a-protocol.org/latest/specification/#3111-get-extended-agent-card)、REST [§11.3.4](https://a2a-protocol.org/latest/specification/#1134-agent-card) |
| 对已有任务（Task）再订阅          | [§3.1.6 Subscribe to Task](https://a2a-protocol.org/latest/specification/#316-subscribe-to-task)（JSON-RPC 旧称 `tasks/resubscribe`）                                                             |

厂家不必为实现场站去加别的路径。协议怎么选：[§5.2 Protocol Selection](https://a2a-protocol.org/latest/specification/#52-protocol-selection-and-negotiation)。

---

## 3. 拉名片（Agent Card）

规范：[§8 Agent Discovery](https://a2a-protocol.org/latest/specification/#8-agent-discovery-the-agent-card)、Well-Known [§8.2](https://a2a-protocol.org/latest/specification/#82-discovery-mechanisms)、对象字段 [§4.4.1 AgentCard](https://a2a-protocol.org/latest/specification/#441-agentcard)、样例 [§8.5](https://a2a-protocol.org/latest/specification/#85-sample-agent-card)、缓存 [§8.6](https://a2a-protocol.org/latest/specification/#86-caching)。

`GET /.well-known/agent-card.json`

**入参：** 无。公开拉取可不带密钥（[§8.2](https://a2a-protocol.org/latest/specification/#82-discovery-mechanisms)）。场站内网若获取名片（Agent Card）也要鉴权，在大脑的注册表 `auth_ref` 注明。

**出参（节选，规范字段原样）：**

```json
{
  "name": "厂家隐患识别",
  "description": "根据现场照片给出隐患候选",
  "version": "1.0.0",
  "protocolVersion": "1.0",
  "url": "https://hazard.station.local/a2a/rest",
  "capabilities": { "streaming": true, "pushNotifications": false },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "detect",
      "name": "隐患识别",
      "description": "输出隐患候选列表",
      "tags": ["hazard"]
    }
  ],
  "securitySchemes": { "bearer": { "type": "http", "scheme": "bearer" } }
}
```

大脑启动或登记变更时拉取。拉名片请求 **禁用中间缓存**（请求头 `Cache-Control: no-store`，不以过期的 200 当活）。无 `name`、无 `skills`、HTTP ≥400 或超时：该 `agent_id` **未就绪 / 不可用**，大脑节点 3 不得派发任务到该智能体。

一期 `capabilities.streaming` 必须为 `true`（[§4.4.3 AgentCapabilities](https://a2a-protocol.org/latest/specification/#443-agentcapabilities)、校验 [§3.3.4](https://a2a-protocol.org/latest/specification/#334-capability-validation)），否则视为未就绪。

`skills`列表见 [§4.4.5 AgentSkill](https://a2a-protocol.org/latest/specification/#445-agentskill)。运行中改名片（Agent Card），不改已经在跑的 `a2a_task_id`（任务号语义 [§3.4.2](https://a2a-protocol.org/latest/specification/#342-task-identifier-semantics)）。

**判断智能体在线 / 可用（不再另开** `/health`**）：**

| 拉名片（Agent Card）结果                        | 大脑               |
| ---------------------------------------- | ---------------- |
| `200` 且名片（Agent Card）合法、`streaming=true` | 可派新任务（Task）      |
| `4xx` / `5xx` / 超时 / 体不合法                | 不可用，不要派新任务（Task） |

维护窗口：厂家对名片（Agent Card）返回 `503` 或暂时摘掉 `skills`，大脑即视为不可接新单。不另开 `/health`。

名片活 ≠ 流式端点活。同一 `agent_id` **连续 3 次** 任务级失败（租约内无第一帧 / `5xx` / 流式建立失败）→ **熔断**：暂停派新单，已有 `remote.handle` 仍允许查询 / 恢复 / 取消。间隔不少于 `lease_seconds` 后再拉名片复核；恢复后清计数。`401` / `403` 同样打标并走本熔断，不永久拉黑。

---

## 4. 一轮用户交互的输入输出（装进 A2A 1.0 的 Part，要与各厂家对接的主要内容）

规范：内容单元 [§4.1.6 Part](https://a2a-protocol.org/latest/specification/#416-part)（`text` / `raw` / `url` / `data` 四选一）、消息 [§4.1.4 Message](https://a2a-protocol.org/latest/specification/#414-message)、角色 [§4.1.5 Role](https://a2a-protocol.org/latest/specification/#415-role)（客户端发 `ROLE_USER`）、产物 [§4.1.7 Artifact](https://a2a-protocol.org/latest/specification/#417-artifact)、总述 [§3.7 Messages and Artifacts](https://a2a-protocol.org/latest/specification/#37-messages-and-artifacts)、结构化 JSON 交换示例 [§6.8](https://a2a-protocol.org/latest/specification/#68-structured-data-exchange)。

大脑节点 5 交给外部智能体的载荷，按 A2A 1.0，用一条 `role=user` 的 [Message](https://a2a-protocol.org/latest/specification/#414-message) 携带：至少一个 `data` [Part](https://a2a-protocol.org/latest/specification/#416-part)，`mediaType=application/json`。厂家智能体根据用户消息处理完成后，将结构化结果放进 [Artifact](https://a2a-protocol.org/latest/specification/#417-artifact) 的 `data` Part。

### 4.1 输入（大脑 → 智能体，Message.data）

```json
{
  "schema": "lng.station.worker.input/v1",
  "trace_id": "tr-c41b90aa",
  "actor": { "user_id": "u_zhang", "role": "main_operator", "org": "prod_ops" },
  "contract": {
    "intent": "hazard_detect",
    "constraints": ["no_control_write", "hitl_before_platform_write"],
    "entity_binding": {},
    "risk_level": "L2"
  },
  "step_input": { //一轮交互中的实际业务参数，每个智能体、每个skill一套
      "images": [{ "url": "...", "mediaType": "image/jpeg" }],
      "location": { "area": "储罐区", "tag": "T-101" },
      "hint": "法兰处疑似白雾"
  }
}
```

**任务**续跑只靠 A2A 的 `message.taskId`（= 上次对方返回的 `task.id`）。`taskId` 字段见 [§4.1.4 Message](https://a2a-protocol.org/latest/specification/#414-message)，号怎么用见 [§3.4.2 Task Identifier Semantics](https://a2a-protocol.org/latest/specification/#342-task-identifier-semantics)、多轮 [§3.4.3](https://a2a-protocol.org/latest/specification/#343-multi-turn-conversation-patterns)。

| 字段                   | 必填        | 含义                                                                                                           |
| -------------------- | --------- | ------------------------------------------------------------------------------------------------------------ |
| `schema`             | 是         | JSON 体内的载荷标识，便于对方校验。**不是**新 HTTP 路径                                                                          |
| `trace_id`           | 否         | 对账用。对方可记日志，**不得**拿它当任务（Task）号                                                                                |
| `actor`              | 是         | 本轮发起人。厂家不投递给用户即时通讯                                                                                           |
| `contract`           | 是         | 只读任务契约。对方不得删红线                                                                                               |
| `step_input`         | 是         | 本步业务入参。字段、类型、含义以 **场站注册表** 该 `agent_id`（及技能 id）的入参 Schema 为准，对接时随契约交给厂家。A2A 名片没有 JSON Schema 字段，**不**用名片扩展承载 |
| `actor.role` / `org` | 随 `actor` | 场站岗位 / 组织口径。厂家 **原样记日志、不解释、不依赖** 其枚举                                                                         |

入参 / 出参 Schema **只存在场站注册表**，节点 7 用注册表出参 Schema 校验 `output`。不另开 HTTP，不加名片 `extensions`。

**素材可达性：** 厂家在办公网。`step_input` 里的 `url`（如图片）必须对厂家可达：由大脑或能力平台签发办公网地址，短时有效。禁止把仅内网 / 生产网可打开的地址塞进 `url`。拉不到时改用 `raw` Part（base64）；单 Part 体积上限写在该智能体契约（建议不超过 2 MiB）。

`card_reply` **不发给厂家。** 它只存在平台 ↔ 大脑（接口 C）。厂家按 A2A 只认识：任务停在 `input-required`，然后同一 `message.taskId` 再来一条 `role=user` 的 Message（[§3.4.3](https://a2a-protocol.org/latest/specification/#343-multi-turn-conversation-patterns)）。

大脑适配器把接口 C 的 `card_reply` 翻成厂家已经能解析的 Part，例如：

| 接口 C               | 发给厂家的 A2A Message                                   |
| ------------------ | --------------------------------------------------- |
| `option_id`（及选项文案） | `text` Part，或写入该技能 `step_input` 里约定好的字段（如 `choice`） |
| `comment`          | `text` Part                                         |
| `attachments`      | `url` / `raw` Part                                  |

厂家 **不必** 实现交互卡片、`pending_node`、`option_id`。人点哪张卡、发给谁，大脑自己翻译。  
恢复：同一任务号再 `message:stream`（只带 `message.taskId` + 翻译后的 Parts），**禁止**把用户原文再送进节点 2。流不可用时才降级 `message:send`。

对方不认识的字段忽略。

### 4.2 输出（智能体 → 大脑，Artifact.data）

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "completed",
  "output": {},
  "progress": { "link": "", "milestone": "", "percent": 0 },
  "speech": "",
  "options": [],
  "delegate_to": null
}
```

| 字段            | 含义                                                              | 智能体出口                                                                   |
| ------------- | --------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `status`      | `completed` / `failed` / `need_clarify` / `need_delegate`       | 业务态 **只** 写在这里。`need_clarify` / `need_delegate` 时 A2A 任务必须是 `completed` |
| `output`      | 本步结构化结果，须能被 **注册表出参 Schema** 解析                                 | Artifact.`status=completed` 时必填                                         |
| `progress`    | 环节 / 里程碑，供大脑落库                                                  | 可选                                                                      |
| `speech`      | 给现场看的短文本，大脑可原样放进接口 B                                            | 可选                                                                      |
| `options`     | `[{ "id", "label" }]`。A2A 规范无卡片对象；等人时若要选项必须用此结构，**禁止**靠散文抽 `id` | 有选项时必填；没有则大脑只出「提交」+ 附言                                                  |
| `delegate_to` | `need_delegate` 时建议的 `agent_id` 或技能名                            | 仅建议                                                                     |

A2A 任务状态与 Artifact 业务态不得混写：

| 要表达的出口         | A2A 任务（Task）                       | Artifact.`status`     |
| -------------- | ---------------------------------- | --------------------- |
| 干完，验收 `output` | `completed`                        | `completed`（可省略，视为同义） |
| 要人补选 / 补一句     | `input-required`                   | 不要标 `completed`       |
| 要澄清 / 补充（场站）   | `completed`                        | `need_clarify`        |
| 要换一个场景智能体      | `completed`                        | `need_delegate`       |
| 失败             | `failed` / `rejected` / `canceled` | `failed` 或空           |

节点 7：先看 Task 是否 `input-required`（等人，出确认卡）；再看 Artifact.`status` 是否 `need_clarify` / `need_delegate`（澄清或再派，**不当成功验收**）；Task=`completed` 且业务态为完成 → 用注册表 Schema 验 `output`；完成却无合格 `output` → `failed`。厂家不必实现即时通讯卡片。自由文本若注册表要求结构化字段，节点 7 判不合格。

---

## 5. 下发 / 恢复（非流）　`POST /message:send`

规范：操作 [§3.1.1 Send Message](https://a2a-protocol.org/latest/specification/#311-send-message)、请求体 [§3.2.1 SendMessageRequest](https://a2a-protocol.org/latest/specification/#321-sendmessagerequest)、配置 [§3.2.2 SendMessageConfiguration](https://a2a-protocol.org/latest/specification/#322-sendmessageconfiguration)（含 `returnImmediately`）、REST 路径 [§11.3.1](https://a2a-protocol.org/latest/specification/#1131-message-operations)、请求格式 [§11.4](https://a2a-protocol.org/latest/specification/#114-requestresponse-format)、返回任务对象 [§4.1.1 Task](https://a2a-protocol.org/latest/specification/#411-task)。流不可用时的 `UnsupportedOperationError` 见 [§3.3.4 Capability Validation](https://a2a-protocol.org/latest/specification/#334-capability-validation)、错误表 [§3.3.2](https://a2a-protocol.org/latest/specification/#332-error-handling)、REST 映射 [§11.6](https://a2a-protocol.org/latest/specification/#116-error-handling)。

厂家必须实现。大脑 **下发与点卡恢复默认走第 6 节流式**。仅当流式建立失败（对方 `405` / `UnsupportedOperationError`）时降级到本接口。

**请求头：** `Content-Type: application/json`，`A2A-Version: 1.0`，鉴权头。规范建议 REST 用 `application/a2a+json`（[§11.1](https://a2a-protocol.org/latest/specification/#11-httpjsonrest-protocol-binding)）；本期场站仍可用 `application/json`。

**入参：**

```json
{
  "message": {
    "messageId": "msg-001",
    "role": "user",
    "taskId": "",
    "parts": [
      {
        "kind": "data",
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "tr-c41b90aa",
          "actor": { "user_id": "u_zhang", "role": "main_operator", "org": "prod_ops" },
          "contract": {
            "intent": "hazard_detect",
            "constraints": ["no_control_write", "hitl_before_platform_write"],
            "entity_binding": {},
            "risk_level": "L2"
          },
          "step_input": {
            "images": [{ "url": "...", "mediaType": "image/jpeg" }],
            "location": { "area": "储罐区", "tag": "T-101" },
            "hint": "法兰处疑似白雾"
          }
        }
      }
    ]
  },
  "configuration": { "returnImmediately": true }
}
```

| 字段                  | 含义                                                                                                                                                                                                                                              |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `message.taskId`    | 空 = 新建任务（Task）；有值 = 在该任务（Task）上继续（恢复）。有值时必须是对方上次返回的 `task.id`，**不是** 平台信封 `task_id`。[§4.1.4](https://a2a-protocol.org/latest/specification/#414-message)、[§3.4.2](https://a2a-protocol.org/latest/specification/#342-task-identifier-semantics) |
| `returnImmediately` | 降级走本接口时用 `true`。客户端不等终态，随即 Get Task。[§3.2.2](https://a2a-protocol.org/latest/specification/#322-sendmessageconfiguration)：流式接口上该字段无效                                                                                                            |

**出参：** `{ "task": { "id", "contextId", "status": { "state", "message" }, "artifacts": [] } }`  
`id` / `status` / `artifacts` 见 [§4.1.1 Task](https://a2a-protocol.org/latest/specification/#411-task)；`contextId` 见 [§3.4.1 Context Identifier](https://a2a-protocol.org/latest/specification/#341-context-identifier-semantics)。

状态怎么翻成工人出口见第 9 节。`400` 且尚无句柄：输入与对方不符，本步 `failed`。`401` / `403`：鉴权失败，注册表项打标。HTTP 与错误语义见 [§3.3.2](https://a2a-protocol.org/latest/specification/#332-error-handling)、[§5.4 错误码映射](https://a2a-protocol.org/latest/specification/#54-error-code-mappings)、[§11.6](https://a2a-protocol.org/latest/specification/#116-error-handling)。

---

## 6. 下发 / 恢复（流式）　`POST /message:stream`

规范：操作 [§3.1.2 Send Streaming Message](https://a2a-protocol.org/latest/specification/#312-send-streaming-message)、REST SSE [§11.7](https://a2a-protocol.org/latest/specification/#117-streaming)、事件包装 [§3.2.3 Stream Response](https://a2a-protocol.org/latest/specification/#323-stream-response)、状态事件 [§4.2.1 TaskStatusUpdateEvent](https://a2a-protocol.org/latest/specification/#421-taskstatusupdateevent)、产物事件 [§4.2.2 TaskArtifactUpdateEvent](https://a2a-protocol.org/latest/specification/#422-taskartifactupdateevent)、投递机制 [§3.5.2](https://a2a-protocol.org/latest/specification/#352-streaming-event-delivery)、工作流示例 [§6.2](https://a2a-protocol.org/latest/specification/#62-streaming-task-execution)。JSON-RPC 对照 [§9.4.2 `SendStreamingMessage](https://a2a-protocol.org/latest/specification/#942-sendstreamingmessage)`。

一期厂家必选，名片（Agent Card） `capabilities.streaming=true`（[§4.4.3](https://a2a-protocol.org/latest/specification/#443-agentcapabilities)）。大脑无句柄下发、以及点卡恢复（带 `message.taskId`），**默认走本接口**。

流式发生在 **大脑 ↔ 厂家**，不是人机通道。节点 6 在租约内把流读完（或读到等人 / 租约），再把整段 `speech` 和产物交给节点 7 / 8。平台对即时通讯的切流仍按 A/B/C：大脑给整段 `speech`，由平台切片段。一期 **不** 在 SSE 每一帧都调接口 B。

### 6.1 入参

与第 5 节同一套 `message`（工人输入在 `data` Part）。**不要**再设 `returnImmediately`：流式本身就是边跑边推（[§3.2.2](https://a2a-protocol.org/latest/specification/#322-sendmessageconfiguration) 写明该字段对流式无效）。

**请求头：** `Content-Type: application/json`，`Accept: text/event-stream`，`A2A-Version: 1.0`，鉴权头。

```http
POST /message:stream HTTP/1.1
Host: hazard.station.local
Content-Type: application/json
Accept: text/event-stream
A2A-Version: 1.0
Authorization: Bearer {key}
```

```json
{
  "message": {
    "messageId": "msg-001",
    "role": "user",
    "taskId": "",
    "parts": [
      {
        "kind": "data",
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "tr-c41b90aa",
          "actor": { "user_id": "u_zhang", "role": "main_operator", "org": "prod_ops" },
          "contract": {
            "intent": "hazard_detect",
            "constraints": ["no_control_write", "hitl_before_platform_write"],
            "entity_binding": {},
            "risk_level": "L2"
          },
          "step_input": {
            "images": [{ "url": "...", "mediaType": "image/jpeg" }],
            "location": { "area": "储罐区", "tag": "T-101" },
            "hint": "法兰处疑似白雾"
          }
        }
      }
    ]
  }
}
```

恢复时 `taskId` 填已有 `a2a_task_id`。正文 Parts 由适配器从接口 C 的 `card_reply` 翻译而来，**不要**把 `card_reply` 原样放进 `data`。

### 6.2 出参（SSE）

HTTP `200`，`Content-Type: text/event-stream`（[§11.7](https://a2a-protocol.org/latest/specification/#117-streaming)）。每一帧 `data:` 后是一个 [`StreamResponse`](https://a2a-protocol.org/latest/specification/#323-stream-response)，**恰好一个** 字段有值：`task` / `message` / `statusUpdate` / `artifactUpdate`。

```text
HTTP/1.1 200 OK
Content-Type: text/event-stream

data: {"task":{"id":"a2a-uuid","contextId":"ctx-uuid","status":{"state":"working"}}}

data: {"statusUpdate":{"taskId":"a2a-uuid","status":{"state":"working","message":{"role":"agent","parts":[{"kind":"text","text":"正在比对近帧…"}]}}}}

data: {"artifactUpdate":{"taskId":"a2a-uuid","artifact":{"artifactId":"out-1","parts":[{"kind":"data","mediaType":"application/json","data":{"schema":"lng.station.worker.output/v1","status":"completed","output":{},"progress":{"link":"","milestone":"","percent":0},"speech":"","options":[],"delegate_to":null}}]}}}

data: {"statusUpdate":{"taskId":"a2a-uuid","status":{"state":"completed"}}}
```

第三帧 `artifactUpdate` 里 `parts[].data` 展开即第 4.2 节：

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "completed",
  "output": {},
  "progress": { "link": "", "milestone": "", "percent": 0 },
  "speech": "",
  "options": [],
  "delegate_to": null
}
```

规范允许两种流（[§3.1.2 Behavior](https://a2a-protocol.org/latest/specification/#312-send-streaming-message)），本期只认任务（Task）生命周期：

| 形态           | 行为                                        | 本期大脑                                                                              |
| ------------ | ----------------------------------------- | --------------------------------------------------------------------------------- |
| 只有 Message   | 一帧 `message` 后立刻关流，无任务（Task）              | **禁止。** 登记已要求 `streaming=true`。开局收到无 `task.id` 的 `message` 帧：本步 `failed`，记「名片说了谎」 |
| 任务（Task）生命周期 | **第一帧必须是** `task`，随后 0～N 帧状态 / 产物更新；终态后关流 | **唯一合法形态。** 大脑收到第一帧立刻保存 `task.id`（内部字段 `remote.handle`）                           |

厂家义务：

- 每一帧带上 `task.id`，即使后面还要跑很久。
- `working` 可多次 `statusUpdate`，增量文本放在 `status.message.parts`。
- 结构化结果只放 `artifactUpdate` 的 `data` Part，媒体类型 `application/json`，schema 为工人输出。半成品可以多次推，**以关流前最后一帧完整 Artifact 为准** 做验收。
- `artifactUpdate` **推帧前须已持久化。** 随后 `GET /tasks/{id}` 返回的 `artifacts` 必须与最后一帧完整 Artifact 一致。
- 任务（Task）进入 `completed` / `failed` / `rejected` / `canceled` 后必须关流。
- 进入 `input-required`：推一帧 `statusUpdate` 后可以关流（推荐），也可以保持开着。大脑见到该状态即结束本轮节点 6，主动断开。

### 6.3 客户端（大脑）怎么读

1. 建连后 **先等第一帧** `task`。超时、没有 `id`、或第一帧是无任务（Task）号的 `message`：本步 `failed`（尚未落句柄）或保持已有句柄再改查。
2. 立刻把 `task.id` 存进大脑检查点（`remote.handle`），再继续读流。厂家无感知。这样租约断开也不会丢任务（Task）号。
3. 累积 `status.message` 文本进本轮 `speech`；产物以最后一帧 Artifact 覆盖。
4. 见到终态或 `input-required`：按第 9 节对照工人出口，关闭连接，离开节点 6。
5. 租约到点仍是 `working`：断开 SSE，本步 `running`。**不断开厂家进程。** 下一轮只 `GET` 任务（Task）（第 7 节），一期不对同一任务（Task）再 `stream` / `resubscribe`。
6. 连接被对端掐掉、但已有句柄：本轮 `running`，下一轮查询。
7. 流式 HTTP `405` 或规范的 `UnsupportedOperationError`：降级第 5 节 `message:send`。一期登记时已要求 `streaming=true`，降级应记轨迹，便于发现名片（Agent Card）说了谎。

`400` 且尚无句柄、`401` / `403`：与第 5 节相同。

---

## 7. 查询　`GET /tasks/{id}`

规范：操作 [§3.1.3 Get Task](https://a2a-protocol.org/latest/specification/#313-get-task)、REST [§11.3.2](https://a2a-protocol.org/latest/specification/#1132-task-operations)、查询参数命名 [§11.5](https://a2a-protocol.org/latest/specification/#115-query-parameter-naming-for-request-parameters)、`historyLength` [§3.2.4](https://a2a-protocol.org/latest/specification/#324-history-length-semantics)、返回 [§4.1.1 Task](https://a2a-protocol.org/latest/specification/#411-task)。

**入参：** 路径上的任务（Task）号。可选 `historyLength=0`（本期不取聊天史）。

**出参：** 与第 5 节 `task` 对象相同。`artifacts` 必须与该任务最后一帧完整 Artifact 一致（见第 6.2 节推帧前持久化）。

已有句柄时 **只准查、不准再建**。`400` / 超时：本轮保持 `running`，不换号。任务（Task）不存在：`failed`。

---

## 8. 取消　`POST /tasks/{id}:cancel`

规范：操作 [§3.1.5 Cancel Task](https://a2a-protocol.org/latest/specification/#315-cancel-task)、REST [§11.3.2](https://a2a-protocol.org/latest/specification/#1132-task-operations)、重复取消 [§3.3.1 Idempotency](https://a2a-protocol.org/latest/specification/#331-idempotency)。

由节点 7 终止闸触发。无句柄则不调。

**入参：** 路径任务（Task）号，体可空 `{}`。  
**出参：** 取消后的 `task`，或空对象。重复取消视为成功。

---

## 9. 状态对照

规范：生命周期枚举 [§4.1.3 TaskState](https://a2a-protocol.org/latest/specification/#413-taskstate)、状态容器 [§4.1.2 TaskStatus](https://a2a-protocol.org/latest/specification/#412-taskstatus)。规范 JSON 短名常见为 `working` / `input-required` 等，枚举正式名为 `TASK_STATE_WORKING` / `TASK_STATE_INPUT_REQUIRED`。等人补材料见 [§3.4.3](https://a2a-protocol.org/latest/specification/#343-multi-turn-conversation-patterns)；任务内再鉴权 `auth-required` 见 [§7.6](https://a2a-protocol.org/latest/specification/#76-in-task-authorization)。

| A2A 任务（Task）                       | 规范 TaskState                                  | 工人 `status`     | 主图接着                                                    |
| ---------------------------------- | --------------------------------------------- | --------------- | ------------------------------------------------------- |
| `submitted` / `working` 等非终态       | `TASK_STATE_SUBMITTED` / `TASK_STATE_WORKING` | `running`       | 节点 8 出进度；再查询路径见第 10 节（一期默认关出站 GET）                      |
| `input-required`                   | `TASK_STATE_INPUT_REQUIRED`                   | `waiting_hitl`  | 节点 8 出确认卡；回传直通节点 5                                      |
| Artifact.`need_clarify`            | （场站业务态，规范无）                                   | `need_clarify`  | 节点 8 出澄清 / 补充卡                                          |
| Artifact.`need_delegate`           | （场站业务态，规范无）                                   | `need_delegate` | 节点 3 再派                                                 |
| `completed` + 结构化 `output`         | `TASK_STATE_COMPLETED`                        | `completed`     | 节点 7 验收                                                 |
| `failed` / `rejected` / `canceled` | `TASK_STATE_FAILED` / `REJECTED` / `CANCELED` | `failed`        | 未超主图再规划预算则回节点 3，否则终止闸。预算次数 / 时长见《LangGraph 主图设计》，本标准不另定 |

确认卡映射（与《场站智能大脑异构智能体接入方案》第 8 节一致）：

| 大脑卡片字段                                | 来源                                                                         |
| ------------------------------------- | -------------------------------------------------------------------------- |
| `pending_node`                        | `{agent_id}:remote:{interrupt_id}`                                         |
| `gate`                                | `remote`                                                                   |
| `assignee_role`                       | 本步契约岗位；对方不指定                                                               |
| `options`                             | Artifact.`options[]`（`id` + `label`）。没有结构化选项则一张「提交」+ 附言。**禁止**用模型从散文抽 `id` |
| `allow_comment` / `allow_attachments` | 需要补一句 / 补图时为 true                                                          |

---

## 10. 大脑侧调用顺序（厂家按此实现即可）

顺序本身是场站编排。每一步对应规范操作：拉名片（Agent Card）[§8.2](https://a2a-protocol.org/latest/specification/#82-discovery-mechanisms) → Send Streaming Message [§3.1.2](https://a2a-protocol.org/latest/specification/#312-send-streaming-message) → Get Task [§3.1.3](https://a2a-protocol.org/latest/specification/#313-get-task) → 点卡续跑仍走 [§3.1.2](https://a2a-protocol.org/latest/specification/#312-send-streaming-message)（带 `message.taskId`）→ Cancel Task [§3.1.5](https://a2a-protocol.org/latest/specification/#315-cancel-task)。一期不对同一任务再 Subscribe [§3.1.6](https://a2a-protocol.org/latest/specification/#316-subscribe-to-task)。

```text
启动 / 派发前：拉名片（Agent Card）（streaming 必须为 true；失败即不可用）
无任务（Task）号：message:stream（新建）→ 第一帧保存对方 task.id → 读到终态 / 等人 / 租约
已有任务（Task）号且非点卡：GET task（不再开流）
点卡回传：message:stream（taskId=对方旧任务号，Parts=翻译后的人回，不带 card_reply）
租约到点仍 working：断开 SSE，本轮 running，不断开对方进程
终止闸：cancel
```

主图不 `sleep`。厂家侧：断流后任务继续跑，随时可用 `GET /tasks/{id}` 取终态。本标准 **不** 向厂家开 webhook / 列任务 / 平台 tick。

大脑侧 `running` 且已有 `remote.handle` 时，再查询只有三条路：

1. 人点卡走接口 C，或报警 / 系统委托走接口 A，入站后再 GET。
2. 大脑适配器按注册表间隔对该 handle **出站 GET**（不是平台催办入口，厂家只实现第 7 节）。一期 **默认关闭**。
3. 默认关闭时：做不到在 `lease_seconds` 内给出终态或 `input-required` 的智能体，**不得**登记为应急工人。

一期不把「产品指定下一轮」当成闭环。

---

## 11. 待讨论

1. REST 与 JSON-RPC：本期只强制 HTTP+JSON REST，厂家不必实现 JSON-RPC。若有厂家只提供 JSON-RPC，是否拒收还是大脑加适配（建议拒收）。
2. `auth-required`（`TASK_STATE_AUTH_REQUIRED`）是失败还是交人工。规范：[§4.1.3](https://a2a-protocol.org/latest/specification/#413-taskstate)、任务内鉴权 [§7.6](https://a2a-protocol.org/latest/specification/#76-in-task-authorization)。
3. Artifact 与任务（Task） `input-required` 同时出现时以谁为准（建议任务状态优先，见第 4.2 节对照表）。
4. 集团 WeAgent 若将来暴露 A2A，是否允许同一应用从 HTTP 版迁到本标准（同一 `agent_id` 仍只登记一种 runtime）。
5. 流式增量要不要在节点 6 读流过程中多次调接口 B（本期明确 **不**，整段 `speech` 一次出口）。
6. `input-required` 后厂家是否必须关流（建议关；大脑见到该状态也会主动断开）。
7. 一期要不要打开第 10 节的大脑出站 GET 补查（默认关）。打开则登记 `poll_after_lease` 间隔。
8. 一期要不要做 §7.3 出站鉴权（名片 `securitySchemes` + HTTP 头）。公开拉名片是否也要鉴权。

---

## 12. 厂家接入验收（怎么算接完）

下列均须可演示。大脑侧条目厂家配合即可。

| #   | 场景                    | 期望                                                        |
| --- | --------------------- | --------------------------------------------------------- |
| 1   | 拉名片                   | `200`、`streaming=true`、有 `skills`；中间缓存不得把死服务说成活           |
| 2   | 新建流                   | 第一帧是带 `id` 的 `task`；禁止 message-only                       |
| 3   | 断流续跑                  | 推 Artifact 后断开 SSE → `GET /tasks/{id}` 仍能拿到最后一帧完整产物       |
| 4   | 租约到点                  | 大脑断开 SSE 后厂家进程继续；随后 GET 能取终态或 `working`                   |
| 5   | 幂等重发                  | 同一 `messageId` 不双建任务                                      |
| 6   | 等人                    | Task=`input-required`；有选项则 Artifact.`options[].id` 可对账    |
| 7   | `need_delegate`       | Task=`completed` 且 Artifact.`status=need_delegate`，不当成功验收 |
| 8   | 名片 `503` / 摘 `skills` | 大脑不派新单；已有 handle 仍可查 / 取消                                 |
| 9   | 素材                    | 办公网能打开 `url`，或走 `raw` 且不超过契约体积                            |
| 10  | 红线                    | 对方不得要求向 DCS/SIS/ESD 下发                                    |
