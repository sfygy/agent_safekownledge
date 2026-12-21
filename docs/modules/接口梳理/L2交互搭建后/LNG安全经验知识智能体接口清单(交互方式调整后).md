# LNG 安全经验知识智能体联调接口清单

服务版本 `0.1.0`。本文详列的是 2026-12-07 本地联调进程 `http://127.0.0.1:8000` 的实际 A2A 返回，不代表场站部署地址或真实大脑端到端验收结果。长正文只保留开头，并标明截取。

本次启动没有配置 `A2A_BEARER_TOKEN`。Agent Card 不带安全方案，四个任务接口不带 `Authorization` 也返回成功。业务 REST、`/health`、`/ready` 没有鉴权。

## 接入判定与管理结论

当前服务**可以被支持 A2A 1.0 HTTP+JSON 的调用端接入**。Card、SSE、Send、Get、Cancel、重放、澄清以及续跑都已有服务端接口。当前的调用证据来自本地工作台和 HTTP 探针，不能据此认定场站智能大脑已经登记了该智能体，或已经走通主图的真实派发。

真实接入尚有环境与契约工作待完成。

| 项目 | 当前已知 | 管理大脑接入前需完成 |
| --- | --- | --- |
| 注册方式 | 当前后端实现 A2A 1.0，Card skill id 是 `safety_experience_kb`。大脑架构规定 A2A 场景智能体通过注册表 `runtime: a2a` 挂到节点 6。 | 注册为 A2A 场景调用方可派发的条目，并按本节下表核对 id、Card URL、意图、输入对象和风险策略。 |
| 原设计文件 | [安全经验知识库智能体设计.md](../../../architecture/总建设方案/安全经验知识库智能体设计.md) 第 5 节仍展示 `runtime: hiagent_api` 和 HiAgent Workflow 示例。 | 当前服务没有实现 HiAgent Workflow API。这段原始接入示例与当前后端不一致，不能直接填入注册表。需由设计文档责任人另行对齐。 |
| 网络可达 | Card 默认地址为 `127.0.0.1:8000`。仓库 `compose.yaml` 也将主机端口绑定在 `127.0.0.1`。 | 真实部署须设置大脑可达的 HTTPS `A2A_PUBLIC_URL`，并在大脑运行环境访问 Card、Send、Get。 |
| 鉴权 | 本次实测未设置 `A2A_BEARER_TOKEN`，没有验证受保护部署。 | 将 Token 放入服务密钥环境和注册表 `auth_ref`，确认 Card 发布 Bearer 方案，并从大脑调用环境验证缺失或错误 Token 得到 401。 |
| 任务轮询 | A2A 服务端支持 `returnImmediately` 和 Get，可在任务检查点保存 `task.id`、`contextId` 后异步查询。 | 节点 6 将句柄持久化到大脑检查点，按场站 scheduler 的 tick 续取。SSE 适合实时界面展示，断流后应使用 Get。 |
| 澄清回复 | 本服务拒绝 `card_reply`。续跑要求新的完整 worker 输入、`messageId`、原 `taskId` 和原 `contextId`。 | 需要大脑适配器将用户选择转换成更新后的独立问句和可解析对象 ID。类型选项 `equipment-type:pump` 不是泵的设备实例 ID。 |
| 输入上下文 | 实际问答会重新识别 `question`。本体适配器为 `empty`，不访问场站本体。 | 多轮追问由大脑改写为完整问题；指代设备时解析并发送实例级 `object_ids`。工作种类字段和 `prior_turn` 的实际使用限制见本节输入契约。 |

### 建议的大脑注册表字段

下面的 `id`、`runtime`、`intents` 和 `scenes` 按现有 Card 与场站大脑接入设计填写。`card_url`、`auth_ref`、`scenes`、`accept`、`risk_ceiling` 和 `scopes` 仍需大脑组按实际注册表、站点地址和风险策略核准。

```yaml
- id: safety_experience_kb
  display_name: 安全经验知识问答
  kind: scene
  runtime: a2a
  enabled: false
  intents: [knowledge_qa]
  scenes: [safety_knowledge_qa]
  accept:
    objects: [post, equipment, equipment_type, area, work_type, hazard, clause, case]
    actions: [answer, slice]
  risk_ceiling: L1
  scopes: [agent.safety_experience_kb]
  start_gate: false
  endpoint:
    card_url: https://<脑侧可访问主机与路径>/.well-known/agent-card.json
    auth_ref: secret://<站点密钥库引用>
    lease_seconds: 90
```

此注册信息使用了安全经验智能体原始设计中的候选意图、场景、风险和权限值。真正启用前，管理方还需确认这些值是否符合当前大脑主图和当地授权策略。将 `enabled` 设为 `true` 不能替代接口、鉴权和续跑验收。

### 服务运行配置

| 设置 | 服务影响 | 大脑对接检查 |
| --- | --- | --- |
| `A2A_PUBLIC_URL` | 生成 Card 的 HTTP+JSON 地址，并用其路径前缀挂载路由。默认本机 URL 仅供本机调用。 | 配成从节点 6 机器可访问的 HTTPS 基址，不带尾斜杠。Card 中的 interface URL 和大脑拼出的路由必须对应。 |
| `A2A_BEARER_TOKEN` | 空值时关闭四个任务接口的鉴权。非空时任务路由全部要求 Bearer。Agent Card 公开读取，并声明配置的 Bearer 方案。 | 服务和大脑密钥库注入同一 Token。不要用浏览器工作台显示的测试配置作为生产密钥。 |
| `A2A_SQLITE_PATH` | 保存任务、请求 ID、状态及 Artifact。默认位于应用目录 `data/a2a_tasks.sqlite`。 | 将文件放在有持久卷备份的路径。当前 `compose.yaml` 没有挂载应用 `data` 目录，替换容器后任务记录不保证保留。启动时 `SUBMITTED`、`WORKING` 任务会转为失败；持久存储中的 `INPUT_REQUIRED` 任务会保留。 |
| `A2A_SEND_WAIT_SECONDS` | Send 默认等待终态的上限为 90 秒。超时返回 504 时任务继续执行。 | 符合大脑调度架构时优先立即返回并在后续 tick Get，避免节点 6 持有同步请求直至超时。 |
| `L2_PLANNER_ENABLED`、`L2_EXECUTOR_ENABLED` | 仓库默认开启，L2 为知识问句的默认路线。显式设为 `false` 时分别回退到“不生成计划”或“只发布计划、执行走 L1”。仅知识路由使用。 | 消费端按 Artifact 的 `schema`、`status`、`output.kind` 分类，不能把中间计划当作最终业务回答。 |
| `L2_PLANNER_ATTEMPTS` | 默认 `2`，是一次知识问答走 L2 的总尝试次数。2 表示第一次之外，对规划器调用异常、空输出、非法 JSON、计划校验失败和执行器可重试失败再试一次。仍失败时，规划失败用规则计划，执行器不可恢复异常用既有 L1 图。澄清、越界和取消不占用这次重试。它不是 `L2_REPLAN_BUDGET`。 | 重试中的失败尝试不会变成另一份最终工人结果。最终业务结果仍是一条。规则计划的 `plan_source` 是 `rule_fallback`，真实模型计划是 `llm`。 |

服务以单个 Uvicorn worker 运行。任务状态恢复由 SQLite 存储协调，多 worker 部署会让各 worker 启动时误判其他 worker 的运行中任务。

`/health` 只表明 HTTP 进程能响应。`/ready` 中的 `ready` 主要表示 LLM 配置完整，`kingbase_configured` 和 `milvus_configured` 只表示配置字段非空，并不检查当前连通性。本机容器编排未向局域网发布服务地址。

`/brain` 是业务模拟页面。`GET /a2a` 是 A2A 联调工作台，供开发调试。2026-12-07 用本机浏览器打开 `http://127.0.0.1:8000/a2a`，在页面上发送流式请求，核对计划、规则路径、进度、澄清选项和原任务续跑。该次进程显式配置了 `L2_PLANNER_ENABLED=true` 和 `L2_EXECUTOR_ENABLED=true`，`L2_PLANNER_PROVIDER` 为 `openai_compatible`，规划模型沿用 `LLM_MODEL`；仓库现在也默认开启这两个开关，L2 是知识问句的默认路线。L2 计划只在规划开关打开、且问句走知识路由时出现。

### 大脑请求内容契约

四个任务接口都接收同一个 `lng.station.worker.input/v1` JSON data Part。`actor.user_id` 必须是非空字符串，`contract` 必须是对象，`step_input.question` 必须非空。`trace_id` 可作为跨系统追踪标识。服务按以下字段处理问句。

| 字段 | 当前处理方式 |
| --- | --- |
| `step_input.mode` | 必须是 `answer` 或 `slice`。两种模式都用信封中准备好的 `question` 执行单步知识问答。 |
| `step_input.question` | 实际问答、范围判断、细分类、拆问和检索使用的文本。 |
| `step_input.question_type` | 入参可带，当前服务会按 `question` 重新分类，因此该值不覆盖服务判断。 |
| `step_input.entities.object_ids` | 传给问答流程。若点名了对象，提供可解析的设备实例 ID，不能把设备类型卡片 ID 当作设备实例。 |
| `step_input.entities.work_type` | 入参模型接受，但当前 A2A 问答适配器没有把该字段传入问答函数。需要基于作业类型过滤时，应由大脑写入完整问句，并另行确认该限制。 |
| `step_input.ontology_pack` | 当前 A2A 模型保留 `posts`、`equipment`、`leaf_ids`。增加 `areas`、`work_types`、`hazards` 等键不会进入已定义模型字段。即使对象信息到达服务，默认 `EmptyOntologyClient` 也不执行本体对齐或关系查询。 |
| `step_input.prior_turn` | 入参可带，但当前 A2A 适配器不传入问答函数。要承接“那它呢？”这类追问，大脑应将上一轮必要上下文整合到 `question`，并在有实例对象时传 `object_ids`。 |
| `contract.intent` | 当前输入校验仅要求它是对象，不据此分派范围或检索类型。意图分派依据实际问句。 |

范围分流、复合问题拆解、十类问题判定及其证据规则见第 2.1 节。应急处置和实时查询不属于这项知识问答能力，正常应由大脑先行分流。

## 一、A2A 1.0

### 1.1 `GET /.well-known/agent-card.json` — 能力发现

- 请求参数：无。不要求 `A2A-Version`，不要求 Bearer。
- 返回示例（200，实测）：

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

- 说明：响应头 `Cache-Control: no-store`。`streaming` 为 `true` 表示可以走 `POST /message:stream`。本次名片没有 `securitySchemes`。

### 1.2 `POST /message:stream` — 下发（SSE 主通道）

- 请求体：`message.messageId` 必填，相同 ID 不重复执行。`message.role` 固定 `ROLE_USER`。`message.taskId` 为空字符串时按新任务处理，有值时续跑已有任务。`message.contextId` 可省略，省略时服务生成。`parts` 至少一个 `mediaType=application/json` 的 data Part。澄清后的续跑见第 1.8 节。

- 请求示例（工作台下发，实测 `messageId` 为 `msg-947097dc`）：

```json
{
  "message": {
    "messageId": "msg-947097dc",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-b2d0f903",
          "actor": {"user_id": "brain-sim", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {
            "mode": "answer",
            "question": "泄漏后怎么处置",
            "question_type": "条款规定类",
            "entities": {"work_type": [], "object_ids": []},
            "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
            "prior_turn": null
          }
        }
      }
    ]
  }
}
```

- 返回示例（200，`text/event-stream`。工作台显示请求耗时 23481 ms。线上每帧是 `data: ` 加一行 JSON，帧之间一个空行。这里把 JSON 展开。本次共 13 帧、11 条 Artifact。长正文和 5 条引用只留 1 条。三条检索步的 `query` 是这句问句，两条控制步的 `query` 为空，下面略去）：

| 帧 | 事件 | 本次内容 |
| --- | --- | --- |
| 0 | `task` | `TASK_STATE_WORKING`，提示「正在检索安全经验知识。」，`artifacts` 为空 |
| 1 | `artifactUpdate` | `status=task_path`，`output.kind=task_plan`，`plan_source=llm`，`progress.percent` 为 0 |
| 2 | `artifactUpdate` | `lng.local.task_path/v0`，`route=knowledge`，`compound=false` |
| 3–10 | `artifactUpdate` | 进度 8 条。`step_id` 依次是 `retrieve` 四次、`evidence` 两次、`answer` 两次。`percent` 依次是 37、37、37、50、62、75、87、99 |
| 11 | `artifactUpdate` | `status=completed`，`answer_status=answered`，`progress.percent` 为 100，引用 5 条 |
| 12 | `statusUpdate` | `TASK_STATE_COMPLETED`。`status.message.parts[0].text` 与产物 `speech` 相同，发送后 SSE 结束 |

帧 0，`task`，任务 `4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce`，会话 `e7a90a5f-ef0c-4dd8-8aae-1d22b9c8dd09`：

```json
{
  "task": {
    "id": "4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce",
    "contextId": "e7a90a5f-ef0c-4dd8-8aae-1d22b9c8dd09",
    "status": {
      "state": "TASK_STATE_WORKING",
      "message": {
        "messageId": "2a8158c3-d7b2-4234-bd9f-3511c3900534",
        "role": "ROLE_AGENT",
        "taskId": "4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce",
        "contextId": "e7a90a5f-ef0c-4dd8-8aae-1d22b9c8dd09",
        "parts": [{"text": "正在检索安全经验知识。"}]
      }
    },
    "artifacts": []
  }
}
```

帧 1，`artifactUpdate`。这是 L2 计划，包在工人信封里，`status` 为 `task_path`。计划步骤的 `state` 保持 `pending`；页面上的进行中、已完成来自后面的规则路径进度，不回写这份计划。工作台把这一帧画成「自主规划」，本次显示「初始计划 · plan_lng_leak_disposal_001，来源 llm，再规划次数 0，步骤 5」。

```json
{
  "artifactUpdate": {
    "taskId": "4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce",
    "contextId": "e7a90a5f-ef0c-4dd8-8aae-1d22b9c8dd09",
    "artifact": {
      "artifactId": "14a4fb09-8012-4e84-89eb-c957172fd5e3",
      "parts": [
        {
          "mediaType": "application/json",
          "data": {
            "schema": "lng.station.worker.output/v1",
            "status": "task_path",
            "output": {
              "schema": "lng.local.task_plan/v1",
              "kind": "task_plan",
              "plan_id": "plan_lng_leak_disposal_001",
              "plan_source": "llm",
              "goal": "依据本体、关系库和向量库，回答泄漏后的处置流程步骤。",
              "route": "knowledge",
              "question_type": "流程步骤类",
              "steps": [
                {
                  "step_id": "s1_ontology",
                  "demand_index": 0,
                  "step_type": "knowledge",
                  "action": "align_and_traverse",
                  "path": "ontology",
                  "depends_on": [],
                  "parallel_group": "retrieve_round_1",
                  "required": true,
                  "state": "pending"
                },
                {
                  "step_id": "s3_vector",
                  "demand_index": 0,
                  "step_type": "knowledge",
                  "action": "search_vectors",
                  "path": "vector",
                  "depends_on": ["s1_ontology", "s2_relation_keywords"],
                  "parallel_group": "retrieve_round_2",
                  "required": true,
                  "state": "pending",
                  "evidence_mode": "required"
                }
              ],
              "constraints": {
                "required_paths": ["ontology", "relation", "vector"],
                "max_citations": 5,
                "replan_budget": 1,
                "replan_count": 0,
                "max_steps_per_demand": 8,
                "max_steps_per_task": 16,
                "retrieve_parallelism": 2,
                "planner_attempts": 1
              }
            },
            "progress": {"link": "plan", "milestone": "自主规划已生成", "percent": 0},
            "speech": "",
            "options": [],
            "delegate_to": null
          }
        }
      ]
    }
  }
}
```

实测 5 步里，上面展开了本体步和向量步。中间还有 `s2_relation_keywords`（`action=search_keywords`，`path=relation`，与本体步同在 `retrieve_round_1`）。后面是 `s4_merge_evidence`（`action=merge_evidence`）和 `s5_generate_answer`（`action=generate_answer`）。这次 `replan_count` 为 0，没有补充计划。

帧 2，规则路径。`artifactId` 为 `3c424446-7715-47de-ad7b-f4829839519f`。进度帧改的是这里的 `id`，不是计划里的 `step_id`。

```json
{
  "schema": "lng.local.task_path/v0",
  "kind": "task_path",
  "route": "knowledge",
  "compound": false,
  "steps": [
    {"id": "understand", "name": "任务理解", "order": 1, "state": "done", "parallel_group": null},
    {"id": "retrieve", "name": "关键词与向量检索", "order": 2, "state": "pending", "parallel_group": "retrieve"},
    {"id": "evidence", "name": "证据汇总", "order": 3, "state": "pending", "parallel_group": null},
    {"id": "answer", "name": "答案生成", "order": 4, "state": "pending", "parallel_group": null}
  ]
}
```

帧 3，第一条进度。`artifactId` 为 `fd597684-f7ce-4594-b9c0-c10352c0a6c3`。检索四条进度的 `percent` 先停在 37，关键词和向量都完成后升到 50。完成那一帧的 `parallel.branches` 为 `{"keyword":"done","vector":"done"}`。

```json
{
  "schema": "lng.local.task_progress/v0",
  "kind": "task_progress",
  "step_id": "retrieve",
  "state": "running",
  "progress": {"link": "retrieve", "milestone": "关键词检索进行中", "percent": 37},
  "parallel": {"group": "retrieve", "branches": {"keyword": "running"}}
}
```

帧 11，工人结果。`artifactId` 为 `c4afab4f-3904-48e2-928e-6c1603fcd648`。`citations` 共 5 条，此处留 1 条。`speech` 实测更长，先写结论，再接五条原文和出处。请求里的 `question_type` 是「条款规定类」，产物里的 `question_type` 是服务按问句判定的「流程步骤类」。计划要求了 `ontology`，这次 `paths_used` 仍是 `keyword` 和 `vector`，本体适配器为 `empty`。

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "completed",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": true,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    },
    "conclusion": "泄漏后的处置包括立即控制泄漏点、设置警戒区防止事态扩大……（实测结论更长，后接风险评估、应急物资和预案要求）"
  },
  "progress": {"link": "answer", "milestone": "答案生成", "percent": 100},
  "speech": "泄漏后的处置包括立即控制泄漏点、设置警戒区防止事态扩大……（实测正文更长，后接五条原文和出处）",
  "options": [],
  "delegate_to": null
}
```

帧 12，`statusUpdate`，`TASK_STATE_COMPLETED`。`status.message.messageId` 为 `66df33a6-0f20-4dfd-a7dd-9c834c6b40f2`，`parts[0].text` 与上面的 `speech` 相同。

`statusUpdate` 在任务进入 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_CANCELED` 或 `TASK_STATE_INPUT_REQUIRED` 时作为最后一帧发送，发送后当前 SSE 结束。`TASK_STATE_REJECTED` 也在这个结束集合里，默认问答路径不产生。

- 返回示例（同一 `messageId` 重放，实测，只有 1 帧）：

工作台再次发送 `msg-947097dc`，HTTP 200，页面耗时 12 ms，`frame_count` 为 1。帧内仍是任务 `4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce`，`status.state` 已是 `TASK_STATE_COMPLETED`，`artifacts` 有 11 条：计划（`percent` 0）、规则路径、8 条进度（37 到 99）、工人结果（`percent` 100）。没有 `artifactUpdate`，也没有 `statusUpdate`。

- 说明：断开 SSE 不会取消任务。随后用第 1.4 节的 Get 读取同一任务 ID。`actor.user_id` 只做校验，不进入问答，也不出现在产物里。`configuration.returnImmediately` 只由 `POST /message:send` 使用。`/message:stream` 不读取该字段，始终按 SSE 返回任务事件。工作台在流式过程中按帧刷新「自主规划」「任务路径」和「执行进度」，终态才展开业务回答。

### 1.3 `POST /message:send` — 下发并等待或立即返回

- 请求体：与第 1.2 节相同，可加 `configuration.returnImmediately`。
- 请求示例（立即返回，实测）：

```json
{
  "message": {
    "messageId": "msg-liantiao-immediate-165257",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-liantiao",
          "actor": {"user_id": "user-liantiao", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {"mode": "answer", "question": "泄漏后怎么处置"}
        }
      }
    ]
  },
  "configuration": {"returnImmediately": true}
}
```

- 返回示例（200，实测。成功体包在 `task` 里，此时仍是 `TASK_STATE_WORKING`）：

```json
{
  "task": {
    "id": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
    "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
    "status": {
      "state": "TASK_STATE_WORKING",
      "message": {
        "messageId": "f867b76c-bef1-4525-a608-2e55c8fb2363",
        "role": "ROLE_AGENT",
        "taskId": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
        "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
        "parts": [{"text": "正在检索安全经验知识。"}]
      }
    },
    "artifacts": []
  }
}
```

- 请求示例（等待终态，早前实测）：`messageId` 为 `msg-liantiao-send-165257`，`step_input.question` 为「什么是安全阀」，`configuration.returnImmediately` 为 `false`。
- 返回示例（200，早前实测，引用只留 1 条。这次浏览器工作台没有重放本接口。下面这份报文只有 1 条产物，`progress.percent` 为 0。当前一次成功等待的 `task.artifacts` 与第 1.2 节的流式累积相同，最后一条工人产物的 `percent` 为 100）：

```json
{
  "task": {
    "id": "b854304a-6f50-4ce1-8005-8e3479eb72b4",
    "contextId": "95ca081b-6da6-4393-8254-deb279526949",
    "status": {
      "state": "TASK_STATE_COMPLETED",
      "message": {
        "role": "ROLE_AGENT",
        "parts": [
          {
            "text": "给出的原文只说明逸散性泄漏的含义，未对安全阀作出定义。\n\n术语与定义（二）逸散性泄漏主要是介质从装置的阀门、法兰、机泵、人孔等密闭系统密封处发生非预期或隐蔽泄漏。\n出处：《国家管网集团站场设备设施泄漏管理细则》第三条（二）。"
          }
        ]
      }
    },
    "artifacts": [
      {
        "artifactId": "9c1bc88a-cab5-49da-b961-e772a3c6486c",
        "parts": [
          {
            "mediaType": "application/json",
            "data": {
              "schema": "lng.station.worker.output/v1",
              "status": "completed",
              "output": {
                "answer_status": "answered",
                "question_type": "概念原理类",
                "paths_used": ["keyword", "vector"],
                "citations": [
                  {
                    "leaf_id": "kb-safety-2026-c6bfc482a961",
                    "doc_name": "国家管网集团站场设备设施泄漏管理细则",
                    "title_name": "第一章 总则",
                    "locator": "第三条（二）",
                    "quote": "术语与定义（二）逸散性泄漏主要是介质从装置的阀门、法兰、机泵、人孔等密闭系统密封处发生非预期或隐蔽泄漏。",
                    "level": "集团级"
                  }
                ],
                "conflicts": [],
                "suggest_intent": null,
                "conclusion": "给出的原文只说明逸散性泄漏的含义，未对安全阀作出定义。"
              },
              "progress": {"link": "", "milestone": "", "percent": 0},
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

- 说明：`returnImmediately` 只在本接口生效。省略或设为 `false` 时，默认最多等 `A2A_SEND_WAIT_SECONDS`（本次环境为 90 秒）。本次等待在时限内完成，没有打到 504。

### 1.4 `GET /tasks/{task_id}` — 断流续取

- 请求参数：路径 `task_id`。查询参数 `historyLength` 接受非负整数。
- 请求示例（实测）：

```text
GET /tasks/74d368e3-4dcc-4e5b-a92d-b86a49fee7bb
A2A-Version: 1.0
```

- 返回示例（200，实测）：HTTP 200，顶层就是 Task，没有外层 `task`。响应里没有 `history` 字段。本次用浏览器对越界任务 `74d368e3-4dcc-4e5b-a92d-b86a49fee7bb` 再读一次，`status.state` 为 `TASK_STATE_COMPLETED`，`artifacts` 为 4 条，顺序与它的流式累积相同。知识问答任务 `4a4ce91c-28a3-47b1-a4f3-c1b2417e33ce` 的重放快照有 11 条，含 L2 计划、规则路径、进度和最终结果。
- 不存在（404，实测 `GET /tasks/missing-task`）：

```json
{
  "error": {
    "code": 404,
    "status": "NOT_FOUND",
    "message": "The specified task ID does not exist or is not accessible",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_FOUND",
        "domain": "a2a-protocol.org",
        "metadata": {"taskId": "missing-task"}
      }
    ]
  }
}
```

- 说明：这是读库，不会重新执行问答。

### 1.5 `POST /tasks/{task_id}:cancel` — 取消

- 请求参数：路径 `task_id`。体可空。本次对进行中的任务提交了 `{}`，对已完成任务提交了空体。
- 返回示例（200，实测。取消第 1.3 节仍在 `WORKING` 的任务 `f5b93cd9-f57e-4510-af16-2ffaf7120f0d`）：

```json
{
  "id": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
  "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
  "status": {
    "state": "TASK_STATE_CANCELED",
    "message": {
      "messageId": "8e07fb26-f2ca-411b-a639-e78582735816",
      "role": "ROLE_AGENT",
      "taskId": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
      "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
      "parts": [{"text": "任务已取消"}]
    }
  },
  "artifacts": []
}
```

- 返回示例（已完成任务不可取消，实测 400）：对已完成任务 `b854304a-6f50-4ce1-8005-8e3479eb72b4` 再取消。

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "The task cannot be canceled",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_CANCELABLE",
        "domain": "a2a-protocol.org",
        "metadata": {"taskId": "b854304a-6f50-4ce1-8005-8e3479eb72b4"}
      }
    ]
  }
}
```

- 说明：成功体是裸 Task。取消之后用 Get 读到的仍是 `TASK_STATE_CANCELED`。源码中，`TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED` 取消返回 200。已经是 `TASK_STATE_CANCELED` 时再取消仍返回 200 和原任务。`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED` 返回 400，`reason` 为 `TASK_NOT_CANCELABLE`。后两种 400 和重复取消的 200 本次没有单独重放。

### 1.6 缺协议版本

- 请求示例（实测）：`POST /message:send` 只带 `Content-Type: application/json`，不带 `A2A-Version`。
- 返回示例（400，实测）：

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

### 1.7 问答结果与任务状态

`answered`、`need_clarify`、`out_of_scope` 是这次浏览器里看到的终态。`conflict`、`not_found` 和金仓不可用仍按适配层映射，这次没有单独重放。没有检索到答案时任务仍然完成。

| 问答结果           | A2A 任务                       | 产物 `status`     |
| -------------- | ---------------------------- | --------------- |
| `answered`     | `TASK_STATE_COMPLETED`       | `completed`     |
| `conflict`     | `TASK_STATE_COMPLETED`       | `completed`     |
| `not_found`    | `TASK_STATE_COMPLETED`       | `completed`     |
| `need_clarify` | `TASK_STATE_INPUT_REQUIRED`  | `need_clarify`  |
| `out_of_scope` | `TASK_STATE_COMPLETED`       | `need_delegate` |
| 金仓不可用          | `TASK_STATE_FAILED`          | `failed`        |

`out_of_scope` 时产物里的 `output.answer_status` 仍是 `out_of_scope`，`delegate_to` 为 `emergency` 或 `realtime_query`。`need_clarify` 时 `output.answer_status` 为 `need_clarify`，候选写在产物 `options`。`not_found` 时产物 `output.answer_status` 为 `not_found`。

节点 6 至少要同时检查 A2A 任务状态和最后一条工人 Artifact 的 `status`、`output.answer_status`，它们不是同一字段。可按下表映射到场站大脑的远端运行状态。

| A2A 返回 | 大脑侧处理 |
| --- | --- |
| `TASK_STATE_WORKING` | 记录 `task.id` 和 `contextId`，标为 `running`。下次 scheduler tick 使用 Get 续取，或在有实时显示时继续消费 SSE。 |
| `TASK_STATE_COMPLETED` + Artifact `status=completed` | 验收 `answer_status`。`answered`、`conflict`、`not_found` 为本步完成，按各自语义处理。 |
| `TASK_STATE_COMPLETED` + Artifact `status=need_delegate` | 将 `output.answer_status=out_of_scope` 和 `delegate_to` 映射为脑侧 `need_delegate`，送回脑侧节点 3 再派发。不能因为 A2A 的状态名是 `COMPLETED` 就把它当作已回答。 |
| `TASK_STATE_INPUT_REQUIRED` + Artifact `status=need_clarify` | 脑侧展示 `speech` 和 `options`，暂停本步并等待用户输入。这里不属于普通回答完成。 |
| `TASK_STATE_FAILED` / `TASK_STATE_CANCELED` | 脑侧标记失败或取消。是否重试按幂等规则处理。 |

相同 `messageId` 的重试只应用于重发同一个请求体。该服务会返回原任务快照，不重复执行，流式重放可能只有一帧 task。若 Send 等待返回 504，任务不会被取消。可重放原 `messageId` 取回任务 ID，再用 Get 查询。需要真正停止任务时调用 Cancel。

#### 澄清卡回复与当前服务的协议差异

场站大脑接入方案第 7.2 节规定 `card_reply` 携带 `option_id` 和 `comment` 恢复 A2A 任务。**当前服务端在入站校验时拒绝任何包含 `card_reply` 的字段**，会返回 `INVALID_ARGUMENT`。现有可用方式是发送新的普通 `message`：复用原 `taskId` 和 `contextId`，换新的 `messageId`，再附上完整的 `lng.station.worker.input/v1` data Part 和补全后的独立问题。服务只允许在原任务处于 `TASK_STATE_INPUT_REQUIRED` 时续跑。

当选项 `id` 为 `equipment-type:pump` 时，它标识设备类型“泵”，不是一个站内设备实例。若后续知识需要具体机泵、位号或当前对象适用性，大脑需先将用户回答映射到真实设备实例，再把实例标识作为 `step_input.entities.object_ids` 传入。尚未选定这一转换方式前，设备类型选项只足以重述通用问题，不能充当设备实例依据。

这一差异会阻断场站大脑按设计原样发送 `card_reply` 的澄清续跑流程。管理方应在大脑适配器实现并验收“卡片回复 → 完整普通续跑请求”的转换，或另立服务端支持 `card_reply` 的开发任务。在解决之前，不能把当前本机工作台续跑测试解释为脑侧 HITL 已验收。

### 1.8 计划产物、执行进度与多轮交互

L2 计划和规则路径是两种产物。计划用 `lng.station.worker.output/v1`，`status=task_path`，`output.kind=task_plan`，`output.schema=lng.local.task_plan/v1`。规则路径用 `lng.local.task_path/v0`。进度帧的 `step_id` 取规则路径的 `understand`、`retrieve`、`evidence`、`answer`；澄清是 `clarify`，越界是 `scope`。计划自己的 `s1_ontology` 这类 `step_id` 只出现在计划产物里。

工作台把计划画在「自主规划」，把规则路径和进度画在下面。计划不进「Artifact 汇总」的业务结果计数。消费端要同时看 `schema`、`status` 和 `output.kind`，再决定这是计划、路径、进度还是最终回答。

这次三条问句的流：

| 问句 | 帧数 | 任务终态 | L2 计划 | 规则路由 | 工人产物 |
| --- | ---: | --- | --- | --- | --- |
| 泄漏后怎么处置 | 13 | `TASK_STATE_COMPLETED` | 有，`plan_source=llm` | `knowledge` | `completed`，`percent` 100 |
| 那台泵检修要注意什么？ | 6 | `TASK_STATE_INPUT_REQUIRED` | 无 | `clarify` | `need_clarify`，`percent` 100 |
| 现在着火了 | 6 | `TASK_STATE_COMPLETED` | 无 | `emergency` | `need_delegate`，`delegate_to=emergency` |

澄清问句的任务是 `c472a2ea-e0d4-479a-a560-07928ae5dd0c`，会话是 `7faf2d50-bf39-4571-925f-cb85d561781e`。页面耗时 40 ms。6 帧依次是：`WORKING`、规则路径、`clarify` 进度 75、`clarify` 进度 99、澄清产物、`statusUpdate`。路径两步是「任务理解」和「识别缺失信息」。澄清产物没有 `ontology`，引用为空。`options` 只有一条：`id` 为 `equipment-type:pump`，`label` 为「泵」。`speech` 为「无法确定所指的泵，请补充位号或设备类型。」工作台把选项列在「需要补充的选项」里，显示 id 和名称。续跑要改左侧请求后再点发送。

```json
{
  "schema": "lng.station.worker.output/v1",
  "status": "need_clarify",
  "output": {
    "answer_status": "need_clarify",
    "question_type": "条款规定类",
    "paths_used": [],
    "citations": [],
    "conflicts": [],
    "suggest_intent": null
  },
  "progress": {"link": "clarify", "milestone": "识别缺失信息", "percent": 100},
  "speech": "无法确定所指的泵，请补充位号或设备类型。",
  "options": [{"id": "equipment-type:pump", "label": "泵"}],
  "delegate_to": null
}
```

续跑使用新的 `messageId`，带上原 `taskId` 和 `contextId`。本次把问句改成「机泵检修要注意什么？」，`object_ids` 仍是空数组。

```json
{
  "message": {
    "messageId": "msg-follow-fbawuqvt",
    "role": "ROLE_USER",
    "taskId": "c472a2ea-e0d4-479a-a560-07928ae5dd0c",
    "contextId": "7faf2d50-bf39-4571-925f-cb85d561781e",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-follow-pump",
          "actor": {"user_id": "brain-sim", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {
            "mode": "answer",
            "question": "机泵检修要注意什么？",
            "question_type": "条款规定类",
            "entities": {"work_type": [], "object_ids": []},
            "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
            "prior_turn": null
          }
        }
      }
    ]
  }
}
```

续跑 HTTP 200，页面耗时 23651 ms，仍是 13 帧，终态 `TASK_STATE_COMPLETED`。第一帧已经是 `TASK_STATE_WORKING`，并且带着澄清阶段的 4 条产物。随后新来一份 L2 计划，`plan_id` 为 `lng-plan-0001`，`plan_source` 为 `llm`，6 步，这份计划自己的 `progress.percent` 是 0。再后面是 `knowledge` 规则路径和一组从 37 到 99 的进度，最后工人结果 `percent` 为 100，引用 5 条。结束时任务共 15 条 Artifact。工作台业务区只展示最后一条工人结果，原始 JSON 仍保留澄清产物。

「现在着火了」的任务是 `74d368e3-4dcc-4e5b-a92d-b86a49fee7bb`，页面耗时 42 ms。路径是「任务理解」和「范围判断」，进度 `percent` 为 75 和 99。工人结果 `status` 为 `need_delegate`，`output.answer_status` 为 `out_of_scope`，`output.suggest_intent` 和 `delegate_to` 都是 `emergency`，`speech` 为「这个问题交给应急处置。」任务状态是 `TASK_STATE_COMPLETED`。

## 二、业务 REST

### 2.1 `POST /v1/knowledge/query` — 知识问答

- 请求体：

```json
{"query": "泄漏后怎么处置", "limit": 2}
```

`query` 至少 1 个字符。`limit` 为 1 到 5，默认 5。

- 返回示例（已回答，200，实测。引用共 2 条，此处留全）：

```json
{
  "status": "completed",
  "speech": "泄漏后的处置包括立即采取防范控制和应急处置措施、设置警戒区、处置泄漏点以防止事态扩大，以及对不能及时消除的泄漏进行风险评估、采取针对性防范措施、加强巡检监控并限期整改。\n\n突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。\n出处：《国家管网集团站场设备设施泄漏管理细则》第二十三条。\n\n对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。\n出处：《国家管网集团站场设备设施泄漏管理细则》第二十四条。",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
        "level": "集团级"
      },
      {
        "leaf_id": "kb-safety-2026-a0803648eacd",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十四条",
        "quote": "对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": true,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    },
    "conclusion": "泄漏后的处置包括立即采取防范控制和应急处置措施、设置警戒区、处置泄漏点以防止事态扩大，以及对不能及时消除的泄漏进行风险评估、采取针对性防范措施、加强巡检监控并限期整改。"
  },
  "cards": []
}
```

- 返回示例（范围外，200，实测 `{"query":"现在着火了","limit":2}`）：

```json
{
  "status": "completed",
  "speech": "这个问题交给应急处置。",
  "output": {
    "answer_status": "out_of_scope",
    "question_type": null,
    "paths_used": [],
    "citations": [],
    "conflicts": [],
    "suggest_intent": "emergency"
  },
  "cards": []
}
```

- 返回示例（空问句，422，实测 `{"query":""}`）：

```json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": ["body", "query"],
      "msg": "String should have at least 1 character",
      "input": "",
      "ctx": {"min_length": 1}
    }
  ]
}
```

- 说明：范围外时顶层 `status` 仍是 `completed`。本次范围外响应没有 `ontology`。调用方待确认。知识问答图并行调度路径 1、路径 2 和路径 3。路径 1 是否执行由问句类型和对象线索决定：概念原理类、比较差异类跳过；职责归属类、案例经验类执行；其他类型在本体包有对象字段，或问句点到设备、岗位、区域、作业类型、危害时执行。当前默认适配器是 `empty`，不发起远程本体查询，`called_remote` 为 false。上面示例里的 `ontology.ran` 仍是这次实测值。

### 2.2 `POST /v1/knowledge/search` — 知识检索

- 请求体：`{"query":"泄漏后怎么处置","limit":2}`。`limit` 为 1 到 20，默认 5。
- 返回示例（200，实测。两路各 2 条，这里各留第 1 条，关键词正文截取）：

```json
{
  "keyword": [
    {
      "leaf_id": "kb-safety-2026-da239c53042d",
      "doc_id": "doc-4fdceda99907d368",
      "doc_name": "国家管网集团站场设备设施泄漏管理细则",
      "title_name": "第二章 机构与职责",
      "locator": "第七条",
      "leaf_type": "responsibility",
      "text": "所属单位二级单位、基层管理单元（两级管理的作业区）贯彻落实国家、集团公司和本企业有关站场设备设施泄漏管理的工作要求……（截取）",
      "keywords": ["基层管理单元", "站场设备设施", "泄漏", "密封点", "密封点台账", "台账"],
      "obligation": "shall",
      "limit_name": null,
      "limit_value": null,
      "limit_unit": null,
      "limit_condition": null,
      "level": "集团级",
      "valid": "现行",
      "path": "keyword",
      "score": 6.0
    }
  ],
  "vector": [
    {
      "leaf_id": "kb-safety-2026-a0803648eacd",
      "doc_id": "doc-4fdceda99907d368",
      "doc_name": "国家管网集团站场设备设施泄漏管理细则",
      "title_name": "第三章 管理内容第四节 泄漏处置",
      "locator": "第二十四条",
      "leaf_type": "clause",
      "text": "对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。",
      "keywords": ["泄漏", "风险评估"],
      "obligation": "shall",
      "limit_name": null,
      "limit_value": null,
      "limit_unit": null,
      "limit_condition": null,
      "level": "集团级",
      "valid": "现行",
      "path": "vector",
      "score": 0.7800325155258179
    }
  ]
}
```

- 返回示例（问句只有一个字，200，实测 `{"query":"泄","limit":2}`）：

```json
{"keyword": [], "vector": []}
```

- 说明：命中元素实测只有上面这些键，没有 `question_types`、`work_type`、`post`、`equipment_type`、`area`、`hazard`、`safety_topic`、`ontology_refs`。一个字仍是 HTTP 200 和空数组，不是 400。调用方待确认。

### 2.3 `POST /v1/agent/safety_experience_kb/invoke` — 工人调用

- 请求示例（实测）：

```json
{
  "task_id": "task-liantiao",
  "request_id": "req-liantiao",
  "trace_id": "trace-liantiao",
  "actor": {"user_id": "operator"},
  "step_input": {"mode": "answer", "question": "泄漏后怎么处置"}
}
```

- 返回示例（200，实测。`speech` 和 5 条引用截取，三个标识原样回传）：

```json
{
  "task_id": "task-liantiao",
  "request_id": "req-liantiao",
  "trace_id": "trace-liantiao",
  "status": "completed",
  "speech": "泄漏后的处置包括立即控制泄漏点、设置警戒和防止事态扩大……（实测正文更长，后接原文和出处）",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": true,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    },
    "conclusion": "泄漏后的处置包括立即控制泄漏点、设置警戒和防止事态扩大，对不能及时消除的泄漏开展风险评估、加强巡检监控并限期整改，同时配备应急物资并做好预案演练和人员培训。"
  },
  "progress": {},
  "cards": [],
  "remote": {}
}
```

- 说明：实测 `citations` 共 5 条。`progress` 和 `remote` 固定为空对象。`task_id` 是业务标识，不是 A2A 的 `task.id`。`actor.user_id` 只做校验。`object_ids` 本次未传。本接口是现有工人 REST，供本地模拟页面和兼容调用；智能大脑对接使用第一节的五个 A2A 接口。路径 1 的执行条件与第 2.1 节相同：概念原理类和比较差异类跳过，职责归属类和案例经验类执行，其他类型看本体包或问句里的对象线索。本体包非空也不会让概念原理类、比较差异类执行路径 1。当前适配器是 `empty`，`called_remote` 为 false。仓库内调用方是 `web/brain.html`。

### 2.4 `GET /v1/kb/leaves/{leaf_id}` — 现行叶子

- 请求示例（实测）：`GET /v1/kb/leaves/kb-safety-2026-da239c53042d`
- 返回示例（200，实测）：

```json
{
  "leaf_id": "kb-safety-2026-da239c53042d",
  "doc_id": "doc-4fdceda99907d368",
  "doc_name": "国家管网集团站场设备设施泄漏管理细则",
  "title_name": "第二章 机构与职责",
  "locator": "第七条",
  "leaf_type": "responsibility",
  "question_types": ["职责归属类", "条款规定类"],
  "text": "所属单位二级单位、基层管理单元（两级管理的作业区）贯彻落实国家、集团公司和本企业有关站场设备设施泄漏管理的工作要求，负责建立健全本单位密封点台账、风险分级、泄漏记录等基础信息，开展站场设备设施泄漏风险识别、泄漏检测、泄漏处置等全过程管理工作。",
  "keywords": ["基层管理单元", "站场设备设施", "泄漏", "密封点", "密封点台账", "台账", "风险分级", "泄漏检测", "泄漏处置"],
  "obligation": "shall",
  "limit_name": null,
  "limit_value": null,
  "limit_unit": null,
  "limit_condition": null,
  "work_type": [],
  "post": ["所属单位二级单位", "所属单位", "基层管理单元"],
  "equipment_type": [],
  "area": [],
  "hazard": ["泄漏"],
  "safety_topic": [],
  "level": "集团级",
  "valid": "现行",
  "ontology_refs": []
}
```

- 返回示例（404，实测 `GET /v1/kb/leaves/not-a-leaf`）：

```json
{"detail": "现行叶子不存在"}
```

- 说明：叶子读取有 23 个字段。检索命中没有其中的数组标签和 `ontology_refs`。调用方待确认。

### 2.5 `POST /v1/kb/ingest` — 复核入库

- 请求示例（实测）：`{}`
- 返回示例（200，实测）：

```json
{
  "status": "completed",
  "approved": 105,
  "skipped": 0,
  "skipped_by_status": {},
  "inserted": 0,
  "updated": 0,
  "unchanged": 105,
  "milvus_upserted": 0,
  "generated_leaf_ids": 0,
  "leaf_count": 105
}
```

- 说明：10 个键都在。这次复跑没有新增、更新或重写向量。`skipped` 等于 `skipped_by_status` 各项之和，本次为 0。调用方待确认。这是写接口，联调时不要对非正式库反复调用。

### 2.6 Milvus 只读

`GET /v1/admin/milvus/collections`

- 请求参数：无。
- 返回示例（200，实测）：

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

`GET /v1/admin/milvus/collections/clause_chunks/sample?limit=2`

- 返回示例（200，实测。`vector_preview` 实测 8 个数，这里留 4 个）：

```json
{
  "collection": "clause_chunks",
  "samples": [
    {
      "leaf_id": "kb-safety-2026-00336371ee67",
      "vector_dimension": 1024,
      "vector_preview": [-0.005033, 0.010135, -0.033111, -0.037611]
    }
  ]
}
```

实测 `samples` 共 2 条。

- 返回示例（集合不存在，404，实测）：

```json
{"detail": "集合不存在"}
```

`POST /v1/admin/milvus/search`

- 请求示例（实测）：

```json
{"query": "泄漏后怎么处置", "collection": "clause_chunks", "limit": 2}
```

- 返回示例（200，实测）：

```json
{
  "collection": "clause_chunks",
  "query": "泄漏后怎么处置",
  "hits": [
    {"leaf_id": "kb-safety-2026-a0803648eacd", "score": 0.7800325155258179},
    {"leaf_id": "kb-safety-2026-d78d1ad9c3b5", "score": 0.7618899345397949}
  ]
}
```

- 返回示例（问句只有一个字，400，实测 `{"query":"泄","limit":2}`）：

```json
{"detail": "问句至少两个字"}
```

- 说明：三个接口的响应都没有条款正文。命中只有 `leaf_id` 和 `score`。调用方待确认。

## 三、运维与调试页面

### 3.1 `GET /health`

- 请求参数：无。
- 返回示例（200，实测）：

```json
{"status": "ok", "service": "lng-safety-kb"}
```

### 3.2 `GET /ready`

- 请求参数：无。不连接数据库和 Milvus。
- 返回示例（200，实测）：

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

- 说明：本次 `status` 为 `ready`，因为 LLM 三项配置都有值。这个字段不表示 KingbaseES 或 Milvus 已经连通。

### 3.3 `GET /brain` — 模拟页面

- 请求参数：无。
- 实测：`GET /brain` 返回 307，`Location` 为 `http://127.0.0.1:8000/brain/`。`GET /brain/` 返回 200，`Content-Type` 为 `text/html`，正文 23856 字节，开头为 `<!DOCTYPE html>`。
- 说明：页面会调用工人入口、`/health` 和 `/ready`。本清单不贴 HTML。

### 3.4 `GET /a2a` — 联调工作台

- 请求参数：无。
- 实测：浏览器打开 `GET /a2a` 得到 200 的 HTML。标题为「A2A 联调工作台 · 安全经验知识智能体」。页面读取 `/health` 和 `GET /.well-known/agent-card.json`，发送按钮调用 `POST /message:stream`，并自动带上 `A2A-Version: 1.0`。Bearer 输入框只作用于当次请求。
- 说明：流式过程中页面刷新「自主规划」「任务路径」和「执行进度」。终态后展开 `speech`、引用和 `options`。澄清选项只展示，不负责拼续跑请求。本清单不贴 HTML。

## 四、错误码总表

| HTTP | 本次实测                                                 | 正文                                                                                                     |
| ---- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| 200  | 问答、澄清、续跑、越界分流、范围外、一个字的知识检索、A2A 下发、重放、Get、立即返回、取消进行中的任务、入库、Milvus 读取 | 各节中的 JSON 或 SSE                                                                                        |
| 200  | 源码行为，本次未单独重放。已经是 `TASK_STATE_CANCELED` 时再取消          | 返回原任务，成功体与首次取消相同                                                                                       |
| 307  | `GET /brain`                                         | 空体，跳到 `/brain/`                                                                                        |
| 400  | Milvus 管理检索只有一个字                                     | `{"detail":"问句至少两个字"}`                                                                                 |
| 400  | 任务接口没有 `A2A-Version: 1.0`                            | `reason` 为 `VERSION_NOT_SUPPORTED`                                                                     |
| 400  | 取消已完成任务（实测）。失败或拒绝的任务同样返回 400，本次未单独触发                 | `reason` 为 `TASK_NOT_CANCELABLE`                                                                       |
| 404  | 叶子 ID 不存在                                            | `{"detail":"现行叶子不存在"}`                                                                                 |
| 404  | Milvus 集合不存在                                         | `{"detail":"集合不存在"}`                                                                                   |
| 404  | A2A 任务不存在                                            | `reason` 为 `TASK_NOT_FOUND`                                                                            |
| 422  | 知识问答的 `query` 为空字符串                                  | Pydantic `detail` 数组                                                                                   |
| 401  | 本次未触发。只有配置了 `A2A_BEARER_TOKEN` 且令牌不匹配时出现             | `reason` 为 `UNAUTHENTICATED`                                                                           |
| 500  | 本次未触发。知识检索遇到未捕获的依赖异常时由框架返回                           | 框架错误体                                                                                                  |
| 503  | 本次未触发。`/ready` 显示金仓和 Milvus 配置都在，问答与入库均成功            | 叶子、Milvus、入库为 `{"status":"failed","error":"..."}`；问答和工人调用为完整信封，`output.error` 为 `kingbase_unavailable` |
| 504  | 本次未触发。Send 在 90 秒内已经完成                               | `reason` 为 `DEADLINE_EXCEEDED`，任务继续执行                                                                  |

A2A 错误都是 `google.rpc.Status`：`error.code`、`error.status`、`error.message`、`error.details[0].reason`。业务 REST 的 400 和 404 使用 `detail` 字符串，校验失败使用 `detail` 数组。

## 五、从大脑运行环境验证 A2A 可达性

仓库提供的 `scripts/verify_brain_a2a.py` 可从大脑运行环境对服务基址发 HTTP 请求。它验证 Card 中的 skill 和 HTTP+JSON 1.0 能力、SSE 帧关联和次序、Get 与流式 Artifact 一致、澄清状态与选项、同一 `messageId` 重放、在原 task 上续跑，以及 Cancel/Get。它调用的是智能体接口，**不是场站大脑主图、节点 6 注册表或节点 7 验收程序**。

```powershell
$env:A2A_BEARER_TOKEN = '<从场站密钥库注入>'
python -m scripts.verify_brain_a2a `
  --base-url https://<大脑可访问的智能体主机>/<部署前缀>
```

在 A2A 服务没有配置 Bearer Token 的测试环境中，省略 Token。用受保护地址测试时，必须在运行脚本的进程环境中注入 Token。默认问句需要在已部署的知识库中有现行可引用原文；必要时以 `--question` 改成部署库中的已知命中问题。退出码 `0` 表示脚本覆盖的 HTTP 检查通过，退出码 `1` 表示失败，标准输出给出失败检查。

完整验收还需由大脑方确认服务地址可达、Agent Card 注册成功、主图实际选中 `safety_experience_kb`、Artifact 类型和任务状态的映射、scheduler tick 恢复、用户澄清转换和取消回传。特别是当前服务拒绝 `card_reply`，而大脑 A2A 设计定义了 `card_reply` 恢复方式。没有完成协议转换时，应把真实大脑联调状态标为“接口可达、澄清恢复未完成”，不能只凭本机工作台通过就标记为端到端通过。
