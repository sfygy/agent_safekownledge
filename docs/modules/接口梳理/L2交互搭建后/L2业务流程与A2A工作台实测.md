# L2 业务流程与 A2A 工作台实测

2026-12-08 在 `main@79784a1baff21d1f833615ee1eeab5bc15ab72aa` 的本机工作树实测。浏览器从 `/a2a` 提交 4 次请求，共收到 38 帧 SSE，完成任务受理、L2 规则兜底计划、L1 路径与进度展示、引用回查、应急分流以及澄清后续跑。两轮知识回答共 8 条引用，每条均回查到现行原文。

## 业务角色与流程

| 参与方 | 业务职责 |
| --- | --- |
| 现场用户 | 提出安全知识问题。在收到澄清时补充设备类型或位号。 |
| 智能大脑 | 识别意图、选择专业智能体、下发 Worker 请求，并按任务状态展示结果、追问或分流。工作台用 `brain-sim` 模拟这一角色，消息角色为 `ROLE_USER`，测试请求的 `actor.role` 为 `main_operator`。 |
| 安全经验知识智能体 | 受理安全知识任务，判断是否需要澄清或分流，规划并执行知识检索，核验原文后返回结构化结果。 |
| 知识服务 | 本体路径提供对象与叶子关联，向量路径召回候选叶子，关系库负责关键词检索并提供可引用的现行原文。本机本体使用空适配器。 |

```mermaid
flowchart TD
    A[智能大脑委派安全知识任务] --> B[A2A 受理并返回任务标识]
    B --> C{问句理解与业务范围判断}
    C -->|缺少对象| D[返回澄清问题与选项]
    D --> E[补充信息后沿用原任务续跑]
    E --> B
    C -->|应急或实时数据| F[返回分流目标给智能大脑]
    C -->|知识问答| G[Preflight 预处理并生成、校验 L2 计划]
    G --> H[发布计划和 L1 路径，按依赖执行并发布进度]
    H --> I{Observer 检查证据}
    I -->|可补充且预算允许| J[发布补充计划]
    J --> H
    I -->|结束本轮检索| K[返回业务结果及现行原文引用]
```

知识问答默认先走 L2，调用方不必再打开开关。`L2_PLANNER_ATTEMPTS` 是这一次问答的 L2 总尝试次数，默认从 1 改为 2：2 表示第一次之外，对规划器调用异常、空输出、非法 JSON、计划校验失败和执行器可重试失败再走一次 L2。这一次仍失败才降级。规划失败发布一份 `plan_source=rule_fallback` 的规则计划，并由 L2 执行，不再自动跑 L1 图；执行器不可恢复异常才进入既有 L1 图。重试成功只发布一份最终业务结果，失败尝试不会再变成另一份最终结果。澄清、越界分流和主动取消不触发这次重试或降级。`L2_REPLAN_BUDGET` 仍是证据不足后的再规划，不是这次失败重试。

Planner 选择允许的 `ontology`、`relation`、`vector` 路径和步骤依赖，Validator 检查动作白名单、必跑路径、依赖关系与预算。模型计划的 `plan_source` 是 `llm`。模型不可用且重试耗尽时，规则生成 `rule_fallback` 兜底计划，这和真实模型计划不是同一条结果。双开关可按部署显式关闭。开关开启且有合法计划时，`PlanExecutor` 优先执行该计划，独立检索步骤可以并行。证据不足且还有合规补充路径时，Observer 允许在 `replan_budget` 内再规划。

关键词检索和回查使用 KingbaseES 的现行知识叶子。Milvus 召回的叶子 ID 回查到现行原文后才能进入引用。本机两轮知识回答的 `paths_used` 均为 `["keyword", "vector"]`，规则计划中的 `relation` 对应关系库路径。 [L2 开发方案](../../交互L2/L2建设/L2自主规划开发方案.md) · [问答编排](../../../../app/query.py)

## 任务状态与 Artifact

Agent Card 声明 `safety_experience_kb` 技能和 A2A 1.0 HTTP+JSON 流式能力。大脑向 `POST /message:stream` 提交 `lng.station.worker.input/v1` 请求。首帧 `task` 返回 `TASK_STATE_WORKING`、Task ID 和 Context ID。随后每个 `artifactUpdate` 携带 `taskId`、`contextId` 和 Artifact，流的最后一帧 `statusUpdate` 给出本轮任务状态。 [A2A 联调接口与测试](智能大脑联调接口与测试.md) · [任务服务](../../../../app/a2a/service.py)

| 产物 | A2A 数据字段 | 大脑消费方式 |
| --- | --- | --- |
| L2 计划 | `schema=lng.station.worker.output/v1`、`status=task_path`、`output.kind=task_plan`，内层 `output.schema=lng.local.task_plan/v1`。 | 显示计划来源、步骤和依赖。知识路由的初始计划先于 L1 路径，触发再规划时可再收到补充计划。 |
| L1 任务路径 | `schema=lng.local.task_path/v0`，包含 `route`、`compound`、`steps`。 | 显示该轮业务路径及步骤，L2 知识任务也会发布此产物。 |
| 执行进度 | `schema=lng.local.task_progress/v0`，包含 `step_id`、`state`、`progress.percent`，检索可带 `parallel.branches`。 | 更新步骤状态、检索分支和本轮进度。中间进度最高 99%，正常收束时由工人结果发布 100%。 |
| 工人结果 | `schema=lng.station.worker.output/v1`，业务状态为 `completed`、`need_clarify`、`need_delegate` 或 `failed`。 | 结合 Task 状态读取 `speech`、`output.answer_status`、`output.citations`、`options` 或 `delegate_to`。 |

| 本轮 Task 状态 | 业务含义 |
| --- | --- |
| `TASK_STATE_WORKING` | 已受理并执行。用 `taskId/contextId` 将实时产物归到同一任务。 |
| `TASK_STATE_COMPLETED` | 本轮处理完成。`answered` 展示答案与引用，`not_found` 告知缺少依据，`need_delegate` 按 `delegate_to` 分流。 |
| `TASK_STATE_INPUT_REQUIRED` | 本轮流收束，任务等待输入。展示澄清文本及选项，补齐对象后在原 Task 上发新消息。此时的 100% 表示本轮澄清处理完成。 |
| `TASK_STATE_FAILED`、`TASK_STATE_CANCELED`、`TASK_STATE_REJECTED` | 分别按失败、取消、拒绝结束展示。 |

任务查询 `GET /tasks/{task_id}` 返回当前 Task 与累计产物。等待输入后续跑的首帧会携带既有产物，后续帧增加本轮产物。消费端用 `artifactId` 归并，按最近一轮工人结果和状态更新界面。任务投递重放沿用同一个 `messageId`，补充信息续跑使用新的 `messageId`。

## 本机复现

在仓库根目录的 PowerShell 运行。沿用 LNG-003 的 Uvicorn 环回启动方案和已装载测试知识叶子的本机 KingbaseES、Milvus、BGE-M3 缓存。数据库账号和模型缓存路径由已有本机配置提供。下面的环境变量仅用于这次启动，任务数据写入新建的临时 SQLite。模型调用配置在进程内置空，两个 L2 开关显式开启。

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:A2A_PUBLIC_URL = 'http://127.0.0.1:18763'
$env:A2A_SQLITE_PATH = Join-Path ([IO.Path]::GetTempPath()) ('lng-004-a2a-' + [guid]::NewGuid().ToString('N') + '.sqlite')
$env:A2A_BEARER_TOKEN = 'lng004-local-test-token-only'
$env:A2A_SEND_WAIT_SECONDS = '120'
$env:OPENGAUSS_HOST = '127.0.0.1'
$env:OPENGAUSS_PORT = '54321'
$env:OPENGAUSS_DB = 'lng_kb'
$env:OPENGAUSS_URL = 'jdbc:kingbase8://127.0.0.1:54321/lng_kb'
$env:MILVUS_URI = 'http://127.0.0.1:19530'
$env:MILVUS_COLLECTION = 'clause_chunks'
$env:L2_PLANNER_ENABLED = 'true'
$env:L2_EXECUTOR_ENABLED = 'true'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
.\.venv\Scripts\python.exe -c "import os, uvicorn; os.environ.update(LLM_BASE_URL='', LLM_API_KEY='', LLM_MODEL='', L2_PLANNER_PROVIDER='', L2_PLANNER_MODEL=''); uvicorn.run('app.main:app', host='127.0.0.1', port=18763)"
```

1. 打开工作台，确认“服务在线”和 Agent Card。填入场景问句并点“生成请求”，核对左侧 `step_input.question`，再填入本机测试 Token。 [本机 A2A 工作台](http://127.0.0.1:18763/a2a)
2. 点“发送 A2A 请求”。右侧显示 Task 状态、计划、路径、进度和业务结果。展开“实时事件”下的“SSE 原始事件”，按 `task`、`artifactUpdate`、`statusUpdate` 核对顺序。
3. 收到泵类澄清后，复制右侧 Task ID 和 Context ID。用补全问句“机泵检修要注意什么？”生成新请求，在左侧 JSON 的 `message` 中填入原 `taskId` 和 `contextId`，使用新生成的 `messageId`，再发送。选项 `equipment-type:pump` 标识设备类型。实例标识由大脑解析后可放入 `step_input.entities.object_ids`。本次续跑直接使用补全后的问句。
4. 截图前清空页面的 Token 输入框。完成后在启动该 Uvicorn 进程的终端按 Ctrl+C。

服务运行时，在另一终端可用以下命令复核任务产物和引用。每个任务用当次页面返回的 Task ID。命令按 UTF-8 解码响应，以便在 Windows PowerShell 5.1 中准确比较中文原文。

```powershell
function Read-A2AJson($uri, $headers = @{}) {
    $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -Headers $headers
    [Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray()) | ConvertFrom-Json
}

$a2aBase = 'http://127.0.0.1:18763'
$a2aTaskId = Read-Host '输入工作台返回的 Task ID'
$a2aToken = Read-Host '输入本机测试 Token'
$a2aHeaders = @{ 'A2A-Version' = '1.0'; Authorization = "Bearer $a2aToken" }
$a2aTask = Read-A2AJson "$a2aBase/tasks/$a2aTaskId" $a2aHeaders
$a2aWorker = $a2aTask.artifacts[-1].parts[0].data
$a2aReadbacks = foreach ($citation in $a2aWorker.output.citations) {
    $leaf = Read-A2AJson "$a2aBase/v1/kb/leaves/$($citation.leaf_id)"
    [pscustomobject]@{
        LeafId = $citation.leaf_id
        Current = $leaf.valid -ceq '现行'
        DocumentMatches = $leaf.doc_name -ceq $citation.doc_name
        TitleMatches = $leaf.title_name -ceq $citation.title_name
        QuoteMatches = $leaf.text -ceq $citation.quote
        LocatorMatches = $leaf.locator -ceq $citation.locator
    }
}
[pscustomobject]@{
    State = $a2aTask.status.state
    ArtifactCount = $a2aTask.artifacts.Count
    CitationReadbacks = @($a2aReadbacks)
} | ConvertTo-Json -Depth 4
```

## 场景和截图

| 场景 | 页面验收结果 | 截图 |
| --- | --- | --- |
| 什么是突发性泄漏？ | 通过。HTTP 200，先 `WORKING`，再 `COMPLETED`。13 帧含 1 份规则兜底计划、1 份 L1 路径、8 次进度和 1 份工人结果。返回 3 条引用。 | [受理](../../交互L2/L2建设/screenshots/lng-004/01-task-working.png) · [路径与进度](../../交互L2/L2建设/screenshots/lng-004/02-plan-path-progress.png) · [答案及引用](../../交互L2/L2建设/screenshots/lng-004/03-answer-citations.png) |
| 这边漏了，紧急停 | 通过。HTTP 200，6 帧，`COMPLETED`。工人结果 `need_delegate`，`delegate_to=emergency`，引用为 0。 | [应急分流](../../交互L2/L2建设/screenshots/lng-004/04-delegate.png) |
| 那台泵检修要注意什么？ | 通过。HTTP 200，6 帧，`INPUT_REQUIRED`。工人结果 `need_clarify`、泵类选项，尚未启动知识检索，引用为 0。 | [等待澄清](../../交互L2/L2建设/screenshots/lng-004/05-clarification.png) |
| 机泵检修要注意什么？ | 通过。HTTP 200，同一任务和上下文，13 帧。本轮从 `WORKING` 到 `COMPLETED`，`answer_status=answered`，返回 5 条引用。 | [原任务续跑](../../交互L2/L2建设/screenshots/lng-004/06-resumed-task.png) |

### 任务受理、计划和执行进度

左侧是模拟大脑委派，右侧显示服务已接受请求并返回 Task ID、Context ID。本轮截图时仍在流式接收，首份计划已经到达。工作台的虚线占位提示仍可见，核对受理和业务结果时以实际 Task 状态及 SSE 原始事件为准。

![图 1 任务受理、WORKING 和初始规则计划](../../交互L2/L2建设/screenshots/lng-004/01-task-working.png)

原始事件的计划产物为 `plan_source=rule_fallback`、`fallback_reason=planner_unavailable`。4 个计划步骤由独立的关键词与向量检索、等待两条检索结束的证据合并、依赖合并结果的答案生成组成。L1 路径面板显示任务理解、检索、证据汇总、答案生成，`keyword` 和 `vector` 均完成。8 次中间进度为 37、37、37、50、62、75、87、99，工人结果到达后显示 100%。

![图 2 规则兜底计划、L1 任务路径及执行进度](../../交互L2/L2建设/screenshots/lng-004/02-plan-path-progress.png)

### 业务回答和应急分流

知识结果显示 `completed / answered`。3 条引用依次定位到《国家管网集团站场设备设施泄漏管理细则》第三条（三）、（一）、（二），首条证据定义突发性泄漏。页面同时显示条款定位和原文节选。

![图 3 定义问答的回答摘要和 3 条引用](../../交互L2/L2建设/screenshots/lng-004/03-answer-citations.png)

应急测试问句触发 `route=emergency`。Task 完成本轮范围判断，工人结果把应急分流目标返回给大脑，由大脑接续处置。

![图 4 应急分流及 delegate_to](../../交互L2/L2建设/screenshots/lng-004/04-delegate.png)

### 澄清和带原任务续跑

本轮缺少明确对象，智能体返回“无法确定所指的泵，请补充位号或设备类型。”，并给出泵类选项 `equipment-type:pump`。

![图 5 INPUT_REQUIRED、澄清提示和泵类选项](../../交互L2/L2建设/screenshots/lng-004/05-clarification.png)

两轮共享 Task ID `13fb23d6-4162-43d4-84d4-7ed7cb4232d9` 和 Context ID `a863b653-a0b3-46e6-bea7-abd3f810e3ce`。`messageId` 从 `msg-ddd36570` 变为 `msg-594b5c27`。续跑的首帧仍包含原澄清轮的 4 个 Artifact，本轮新增 11 个，合计 15 个。补全设备类型后，规则计划包含 6 步，加入本体查找及关联叶子回查。页面中的请求 `taskId/contextId` 与返回任务一致，最新业务结果为 `answered`。

![图 6 原 Task ID、原 Context ID、新 messageId 和完成状态](../../交互L2/L2建设/screenshots/lng-004/06-resumed-task.png)

## 验收结论与后续范围

- 本机页面验收通过。工作台、`/health`、Agent Card 均返回 HTTP 200。4 轮页面 SSE 合计 38 帧，任务状态、产物顺序和关联标识符合预期。对 3 个最终 Task 分别发起 Get，状态和累计 Artifact 与页面一致。定义问答和续跑的 8 条引用均按 `leaf_id` 回查，本机现行叶子的文件名、标题、定位和原文与返回引用一致。
- 本次使用真实本机 HTTP 服务和测试知识数据，关闭远程模型配置，验证了 `rule_fallback / planner_unavailable`。执行器调用及异常回 L1 图另有 LNG-003 的 TaskService 集成证据。真实模型的新一轮验收需在目标模型配置下观察 `plan_source=llm`、Validator 校验、执行结果和引用。历史实库模型计划见 Gate L2-F。 [Gate L2-F 验收记录](../../交互L2/L2建设/Gate_L2-F_验收记录.md) · [LNG-003 联调与回归](智能大脑联调接口与测试.md)
- 真实智能大脑联调待在目标环境验证。在大脑注册表登记 Agent Card，核对节点 6 的实际网络、身份鉴权、任务下发与恢复，再确认节点 7 消费计划、路径、进度和最终业务结果。验收涵盖澄清续跑、应急分流、超时与异常行为。
- LNG-005 已交付 A2A 知识问答默认先走 L2。`L2_PLANNER_ATTEMPTS` 默认是 2，表示首次尝试加上一次可重试失败后的再试。三条路径是：首次成功只发布一份最终结果；一次失败后重试成功，也只发布一份最终业务结果；重试仍失败后，规划失败走规则计划，执行器不可恢复异常走既有 L1 图。上面这次页面复现仍以显式开关和关闭模型配置为准，看到的是 `rule_fallback / planner_unavailable`，不是真实模型的 `plan_source=llm`，也没有覆盖这三条路径。这三条路径用临时库和假规划器、假执行器核验。

资料口径来自项目公共文件《项目背景与上下文》《任务看板》《项目进度》，启动与本机检索环境复用《LNG-003 A2A 脚本与使用说明回执》。图 1–6 均为同次本机浏览器实操截图，使用模拟角色和测试问句，截图时 Token 输入框为空。
