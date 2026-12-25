> 路径注记：正文保留当时位置，参见[迁移对照](../../README.md)。

# LNG 安全经验知识智能体接口说明

> 归档说明：环境变量名称已按 LNG-054 更新，历史参数仅供本地金仓参考。当前场站配置见仓库根目录 .env.example。

更新时间为 2026-11-30。服务版本 `0.1.0`，入口在 `app/main.py`。

本文描述当前安全经验知识智能体对外提供的接口。字段和响应形状以源码核查修正稿为准，包括 `接口梳理输出/修正基线/01_安全经验知识智能体_接口梳理_P1P2修正.xlsx`、`接口梳理输出/修正基线/02_源码核查报告_P1P2修正.md` 和 `接口梳理输出/修正基线/当前仓库接口源码核查_P1P2修正.json`。问答信封、问句分类和配置项沿用 `docs/接口说明.md` 中与现行源码一致的部分。检索命中字段按现行源码写成 15 列加 `path`、`score`。

默认服务地址为 `http://127.0.0.1:8000`。下文路径均相对该地址。若 `A2A_PUBLIC_URL` 带有路径，五个 A2A 接口和 Agent Card 中的公开地址一起使用该路径前缀；业务 REST、健康检查和 `/brain` 不使用这个前缀。

## 1. 文档概述

| 项 | 说明 |
| --- | --- |
| 服务版本 | `0.1.0` |
| 服务地址 | 默认 `http://127.0.0.1:8000`。A2A 公开地址由 `A2A_PUBLIC_URL` 决定，默认与服务地址相同，且名片中的 URL 不以斜杠结尾 |
| 通信方式 | 业务 REST 与 A2A 的 JSON 接口使用 `application/json`，字符编码 UTF-8。`POST /message:stream` 使用 `text/event-stream`，每帧为 `data: ` 加一行 JSON，随后一个空行 |
| 鉴权 | 业务 REST、`/health`、`/ready` 和 Agent Card 没有鉴权。配置了 `A2A_BEARER_TOKEN` 时，Send、Stream、Get、Cancel 四个任务接口要求请求头 `Authorization: Bearer <令牌>`。未配置该变量时，这四个接口不校验令牌。令牌值不会出现在 Agent Card、任务库或错误正文中 |

引用正文只来自 KingbaseES 的现行叶子。Milvus 只返回 `leaf_id` 和相似度，不能把向量命中直接当作回答引用。

本服务只回答当前这一步。它不保存场站大脑的检查点，也不调用其他智能体。

## 2. 接口总体清单

接口按用途分类。FastAPI 自动提供的 `/openapi.json`、`/docs`、`/docs/oauth2-redirect`、`/redoc` 不纳入本文。

| 分类 | 处理方式 |
| --- | --- |
| A2A 五个接口 | 正式智能大脑对接接口 |
| 现有业务 REST | 按实际用途编写，并注明调用方确认状态 |
| `/health`、`/ready` | 运维接口 |
| `/brain` | 独立列为模拟页面，不作为业务 API |

### 2.1 A2A 1.0

这五个接口是智能大脑对接本智能体的正式入口。本仓库内没有调用点，调用方按基线用途标为待确认。

| 接口 | 方法 | 路径 | 作用 | 调用方 |
| --- | --- | --- | --- | --- |
| Agent Card | `GET` | `/.well-known/agent-card.json` | 读取智能体名片 | 待确认。基线用途为智能大脑发现本智能体 |
| Send Message | `POST` | `/message:send` | 提交一条消息并取得任务 | 待确认。基线用途为智能大脑提交任务 |
| Stream Message | `POST` | `/message:stream` | 提交一条消息并接收 SSE | 待确认。基线用途为智能大脑流式调用 |
| Get Task | `GET` | `/tasks/{task_id}` | 读取任务快照 | 待确认。基线用途为智能大脑读取任务 |
| Cancel Task | `POST` | `/tasks/{task_id}:cancel` | 取消未结束的任务 | 待确认。基线用途为智能大脑取消任务 |

### 2.2 业务 REST

| 接口 | 方法 | 路径 | 作用 | 调用方 |
| --- | --- | --- | --- | --- |
| 知识问答 | `POST` | `/v1/knowledge/query` | 一次分类、检索和原文作答 | 待确认。基线用途为独立问答 |
| 知识检索 | `POST` | `/v1/knowledge/search` | 同时返回关键词命中和向量命中，不生成回答 | 待确认。基线用途为独立检索或调试 |
| 工人调用 | `POST` | `/v1/agent/safety_experience_kb/invoke` | 场站工人信封的单步调用 | 仓库内为 `web/brain.html`。外部大脑待确认。基线用途为正式工人入口 |
| 现行叶子读取 | `GET` | `/v1/kb/leaves/{leaf_id}` | 读取一条现行叶子 | 待确认。基线用途为原文回查 |
| 复核入库 | `POST` | `/v1/kb/ingest` | 按复核结果幂等写入 KingbaseES，正文变化时重写向量 | 待确认。基线用途为知识库维护 |
| Milvus 集合列表 | `GET` | `/v1/admin/milvus/collections` | 列出集合、行数和字段定义 | 待确认。基线用途为运维查看 |
| Milvus 集合抽样 | `GET` | `/v1/admin/milvus/collections/{name}/sample` | 抽样主键和向量前几维 | 待确认。基线用途为运维查看 |
| Milvus 向量检索 | `POST` | `/v1/admin/milvus/search` | 按问句召回主键和分数 | 待确认。基线用途为运维查看 |

A2A 默认执行器和工人入口都调用同一次知识问答。问答图不负责任务状态。A2A 的任务号、SSE、幂等和 Artifact 由任务层和 SQLite 管理。

### 2.3 运维接口

| 接口 | 方法 | 路径 | 作用 | 调用方 |
| --- | --- | --- | --- | --- |
| 健康检查 | `GET` | `/health` | 进程存活 | 仓库内为 `web/brain.html`。容器编排待确认 |
| 依赖就绪检查 | `GET` | `/ready` | 报告配置是否写齐，不探测数据库或向量库是否连通 | 仓库内为 `web/brain.html`。容器编排待确认 |

### 2.4 模拟页面

| 接口 | 方法 | 路径 | 作用 | 调用方 |
| --- | --- | --- | --- | --- |
| 模拟大脑页面 | `GET` | `/brain` | 返回 `web/brain.html`，`Content-Type` 为 `text/html` | 开发调试 |

该页面把请求发到 `POST /v1/agent/safety_experience_kb/invoke`，并读取 `/health`、`/ready`。它用来在浏览器里看单步调用，不是场站大脑进程，也不作为业务 API。

## 3. A2A 1.0 接口

四个任务接口都要求请求头 `A2A-Version: 1.0`。Send 和 Stream 还要求 `Content-Type: application/json`。Get 和 Cancel 不要求 JSON 内容类型；Cancel 的正文若非空，则必须是 JSON 对象。协议错误使用 `google.rpc.Status` 结构，见第 7 节。未知字段会被忽略。`card_reply` 不能出现在消息或工人 data 中。

入站消息至少包含一个 `mediaType` 为 `application/json` 的 data Part。每个 Part 恰好包含 `text`、`raw`、`url`、`data` 之一。`raw` 必须是 base64，解码后不超过 2 MiB。`role` 必须是 `ROLE_USER`。`messageId` 非空。`taskId` 可省略；空字符串按未提供处理。`contextId` 可省略。

工人 data 与第 5.3 节的 REST 工人请求不是同一个信封。A2A 读取的是下面这个对象：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `schema` | 必填，固定 `lng.station.worker.input/v1` | 不符合则拒绝，并且不创建任务 |
| `trace_id` | 可选字符串 | 写入任务表并用于日志。省略时不写入 |
| `actor.user_id` | 必填，非空字符串 | 只做请求校验。不进入问答，不写入任务表或 Artifact |
| `actor.role`、`actor.org` | 可选 | 随校验对象保留，不进入问答 |
| `contract` | 必填对象 | 当前只要求它是对象，例如 `{"intent":"knowledge_qa"}` |
| `step_input` | 必填，形状与第 5.3 节相同 | `question` 成为本次问答。`ontology_pack` 进入路径 1。`object_ids` 只进入前置判定、图 state 和 configurable，不进入路径 1，也不改变检索 |

`message.taskId` 表示续跑已有的 A2A 任务，不等于工人信封里的业务 `task_id`。A2A data 不使用 REST 工人请求中的 `task_id`、`request_id`。

成功任务的公共形状如下。Send 把它包在 `task` 里。Get 和 Cancel 直接返回这个对象。

| 字段 | 说明 |
| --- | --- |
| `id` | A2A 任务 ID。新任务由服务生成 |
| `contextId` | 上下文 ID。请求未提供时由服务生成 |
| `status.state` | `TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_INPUT_REQUIRED`、`TASK_STATE_CANCELED` 之一。`TASK_STATE_REJECTED` 和 `TASK_STATE_AUTH_REQUIRED` 在协议中存在，当前默认执行路径不进入 |
| `status.message` | 一条服务端消息，`role` 为 `ROLE_AGENT`，恰好一个 text Part |
| `artifacts` | 已落库的产物。执行完成前为空数组 |

一个产物包含 `artifactId` 和一个 JSON data Part。data 固定为：

| 字段 | 说明 |
| --- | --- |
| `schema` | `lng.station.worker.output/v1` |
| `status` | `completed`、`need_delegate`、`need_clarify` 或 `failed` |
| `output` | 第 5.1 节的问答 `output`。范围外时仍保留原 `output`，`answer_status` 为 `out_of_scope` |
| `speech` | 面向对话的文本 |
| `progress` | 固定 `{"link":"","milestone":"","percent":0}`，不是逐步百分比 |
| `options` | 由 `cards` 中同时具备非空 `id` 和 `label` 的项组成。当前问答不生成卡片，因此为 `[]` |
| `delegate_to` | 范围外时为 `emergency` 或 `realtime_query`，否则为 `null` |

当前默认问答把已回答和冲突映射为任务 `TASK_STATE_COMPLETED`、产物 `completed`。范围外映射为任务 `TASK_STATE_COMPLETED`、产物 `need_delegate`。金仓稳定失败映射为任务 `TASK_STATE_FAILED`、产物 `failed`。协议层可以承接 `need_clarify` 并进入 `TASK_STATE_INPUT_REQUIRED`，但现行问答图不会主动产出该状态。

### 3.1 Agent Card

`GET /.well-known/agent-card.json`

不要求 `A2A-Version`，也不要求 Bearer。响应头 `Cache-Control: no-store`。

```json
{
  "name": "安全经验知识库",
  "description": "检索安全经验知识，核对证据并回答知识问题",
  "version": "0.1.0",
  "supportedInterfaces": [
    {
      "url": "http://127.0.0.1:8000",
      "protocolBinding": "HTTP+JSON",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "extendedAgentCard": false
  },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "safety_experience_kb",
      "name": "安全经验知识问答",
      "description": "根据问句检索现行安全条款、案例和定义，核对原文后返回答案和出处",
      "tags": ["knowledge_qa", "safety"],
      "inputModes": ["application/json"],
      "outputModes": ["application/json"]
    }
  ]
}
```

配置了 `A2A_BEARER_TOKEN` 时，名片增加 `securitySchemes.bearer` 和对应的 `securityRequirements`，其中只有方案名，没有令牌值。

### 3.2 Send Message

`POST /message:send`

提交消息。首次请求不带 `message.taskId` 时创建任务。成功正文是 `{"task": Task}`，不是裸 Task。

`configuration.returnImmediately` 为 `true` 时，新任务在进入 `TASK_STATE_WORKING` 后立即返回，问答在后台继续。省略或为 `false` 时，调用会等到任务进入终态、`INPUT_REQUIRED`，或超过 `A2A_SEND_WAIT_SECONDS`。该项默认 90 秒。超时返回 HTTP 504，任务不取消，可用 Get 再读。

相同 `messageId` 再次提交时返回原任务，不重复执行。

### 3.3 Stream Message

`POST /message:stream`

请求体与 Send 相同。成功响应的 `Content-Type` 为 `text/event-stream`。每一帧的 JSON 恰好包含 `task`、`artifactUpdate`、`statusUpdate` 之一。

首次执行的顺序是：

1. `task`：此时任务已是 `TASK_STATE_WORKING`，`artifacts` 仍为空。
2. `artifactUpdate`：产物已经写入 SQLite 之后发出。
3. `statusUpdate`：终态。`status.state` 为 `TASK_STATE_COMPLETED` 或 `TASK_STATE_FAILED`。

同一 `messageId` 的幂等重放只发送 `task` 帧，没有 `artifactUpdate` 和 `statusUpdate`。

客户端断开 SSE 不会停止已经启动的任务。之后用 Get 读取落库结果。

### 3.4 Get Task

`GET /tasks/{task_id}`

成功正文是裸 Task，顶层为 `id`、`contextId`、`status`、`artifacts`。

查询参数 `historyLength` 只接受空或非负整数。当前组装任务时不填写 `history`，因此即使传入该参数，响应里也不会出现 `history`。

任务不存在时 HTTP 404。

### 3.5 Cancel Task

`POST /tasks/{task_id}:cancel`

正文可省略。非空正文必须是 JSON 对象，内容不参与取消判断。

`TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED` 可以取消。成功后返回更新过的裸 Task，`status.state` 为 `TASK_STATE_CANCELED`。已经完成、失败、取消或拒绝的任务返回 HTTP 400，原因 `TASK_NOT_CANCELABLE`。取消之后才结束的执行结果会被丢弃，不会把任务改回完成。

## 4. 任务生命周期与 SSE

任务保存在 SQLite，默认文件为 `data/a2a_tasks.sqlite`，可由 `A2A_SQLITE_PATH` 改。库内有 `tasks`、`messages`、`artifacts` 三张表。`Authorization` 和 Bearer 不入库。当前部署按单进程使用。多个进程共用这个库时，后启动的进程会把其他进程仍在执行的 `SUBMITTED`、`WORKING` 任务收成失败。

| 状态 | 进入方式 | 之后 | 持久化 |
| --- | --- | --- | --- |
| `TASK_STATE_SUBMITTED` | 新消息写入任务 | 随即进入 `WORKING` | `tasks`、`messages` |
| `TASK_STATE_WORKING` | 开始执行，或澄清后续跑 | 执行问答，或被取消 | `tasks` |
| `TASK_STATE_COMPLETED` | 已回答、冲突，或范围外需要移交 | 终态 | `tasks`、`artifacts` |
| `TASK_STATE_FAILED` | 问答失败、工人异常，或进程重启时回收未完成任务 | 终态 | `tasks`、`artifacts` |
| `TASK_STATE_INPUT_REQUIRED` | 适配层收到 `need_clarify` | 可用新的 `messageId` 续跑。现行问答不会主动进入 | `tasks`、`artifacts` |
| `TASK_STATE_CANCELED` | Cancel | 终态。迟到的完成结果丢弃 | `tasks`、状态消息 |

幂等以 `message.messageId` 为准。相同消息 ID 返回原任务，流只重放一帧 `task`。续跑必须使用新的 `messageId`，并带上已有 `taskId`。`request_id` 只在 REST 工人入口回传，A2A 任务表没有独立列。

断流后任务继续执行。调用方重新连接时使用 Get，而不是用同一个 `messageId` 再开一条流。后者只会拿到当时的任务快照。

进程启动时回收残留的 `SUBMITTED` 和 `WORKING`，写成 `TASK_STATE_FAILED`。已经完成、取消或等待输入的任务不受影响。

SSE 帧是协议事件。工人 REST 的 `progress` 固定为 `{}`，Artifact 内的 `progress` 固定为空链路、空里程碑和 `percent: 0`。不能把这些字段当成百分比进度。

## 5. 原有 REST 接口

业务 REST 没有鉴权。请求体不符合字段约束时，HTTP 422，正文为校验 `detail` 数组。业务主动拒绝时 HTTP 400，`detail` 为字符串。

### 5.1 知识问答

`POST /v1/knowledge/query`

调用方待确认。对一个问句做分类、检索和原文作答。

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 问句 |
| `limit` | 可选，1 到 5，默认 5 | 最终引用条数。检索召回不少于 8 条，再按问句类型截断 |

成功和金仓失败都使用同一套信封：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `status` | string | `completed` 或 `failed`。范围外时顶层仍是 `completed` |
| `speech` | string | 面向对话的文本。有引用时，每段是叶子原文，下一行是出处 |
| `output` | object | 结构化结果 |
| `cards` | array | 恒为 `[]` |

`output`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `answer_status` | string | `answered`、`conflict`、`not_found`、`out_of_scope` |
| `question_type` | string 或 null | 十类知识问句之一。超出知识问答时为 `null` |
| `paths_used` | array[string] | `keyword`、`vector`。范围外或失败时为 `[]` |
| `citations` | array | 引用，最多 5 条 |
| `conflicts` | array | 同一限值名称、同一条件下的矛盾 |
| `suggest_intent` | string 或 null | 范围外时为 `emergency` 或 `realtime_query`，否则为 `null` |
| `ontology` | object | 仅知识问答且金仓检索未失败时出现 |
| `conclusion` | string | 仅在配置了 LLM，且收束句通过原文校验时出现 |
| `error` | string | 仅失败时出现，值为 `kingbase_unavailable` |

`ontology` 含 `adapter`、`ran`、`called_remote`、`aligned`、`leaf_ids`。当前适配器为 `empty`，`called_remote` 恒为 `false`。路径 1 的叶子 ID 记在 `leaf_ids`，不会单独成为引用。

一条引用含字符串字段 `leaf_id`、`doc_name`、`title_name`、`locator`、`quote`、`level`。`quote` 是 KingbaseES 中的 `text`。一条冲突含 `limit_name`、`leaf_ids`、`selected_leaf_id`、`note`。能判断更严的一条时给出 `selected_leaf_id`，同一层级或无法比较时为 `null`。

| `answer_status` | `speech` |
| --- | --- |
| `answered` | 引用原文及出处。配置了 LLM 且收束句合格时，收束句放在引用之前 |
| `conflict` | 同上，并按冲突规则加一句说明 |
| `not_found` | 条款类：「库中没有找到与该问题对应的现行条款。」案例类：「库中没有对应案例。」概念类：「库中无定义。」 |
| `out_of_scope` | 应急：「这个问题交给应急处置。」实时或统计：「这个问题交给实时或统计查询。」 |

问句在服务内分类。调用方传入的 `question_type` 不覆盖这个结果。

| 范围 | 触发词（问句去掉空白后包含即命中，先匹配者生效） | 结果 |
| --- | --- | --- |
| 应急 | 这边漏了、闻到、着火、起火、爆炸了、有人受伤、紧急停 | 不检索。`suggest_intent=emergency` |
| 实时或统计 | 现在、本月、这个月、今天、多少吨、实时、未关闭、统计 | 不检索。`suggest_intent=realtime_query` |
| 知识问答 | 案例、事故通报、曾经发生 | 案例经验类 |
| 知识问答 | 区别、差异、不同点、比较 | 比较差异类 |
| 知识问答 | 哪一条、第几条、在哪一、哪个文件 | 查找定位类 |
| 知识问答 | 谁负责、谁审批、职责、由谁、哪个岗位 | 职责归属类 |
| 知识问答 | 能不能、可不可以、是否可以、能否、允许、禁止 | 是否判定类 |
| 知识问答 | 多少、几级、范围、限值、不低于、不超过、浓度 | 数值参数类 |
| 知识问答 | 怎么、如何、步骤、流程、处置、怎么办 | 流程步骤类 |
| 知识问答 | 什么是、什么意思、含义、定义、指的是 | 概念原理类 |
| 知识问答 | 材质、属性、规格 | 物料设备属性类 |
| 知识问答 | 以上都不命中 | 条款规定类 |

知识问题同时走本体、KingbaseES 关键词和 Milvus 向量。条款规定类、数值参数类、物料设备属性类只保留关键词也命中的向量叶子。向量检索失败时仍用关键词结果作答，`paths_used` 只有 `keyword`，不因此返回 503。金仓关键词检索失败时 HTTP 503，信封内 `status` 为 `failed`，`speech` 为「知识库暂时不可用。」，`output.error` 为 `kingbase_unavailable`。异常原文不返回给调用方。

配置了 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 时，已回答或存在冲突的结果会尝试在 `speech` 前加一句收束，并写入 `output.conclusion`。收束句若引入原文没有的数字、条款号或义务词（严禁、不得、禁止、应当），或模型调用失败，则保持原来的引用文本，不写 `conclusion`。

### 5.2 知识检索

`POST /v1/knowledge/search`

调用方待确认。同时返回两路命中，不分类、不生成 `speech`。

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 问句 |
| `limit` | 可选，1 到 20，默认 5 | 每一路的条数上限 |

关键词检索在去掉所有空白后不足两个字符时返回空列表。向量检索在去掉首尾空白后不足两个字符时返回空列表。两路都空时 HTTP 仍是 200。路由本身不对一个字符返回 400。本接口不把依赖失败收成 503；KingbaseES 或 Milvus 失败时由框架返回 500。

响应只有 `keyword` 和 `vector` 两个数组。每个元素是下面 15 个字段，再加上 `path` 和 `score`，不是现行叶子的 23 个字段：

`leaf_id`、`doc_id`、`doc_name`、`title_name`、`locator`、`leaf_type`、`text`、`keywords`、`obligation`、`limit_name`、`limit_value`、`limit_unit`、`limit_condition`、`level`、`valid`、`path`、`score`。

没有 `question_types`、`work_type`、`post`、`equipment_type`、`area`、`hazard`、`safety_topic`、`ontology_refs`。`path` 为 `keyword` 或 `vector`。关键词分数来自标题、定位、正文和标签的重合。向量分数是 Milvus 的 distance。向量命中会先回查 KingbaseES，查不到现行叶子的 ID 会被丢掉。

### 5.3 工人调用

`POST /v1/agent/safety_experience_kb/invoke`

仓库内调用方是 `web/brain.html`。外部场站大脑待确认。本接口只回答当前这一步，不保存检查点，不调用其他智能体。`answer` 与 `slice` 走同一条作答路径。

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `task_id` | 必填，非空 | 原样回传。不是 A2A 的 `task.id` |
| `request_id` | 必填，非空 | 原样回传 |
| `trace_id` | 必填，非空 | 原样回传。本接口不写 A2A 任务表 |
| `actor.user_id` | 必填，非空 | 只做请求校验，不进入问答 |
| `step_input.mode` | 必填 | `answer` 或 `slice` |
| `step_input.question` | 必填，非空 | 本步问句 |
| `step_input.question_type` | 可选 | 接收后不参与分类 |
| `step_input.entities.work_type` | 可选，字符串数组，默认 `[]` | 接收后不参与检索 |
| `step_input.entities.object_ids` | 可选，字符串数组，默认 `[]` | 进入前置判定、图 state 和 configurable。不进入路径 1，不改变检索 |
| `step_input.ontology_pack.posts` | 可选，数组，默认 `[]` | 非空时路径 1 会执行 |
| `step_input.ontology_pack.equipment` | 可选，数组，默认 `[]` | 同上 |
| `step_input.ontology_pack.leaf_ids` | 可选，字符串数组，默认 `[]` | 非空时路径 1 会执行。这些 ID 不会直接变成引用 |
| `step_input.prior_turn` | 可选对象 | 接收后不参与作答 |

响应在问答信封之外回传三个标识。`progress` 固定为 `{}`，`remote` 固定为 `{}`，`cards` 为数组。`output` 与第 5.1 节相同。范围外仍由本接口完成，顶层 `status` 为 `completed`，`suggest_intent` 指出应交由哪一类能力处理，响应里没有转调字段。金仓失败时 HTTP 503，三个标识仍然回传。

### 5.4 现行叶子读取

`GET /v1/kb/leaves/{leaf_id}`

调用方待确认。按叶子 ID 读取一条 `valid = 现行` 的记录，返回 23 个字段。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `leaf_id` | string | 是 | 主键，形如 `kb-safety-2026-` 加 12 位十六进制 |
| `doc_id` | string | 是 | 文件 ID |
| `doc_name` | string | 是 | 文件名 |
| `title_name` | string | 是 | 标题 |
| `locator` | string | 是 | 条款定位 |
| `leaf_type` | string | 是 | `clause`、`step`、`case`、`check_item`、`limit`、`definition`、`responsibility` |
| `question_types` | array[string] | 是 | 该叶子适用的知识问句类型 |
| `text` | string | 是 | 引用正文 |
| `keywords` | array[string] | 是 | 关键词 |
| `obligation` | string | 是 | `shall`、`shall_not`、`may` 或空字符串 |
| `limit_name` | string 或 null | 否 | 限值名称。四个限值字段同空或同有值 |
| `limit_value` | string 或 null | 否 | 限值 |
| `limit_unit` | string 或 null | 否 | 单位 |
| `limit_condition` | string 或 null | 否 | 适用条件 |
| `work_type` | array[string] | 是 | 作业类型 |
| `post` | array[string] | 是 | 岗位 |
| `equipment_type` | array[string] | 是 | 设备类型 |
| `area` | array[string] | 是 | 区域 |
| `hazard` | array[string] | 是 | 危害 |
| `safety_topic` | array[string] | 是 | 安全主题 |
| `level` | string | 是 | 文件层级 |
| `valid` | string | 是 | 本接口只返回 `现行` |
| `ontology_refs` | array | 是 | 本体引用，元素为对象，可为空数组 |

| HTTP | 条件 |
| --- | --- |
| 200 | 找到现行叶子 |
| 404 | ID 为空、不存在，或该叶子不是现行。`detail` 为「现行叶子不存在」 |
| 503 | KingbaseES 不可用，`error` 为 `kingbase_unavailable` |

### 5.5 复核入库

`POST /v1/kb/ingest`

调用方待确认。把复核状态为「通过」的叶子按既有 `leaf_id` 写入 KingbaseES。重复调用更新同一 ID，不新编号。请求体可省略。路径相对于项目根目录，不能指向项目外。

| 字段 | 默认 |
| --- | --- |
| `leaves_path` | `artifacts/phase2/leaves.jsonl` |
| `review_path` | `artifacts/phase2/leaf_review.xlsx`，工作表「复核清单」 |
| `manifest_path` | `artifacts/phase2/leaf_manifest.json` |

成功响应固定包含 10 个键。`skipped` 是 `skipped_by_status` 各项之和。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `status` | string | 成功时为 `completed` |
| `approved` | integer | 复核通过的条数 |
| `skipped` | integer | 未通过而跳过的条数 |
| `skipped_by_status` | object | 按复核状态计数，如 `{"待复核": 2}` |
| `inserted` | integer | 新插入条数 |
| `updated` | integer | 已存在且规范化内容有变化的条数 |
| `unchanged` | integer | 规范化内容相同、未改写的条数 |
| `milvus_upserted` | integer | 因正文 `text` 变化而重写向量的条数 |
| `generated_leaf_ids` | integer | 恒为 `0` |
| `leaf_count` | integer | 写入后 `kb.kb_leaf` 的总行数 |

只改标签、不改正文时，该条可以计入 `updated`，同时 `milvus_upserted` 不增加。未通过复核的叶子不会写入。向量重写需要本机 bge-m3 和可连接的 Milvus。

| HTTP | 条件 |
| --- | --- |
| 200 | 入库完成 |
| 400 | 路径超出项目目录，或 JSONL 字段校验失败。`detail` 为原因 |
| 503 | 其他失败，`error` 为 `ingest_failed` |

### 5.6 Milvus 管理

三个接口都是只读运维入口，调用方待确认。响应中没有条款正文。Milvus 不可用或向量模型无法加载时返回 503，`error` 为 `milvus_unavailable`。

`GET /v1/admin/milvus/collections` 返回 `collections`，没有顶层 `collection`。每个元素含 `name`、`row_count`、`fields`。字段元素含 `name`、`type`、`primary`，并按字段类型带可选的 `dimension` 或 `max_length`。

`GET /v1/admin/milvus/collections/{name}/sample` 的查询参数 `limit` 默认 5，服务端限制在 1 到 20。响应含 `collection` 和 `samples`。向量收成可选的 `vector_dimension` 和 `vector_preview`。`vector_preview` 最多 8 个数，保留 6 位小数。集合不存在时 HTTP 404，`detail` 为「集合不存在」。

`POST /v1/admin/milvus/search`：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 去掉首尾空白后不足两个字符时 HTTP 400，`detail` 为「问句至少两个字」 |
| `collection` | 可选，默认 `clause_chunks` | 集合名 |
| `limit` | 可选，1 到 20，默认 5 | 召回条数 |

成功响应含 `collection`、`query` 和 `hits`。`query` 是去掉首尾空白后的问句。`hits` 每项只有 `leaf_id` 和 `score`。集合不存在时 HTTP 404。

## 6. 健康检查与部署辅助

### 6.1 `GET /health`

```json
{"status": "ok", "service": "lng-safety-kb"}
```

`service` 取环境变量 `APP_NAME`，默认 `lng-safety-kb`。

### 6.2 `GET /ready`

报告配置是否写齐，不连接 KingbaseES 或 Milvus。

```json
{
  "status": "ready",
  "llm_configured": true,
  "embedding_model_exists": true,
  "kingbase_configured": true,
  "milvus_configured": true,
  "ontology_adapter": "empty",
  "ontology_remote": false
}
```

`status` 只由 LLM 是否配置决定。`LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 三项都有值时为 `ready`，否则为 `degraded`。其余布尔字段不改变 `status`。`embedding_model_exists` 表示 `BGE_MODEL_PATH` 指向的目录存在。`kingbase_configured`、`milvus_configured` 表示对应连接串非空。`ontology_adapter` 固定为 `empty`，`ontology_remote` 固定为 `false`。

### 6.3 相关配置

| 配置 | 默认 | 作用 |
| --- | --- | --- |
| `APP_NAME` | `lng-safety-kb` | `/health` 的 `service` |
| `A2A_PUBLIC_URL` | `http://127.0.0.1:8000` | Agent Card 的公开 URL，以及五个 A2A 路由的路径前缀 |
| `A2A_BEARER_TOKEN` | 空 | 非空时四个任务接口要求 Bearer。名片只声明方案，不写出令牌 |
| `A2A_SEND_WAIT_SECONDS` | `90` | Send 在非立即返回时的等待秒数 |
| `A2A_SQLITE_PATH` | `data/a2a_tasks.sqlite` | 任务库。相对路径相对项目根目录 |
| `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` | 空 | 决定 `/ready` 的 `status`，并决定能否尝试收束句 |
| `BGE_MODEL_PATH` | 本机 Hugging Face 缓存中的 bge-m3 目录 | 向量入库和向量检索 |
| `MILVUS_URI` | `http://127.0.0.1:19530` | Milvus 连接串。非空则 `milvus_configured` 为 true |
| `MILVUS_TOKEN` | 空 | Milvus 令牌，不出现在接口响应中 |
| `OPENGAUSS_URL` | `jdbc:kingbase8://127.0.0.1:54321/lng_kb` | 只用于 `/ready` 判断连接串是否非空 |

KingbaseES 的实际连接还使用 `OPENGAUSS_HOST`、`OPENGAUSS_PORT`、`OPENGAUSS_USER`、`OPENGAUSS_DB` 和密码配置，见 `docs/部署运行手册.md`。密码、API Key 和 Bearer 只放在本机环境，不写入接口响应。

## 7. 请求响应示例及错误说明

含中文的 JSON 要用 UTF-8 字节发送。

### 7.1 知识问答

请求：

```json
{"query": "泄漏后怎么处置", "limit": 3}
```

已回答时：

```json
{
  "status": "completed",
  "speech": "……原文……\n出处：《文件名》第三条（二）。",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-aaaaaaaaaaaa",
        "doc_name": "文件名",
        "title_name": "泄漏处置",
        "locator": "第三条（二）",
        "quote": "……原文……",
        "level": "企业"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": false,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    }
  },
  "cards": []
}
```

范围外时顶层 `status` 仍为 `completed`，`output.answer_status` 为 `out_of_scope`，`suggest_intent` 为 `emergency` 或 `realtime_query`，`paths_used` 为 `[]`。

金仓失败时 HTTP 503。`question_type` 仍是服务内分类结果，响应里没有 `ontology`：

```json
{
  "status": "failed",
  "speech": "知识库暂时不可用。",
  "output": {
    "answer_status": "not_found",
    "question_type": "流程步骤类",
    "paths_used": [],
    "citations": [],
    "conflicts": [],
    "suggest_intent": null,
    "error": "kingbase_unavailable"
  },
  "cards": []
}
```

工人调用失败时在这个信封外保留回传的 `task_id`、`request_id`、`trace_id`，并带上 `"progress": {}` 和 `"remote": {}`。

### 7.2 知识检索

```json
{"query": "泄漏后怎么处置", "limit": 5}
```

```json
{
  "keyword": [
    {
      "leaf_id": "kb-safety-2026-aaaaaaaaaaaa",
      "doc_id": "doc-1",
      "doc_name": "文件名",
      "title_name": "泄漏处置",
      "locator": "第三条（二）",
      "leaf_type": "step",
      "text": "……原文……",
      "keywords": ["泄漏"],
      "obligation": "",
      "limit_name": null,
      "limit_value": null,
      "limit_unit": null,
      "limit_condition": null,
      "level": "企业",
      "valid": "现行",
      "path": "keyword",
      "score": 3
    }
  ],
  "vector": []
}
```

问句去掉空白后不足两个字符时，两个数组都是 `[]`，HTTP 200。

### 7.3 工人调用

```json
{
  "task_id": "task-1",
  "request_id": "req-1",
  "trace_id": "trace-1",
  "actor": {"user_id": "operator"},
  "step_input": {
    "mode": "answer",
    "question": "泄漏后怎么处置",
    "question_type": "流程步骤类",
    "entities": {"work_type": [], "object_ids": []},
    "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
    "prior_turn": null
  }
}
```

```json
{
  "task_id": "task-1",
  "request_id": "req-1",
  "trace_id": "trace-1",
  "status": "completed",
  "speech": "……",
  "output": {},
  "progress": {},
  "cards": [],
  "remote": {}
}
```

`output` 与知识问答相同。`progress` 和 `remote` 固定为空对象。

### 7.4 入库与 Milvus

入库可以提交空对象 `{}`。成功时 10 个键都在，例如：

```json
{
  "status": "completed",
  "approved": 10,
  "skipped": 2,
  "skipped_by_status": {"待复核": 2},
  "inserted": 8,
  "updated": 1,
  "unchanged": 1,
  "milvus_upserted": 1,
  "generated_leaf_ids": 0,
  "leaf_count": 105
}
```

集合列表：

```json
{
  "collections": [
    {
      "name": "clause_chunks",
      "row_count": 105,
      "fields": [
        {"name": "leaf_id", "type": "VARCHAR", "primary": true, "max_length": 64},
        {"name": "vector", "type": "FLOAT_VECTOR", "primary": false, "dimension": 1024}
      ]
    }
  ]
}
```

抽样：

```json
{
  "collection": "clause_chunks",
  "samples": [
    {
      "leaf_id": "kb-safety-2026-aaaaaaaaaaaa",
      "vector_dimension": 1024,
      "vector_preview": [0.012346, 0.008421]
    }
  ]
}
```

管理检索：

```json
{
  "collection": "clause_chunks",
  "query": "泄漏后怎么处置",
  "hits": [
    {"leaf_id": "kb-safety-2026-aaaaaaaaaaaa", "score": 0.81}
  ]
}
```

依赖不可用时，叶子读取、三个 Milvus 接口和入库使用短结构，而不是问答信封：

```json
{"status": "failed", "error": "kingbase_unavailable"}
```

| `error` | 接口 |
| --- | --- |
| `kingbase_unavailable` | `GET /v1/kb/leaves/{leaf_id}` |
| `milvus_unavailable` | 三个 Milvus 管理接口 |
| `ingest_failed` | `POST /v1/kb/ingest` 的非校验错误 |

### 7.5 A2A 消息

请求头：

```text
A2A-Version: 1.0
Content-Type: application/json
Authorization: Bearer <仅在配置了 A2A_BEARER_TOKEN 时需要>
```

`POST /message:send` 与 `POST /message:stream` 的正文：

```json
{
  "message": {
    "messageId": "msg-001",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-001",
          "actor": {"user_id": "user-001", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {
            "mode": "answer",
            "question": "泄漏后怎么处置",
            "question_type": "流程步骤类"
          }
        }
      }
    ]
  },
  "configuration": {"returnImmediately": false}
}
```

Send 成功：

```json
{
  "task": {
    "id": "0f1e2d3c-4b5a-6978-90ab-cdef12345678",
    "contextId": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "status": {
      "state": "TASK_STATE_COMPLETED",
      "message": {
        "messageId": "11111111-2222-3333-4444-555555555555",
        "role": "ROLE_AGENT",
        "taskId": "0f1e2d3c-4b5a-6978-90ab-cdef12345678",
        "contextId": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "parts": [{"text": "……原文……\n出处：《文件名》第三条（二）。"}]
      }
    },
    "artifacts": [
      {
        "artifactId": "artifact-001",
        "parts": [
          {
            "mediaType": "application/json",
            "data": {
              "schema": "lng.station.worker.output/v1",
              "status": "completed",
              "output": {},
              "progress": {"link": "", "milestone": "", "percent": 0},
              "speech": "……原文……\n出处：《文件名》第三条（二）。",
              "options": [],
              "delegate_to": null
            }
          }
        ]
      }
    ]
  }
}
```

`output` 与第 7.1 节相同。范围外时任务状态仍是 `TASK_STATE_COMPLETED`，产物 `status` 为 `need_delegate`，`delegate_to` 为 `emergency` 或 `realtime_query`。

Get 和 Cancel 成功时去掉外层 `task`，其余字段相同。`returnImmediately` 为 `true` 时，Send 的 `status.state` 为 `TASK_STATE_WORKING`，`artifacts` 为 `[]`。

Stream 首次执行的三帧：

```text
data: {"task":{"id":"0f1e2d3c-4b5a-6978-90ab-cdef12345678","contextId":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee","status":{"state":"TASK_STATE_WORKING","message":{"messageId":"11111111-2222-3333-4444-555555555555","role":"ROLE_AGENT","taskId":"0f1e2d3c-4b5a-6978-90ab-cdef12345678","contextId":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee","parts":[{"text":"正在检索安全经验知识。"}]}},"artifacts":[]}}

data: {"artifactUpdate":{"taskId":"0f1e2d3c-4b5a-6978-90ab-cdef12345678","contextId":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee","artifact":{"artifactId":"artifact-001","parts":[{"mediaType":"application/json","data":{"schema":"lng.station.worker.output/v1","status":"completed","output":{},"progress":{"link":"","milestone":"","percent":0},"speech":"……","options":[],"delegate_to":null}}]}}}

data: {"statusUpdate":{"taskId":"0f1e2d3c-4b5a-6978-90ab-cdef12345678","contextId":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee","status":{"state":"TASK_STATE_COMPLETED","message":{"messageId":"66666666-7777-8888-9999-aaaaaaaaaaaa","role":"ROLE_AGENT","taskId":"0f1e2d3c-4b5a-6978-90ab-cdef12345678","contextId":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee","parts":[{"text":"……"}]}}}}
```

同一 `messageId` 重放时只有第一帧。

协议错误的正文：

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "A2A-Version must be 1.0",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "VERSION_NOT_SUPPORTED",
        "domain": "a2a-protocol.org"
      }
    ]
  }
}
```

| HTTP | `reason` | 条件 |
| --- | --- | --- |
| 400 | `VERSION_NOT_SUPPORTED` | 四个任务接口的 `A2A-Version` 不是 `1.0` |
| 400 | `CONTENT_TYPE_NOT_SUPPORTED` | Send、Stream 的内容类型不是 JSON；Cancel 有正文但内容类型不是 JSON |
| 400 | `INVALID_ARGUMENT` | JSON 无法解析、消息或工人 data 不符合约束、`historyLength` 不是非负整数、上下文不匹配 |
| 400 | `UNSUPPORTED_OPERATION` | 当前任务状态不能接受这条消息 |
| 400 | `TASK_NOT_CANCELABLE` | 任务已结束，不能取消 |
| 401 | `UNAUTHENTICATED` | 已配置 Bearer，但请求头不匹配 |
| 404 | `TASK_NOT_FOUND` | 任务不存在 |
| 504 | `DEADLINE_EXCEEDED` | Send 等待超过 `A2A_SEND_WAIT_SECONDS`。任务继续执行 |
| 500 | `INTERNAL` | 未归类的内部错误。正文不带令牌和异常原文 |

### 7.6 业务 REST 的 HTTP 状态

| HTTP | 条件 |
| --- | --- |
| 200 | 业务成功。范围外问答和过短的知识检索也是 200 |
| 400 | 入库路径或字段不合法；Milvus 管理检索去掉空白后不足两个字 |
| 404 | 现行叶子不存在；Milvus 集合不存在 |
| 422 | REST 请求体不符合字段约束 |
| 500 | 知识检索遇到未捕获的 KingbaseES 或 Milvus 异常 |
| 503 | 叶子读取、问答、工人调用、入库或 Milvus 管理遇到已归类的依赖失败 |

问答和工人调用的 503 使用第 7.1 节的完整信封。叶子读取、入库和 Milvus 管理的 503 使用第 7.4 节的短结构。
