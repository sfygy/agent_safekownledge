# 台风应急智能体 · A2A 自治模式逻辑路径

> 梳理日期：2026-12-07　基线：main@67f567f
> 范围：`app/a2a_gateway/*`（envelope / intake / auto_route / flow_runner / resume / task_store / worker_out / router）、`app/knowledge/agent_cards.yaml`、`app/services/skill_runner.py`、`app/main.py`（`_tick_job`）
> 定位：**自治模式是真实业务目标态**——大脑只判「归不归防台防汛」，不指定环节，本侧自路由多环节流程。指定模式（大脑给 intent、一次一环节）为演示轨，不在本文范围。
> 姊妹文档：《智能体任务规划与执行路径文档》（四入口全景，两种模式并列）；本文只展开自治模式。

---

## 一、一句话定位

大脑把原始请求（用户原话 / 结构化预警 / 结构化险情）原样打过来 → 本侧用**确定性规则**判定交给 A1-A7 哪个能力智能体（或回落澄清）→ 展开为固定环节链 → 逐步执行，闸门处停下等人 → 大脑定时 GET 看进度、出卡给人、点卡续跑。

**LLM 只出现在路由判定一步**（A1-A7 的选择）。环节链、执行顺序、闸门位置全部由 `agent_cards.yaml` 规则表决定，不由模型生成；人工闸门（预警发布 / 级别定级 / 文书审批 / 恢复批准）永远由人落决定。

---

## 二、全景图

```mermaid
flowchart TD
    REQ["大脑请求<br/>intent 空或 typhoon_auto"] --> G0{"开门校验<br/>红线 · 信号 · actor"}
    G0 -->|"不通过"| E400["400 · 不建 Task"]
    G0 -->|"通过"| PRE["入站预处理<br/>warning → draft 预警 · incident → description"]
    PRE --> RT{"路由判定<br/>按序短路"}
    RT -->|"① request.warning"| A1["A1 气象态势<br/>S1 → ⛔确认发布 → S2 → S3∘ → S9"]
    RT -->|"① request.incident"| A4["A4 险情研判<br/>S7 → S8 → ⛔定级 → S14 → S2 → S3∘"]
    RT -->|"② 记忆 / ③ LLM / ④ 关键词"| A1
    RT -->|"②③④"| A2["A2 任务编排<br/>S5 → S2 → S3∘"]
    RT -->|"②③④"| A3["A3 状态监测<br/>S4 → S6 → ⛔停工令"]
    RT -->|"②③④"| A4
    RT -->|"②③④"| A5["A5 人员保障<br/>S10 → ⛔避险转移"]
    RT -->|"②③④"| A6["A6 信息报送<br/>S9 → ⛔文书人审"]
    RT -->|"②③④"| A7["A7 恢复复盘<br/>S11 → ⛔批准恢复 → S12 → S13"]
    RT -->|"⑤ 全未命中"| FB["FALLBACK<br/>⛔clarify"]
    RUN["骨架落库 → 逐步执行 run_flow"]
    A1 --> RUN
    A2 --> RUN
    A3 --> RUN
    A4 --> RUN
    A5 --> RUN
    A6 --> RUN
    A7 --> RUN
    FB --> RUN
    RUN -->|"普通步成功"| D1["步 done → 下一步"]
    RUN -->|"SkillRunError"| F1["步 failed"]
    RUN -->|"闸门步"| B1["步 blocked"]
    RUN -->|"S3 长跑"| L1["步 running → 不阻塞后续"]
    B1 --> RES["恢复轮 resume_flow<br/>execute_gate"]
    RES -->|"执行器已登记 · 前置满足 / 人退回"| D1
    RES -->|"执行器未登记 · 前置不满足"| F1
    L1 --> TICK["_tick_job 每拍刷摘要<br/>全完成置步 done"]
    D1 --> FIN{"_finalize"}
    F1 --> FIN
    B1 --> FIN
    L1 --> FIN
    TICK --> KEEP["save_steps<br/>Task 仍 WORKING（不收口）"]
    FIN -->|"卡闸门"| IR["INPUT_REQUIRED"]
    FIN -->|"仍有 pending / running"| W["WORKING"]
    FIN -->|"全部 done"| C["COMPLETED"]
    FIN -->|"有 failed"| X["FAILED"]
```

⛔ = 闸门步（挂起等人）；∘ = 长跑步。

---

## 三、第 0 层 · 开门（`envelope.parse_message`）

| 项 | 规则 | 不满足 |
|---|---|---|
| 进入条件 | `contract.intent` 为空且带 `request`，或显式 `intent=typhoon_auto` | 非空 intent → 指定模式 |
| 红线断言 | `contract.constraints` 必含 `no_control_write` + `hitl_before_platform_write`；后者翻译为本地 `draft_only_external` | 400，尚无句柄 |
| 信号 | `request.text`（或 `step_input.text`）/ `request.warning` / `request.incident` 至少一个 | 400，不建 Task |
| actor | 必填；`user_id` 作为环节执行 actor（缺省 `brain-a2a`）与澄清闸 decider | 400 |
| `step_input` | 可省 | — |
| 落库 | `skill_id = AUTONOMOUS`；`intent` 空时补齐为 `typhoon_auto` | — |

---

## 四、第 1 层 · 入站预处理（`router._execute_skill_turn`，仅首轮且 `task.steps` 为空）

| 信号 | 动作 | 写入 step_input |
|---|---|---|
| `request.warning` | `intake.prepare_warning_intake`：复用未终止且非 NO_WARNING 的实例 → 按 `instance_name` 复用 → 新建；写 `WarningRecord(status=draft)` | `warning_id` |
| `request.incident` | 不落库 | `description = request.incident.description` |
| 仅 `text` | 无 | 原样 |

预警落 draft 是红线 1（系统不发布）；S1 研判在后续环节步内完成，预处理不重复。**`request.text` 不会被翻译成任何环节入参**（见缺口⑥）。

---

## 五、第 2 层 · 路由判定（`auto_route.decide`，按序短路）

| 序 | 触发条件 | via | 置信 | 落点 | 要点 |
|---|---|---|---|---|---|
| ① | `request.warning` 非空 | structured | 1.0 | A1 | 不看 text；warning 优先于 incident |
| ① | `request.incident` 非空 | structured | 1.0 | A4 | |
| ② | `recall_route(text)` 精确或关键词命中，且目标 ∈ A1-A7 | memory | 1.0 | 该 A | 并列冲突（≥3 条同分）或目标为 STATE / MOCK / HELP → **不算命中**，落 ③ |
| ③ | LLM 判 A1-A7 | llm | 0.8 | 该 A | LLM 未配置 → via=degraded，落 ④ |
| ④ | LLM 判 FALLBACK / **UNCLEAR** / 不可用 → 关键词表命中 | keyword | 0.7 | 该 A | **UNCLEAR 不触发反问**，与 FALLBACK 同样落关键词 |
| ⑤ | 以上全未命中 | fallback | 0.3 | FALLBACK | 单步 `gate:clarify`，唯一选项「取消任务」，decider = 发起人 |

- 文本来源：`request.text or step_input.text`；① 命中后不再看文本。
- 关键词表（`agent_cards.yaml` `text_hints`，顺序即优先级，任一词命中即定）：A1 预警/台风/气象/颜色/发布 → A4 险情/上报/倒灌/积水/泄漏/失电/火/处置 → A2 船期/槽车/靠泊/离泊/冲突/派单/派发/催办/任务 → A3 液位/日用罐/硬指标/风力/停工/应停 → A5 人员/在岗/签到/失联/留守 → A6 初报/续报/终报/文书/通知/会议 → A7 恢复/送电/核验/放行/受损/理赔/复盘。
- 审计：`a2a.auto_route`（system_actor；detail 含 via / confidence / steps 的 skill_id 列表 / text 前 60 字 / note）；走 ③ 时 `agent_router.route` 另落一条。
- 返回 `{agent_id, agent_name, steps[], via, confidence, route_note}`。`steps[]` 由 `build_steps` 按 `AGENT_FLOWS` 展开：`step_id = st-NN`、`depends_on` 链式、闸门步带 `human_gate{action, decider, options}`（options 与 `worker_out._options_from_gate` 同源）、长跑步带 `long_running = true`。
- 骨架落库：`init_task_steps` + commit，**首帧前**（断流不丢流程）。

---

## 六、第 3 层 · 环节链（`AGENT_FLOWS`，单一事实源 `agent_cards.yaml` flows 段）

| 落点 | 环节链 | 隐含数据依赖 | 首个硬断点 | 闸门执行器（`resume._GATE_EXECUTORS`） |
|---|---|---|---|---|
| A1 气象态势 | S1 → ⛔`confirm_warning_publish` → S2 → S3∘ → S9 | 一条预警（① 自动落 draft；否则取库里最新一条） | S1：库里无任何预警 → 422 | ✓ |
| A2 任务编排 | S5 → S2 → S3∘ | **已确认**预警实例 | S2：无已确认实例 → 422 | — |
| A3 状态监测 | S4 → S6 → ⛔`issue_stop_order` | 无 | 无（S4 / S6 读数据源即出结果） | ✗ |
| A4 险情研判 | S7 → S8 → ⛔`decide_response_level` → S14 → S2 → S3∘ | `description`（① 自动带入；纯文本进 A4 则没有）；S2 需已确认实例 | S7：无 description → 422；S2：无已确认实例 → 422 | ✓ |
| A5 人员保障 | S10 → ⛔`decide_shelter` | 无 | 无 | ✗ |
| A6 信息报送 | S9 → ⛔`approve_document` | 活跃实例（`warning_state ≠ NO_WARNING`） | S9：无活跃实例 → 422 | ✓（但 ref 不组装，缺口④） |
| A7 恢复复盘 | S11 → ⛔`approve_resume` → S12 → S13 | `S_RELEASED` 才真跑 | S11 非解除态**不报错**（缺口⑤） | ✓ |
| FALLBACK | ⛔`clarify` | — | — | ✗ |

**静态闸门**：链上的闸门步由规则表写死，**不看上游环节信封的 `human_gate` 是否为空**——A3 即使 S6 无应停未停也会挂停工令；A4 即使 S8 建议「未达启动条件」也会挂定级卡，且卡上只有 L4 / L3 / L2、**没有「不启动」选项**。

---

## 七、第 4 层 · 执行分叉（`flow_runner.run_flow`）

| 分叉 | 条件 | 步状态 → Task 状态（经 `_finalize`） |
|---|---|---|
| 普通步成功 | `skill_runner.run(sid, step_input, actor, constraints)` 返回 | done → 续跑下一步 |
| 普通步失败 | `SkillRunError`（404 / 409 / 422 / 500） | failed → **FAILED**，链终止，已 done 步不回滚 |
| 闸门挂起 | 遇 `gate:` 步 | blocked → **INPUT_REQUIRED**，`set_pending_gate`（含 step_id / decider / options / ref），返回 |
| 长跑步 | `long_running = true`（当前仅 S3） | 首轮执行一次后 running，**不阻塞后续步**；Task 保持 **WORKING** |
| 全部完成 | 无 pending / running / blocked / failed | → **COMPLETED** |
| 执行中收到 cancel | `task.cancel_requested`（段边界检查） | 该步 skipped |

每个普通步与指定模式**同一执行体** `skill_runner.run`（参数表 / constraints 校验 / 异常翻译在此收口）；S 环节内部直调 services 层 `s*.run`。

进度口径：`percent = (done + skipped) / 总步数`（等权，决策 #3）；`milestone` = 「等待：…」（blocked）/「执行中：…」（running）/「下一步：…」（pending）/「已完成」；`link` = 当前步 `skill_id`。每步状态变化即 `_set_step` + `compute_progress`。

---

## 八、恢复轮 · 点卡续跑（`flow_runner.resume_flow`）

```mermaid
sequenceDiagram
    participant B as 智慧大脑
    participant G as A2A 网关
    participant DB as PostgreSQL
    B->>G: POST /message:stream（request）
    G->>DB: 建 Task + 流程骨架落库（首帧前）
    G-->>B: task 帧 → status(working) → artifactUpdate → status 帧
    loop 定时 GET（建议 30s；催办阶段 5min）
        B->>G: GET /tasks/{id}
        G-->>B: steps / progress / route
    end
    alt INPUT_REQUIRED
        B->>B: 按 artifact.options 出卡给人（decider 定向）
        B->>G: 同 taskId stream，step_input.choice
        G->>DB: 闸门执行 + 续跑落库
        G-->>B: 续跑后 artifact + status
    else 终态
        B->>B: 收尾 / 重派
    end
    opt 人终止
        B->>G: POST /tasks/{id}:cancel
        G-->>B: CANCELED（未完成步 skipped）
    end
```

`_execute_resume_turn` 入口分支：

```
COMPLETED                       → 直接回 artifact（幂等）
CANCELED                        → 409 TASK_CANCELED（不可复活）
非 INPUT_REQUIRED 且已有 artifact → 直接回 artifact（断流后续取场景，不执行）
否则                             → transition(WORKING) + touch_lease → resume_flow
```

`resume_flow`：找 blocked 步 → `resume.execute_gate(pending_gate, choice, comment, actor)` →

| 结果 | 条件 | 步 → Task |
|---|---|---|
| ok | 执行器已登记且业务动作完成 | 闸门步 done → `pending_gate = None` → **续跑后续 pending 步**（回到第七层） |
| ok（人退回 / 暂缓） | 执行器把「退回 / 暂缓 / 已满足」视为合法人决策 | 闸门步 done → **续跑**（见下方陷阱） |
| blocked | 执行器未登记 / 业务前置不满足 / 引用对象不存在 | 闸门步 failed → **FAILED** |

闸门执行器（`resume._GATE_EXECUTORS`，5 个）：

| action | 执行 | choice 口径 | 退回语义 | ref 来源（`flow_runner._gate_ref`） |
|---|---|---|---|---|
| `confirm_warning_publish` | `orchestrator.confirm_warning` | confirm = 确认发布 / reject = 退回 | 预警保持 draft，返回 ok | 库里最新 draft 预警（ref 失效时亦兜底之） |
| `decide_response_level` | `s8.decide_level(level, decider, incident_id)` | L4 / L3 / L2 | 无退回选项；已启动 → conflict 视为已满足 | `step_input.incident_id / warning_id`（通常无，走活跃实例） |
| `approve_resume` | `s11.approve_resume(approver)` | resume = 批准恢复 / hold = 继续观察 | 保持解除态，返回 ok | 无（走活跃实例） |
| `approve_document` | `s9.approve_document(draft, approver)` | approve = 批准发出 / revise = 退回修改 | 保持 draft，返回 ok | `step_input.document_id`（**通常无**，缺口④） |

choice 归一：大脑回传 `options[].id`（稳定 slug），`resume._norm` 归一为 label 比对；也容忍直接传 label 文案。

**「退回」续跑陷阱**：A1 人选 reject → 闸门步 done → 续跑 S2 → 若库里没有别的已确认实例 → S2 422 → **Task FAILED**。大脑看到「人退回预警 → 任务失败」而非「流程正常结束」。

自治恢复轮特有：`ResumeInput` 不携带首轮 `step_input` 与 `constraints`——后续步靠活跃实例取数；constraints 回落默认 `["no_control_write"]`（缺口③）。

---

## 九、长跑步与定时进度

| 项 | 行为 |
|---|---|
| 首轮 | S3 执行一次 `s3.run_tick_envelope`，步置 running，`result_summary` 取信封 summary |
| 定时 | `main._tick_job` 每拍（`scheduler_interval_seconds`）：`run_tick` 催办 → 扫 `list_open_with_steps`（WORKING / SUBMITTED 且 steps 非空）→ `refresh_long_running`：按 `task.instance_id` 过滤 Task 表（首轮未带 `instance_id` 时为全表计数）刷 S3 步 `result_summary`「任务 N 项，已完成 M 项」，全部完成置步 done → `save_steps` |
| 大脑侧 | 按 `progress.link` 动态轮询（决策 #6：催办阶段 5 min） |
| 收口 | **不迁移 Task 状态**：全步 done 后仍 WORKING，直到同 messageId / 同 trace+AUTONOMOUS 重发触发 `run_flow → _finalize`（缺口②） |
| 失败隔离 | 钩子异常只记日志，不打断催办 tick |

---

## 十、取消（`POST /tasks/{id}:cancel`）

`request_cancel`（非终态 → CANCELED + `cancel_requested`）→ `mark_unfinished_steps_skipped`（pending / running / blocked → skipped，已完成不改写；决策 #5：流程取消 ≠ 业务撤回）→ 已派部门任务事实不变、不硬杀线程。CANCELED 后 stream 在首帧前即 409，不可复活。

---

## 十一、幂等 · 断流 · 重启

| 机制 | 行为 |
|---|---|
| 同 messageId 重发 | `_ensure_task` 复用同 Task；已有 artifact 且非 WORKING → 直接回 artifact；WORKING 且 steps 非空 → `run_flow` 续跑未完成步（不重复建流程、不重复落预警、不重复跑 S1） |
| 同 trace + AUTONOMOUS 未终态 | 复用同号 |
| 断流 | 首帧后、执行前断连（GeneratorExit）→ `finally` 仍执行并落库；大脑 GET 续取 |
| 进程重启 | `reconcile_orphans` 把 WORKING / SUBMITTED 置 FAILED，**steps 非空的自治任务豁免**（长跑 WORKING 合法） |

---

## 十二、Task 状态 × 大脑动作

| `status.state` | 大脑动作 | 本侧含义 |
|---|---|---|
| `TASK_STATE_WORKING` | 定时 GET（建议 30s；催办阶段 5 min） | 执行中，或长跑等业务进度，或全步 done 未收口 |
| `TASK_STATE_INPUT_REQUIRED` | 从 artifact 出卡 → 人点 → 同 taskId stream `step_input.choice` | 卡在闸门；`output.gate.decider` 指明该找谁 |
| `TASK_STATE_COMPLETED` | 取 artifact 收尾 | 全部步 done |
| `TASK_STATE_FAILED` | 看 `output.flow.steps` 定位失败步；可整单重派（新 messageId） | 某步失败 |
| `TASK_STATE_CANCELED` | 终止 | 不可复活 |

---

## 十三、返回形态

**Task 对象**（首帧后 GET / `GET /tasks/{id}`）：`{id, contextId, status{state}, artifacts[], steps[], progress{percent, milestone, link, updated_at}, route{agent_id, agent_name, via, confidence, route_note}}`。

**工人输出**（artifact，`flow_runner._flow_env`，schema `lng.station.worker.output/v1`）：

```
status     : completed | running（等人）| failed     ← 与指定模式「等人省略」不一致，待契约核对
output     : {flow:{steps[], progress, route},
              steps_executed[{step_id, skill_id, summary}], summary,
              gate?{action, decider, step_id, ref}}   ← gate 仅等人时有，去 options
progress   : {link = 当前步 skill_id, milestone, percent}
speech     : "流程 N%：milestone"
options    : 等人时取闸门卡型 [{id, label}]，否则 []
delegate_to: null
```

**SSE 帧序**：task 帧（真实状态）→ status(WORKING, 过程文本) → artifactUpdate → status(终态 / INPUT_REQUIRED)。

**名片**：`skills` 同时列 S0–S14 单环节 + `typhoon_auto`「防台防汛全流程」；`x-autoRouting{enabled, intent, request, returns}` 场站扩展（`capabilities` 结构受看门锁定不改）。

---

## 十四、今日可达终态（数据齐备前提）

| 链 | 可达终态 | 原因 |
|---|---|---|
| A1 / A2 / A4 | S3 后 **WORKING 永驻** | 缺口② |
| A7（解除态 + 核验通过） | **COMPLETED** | 今日唯一能完整走完的链 |
| A3 / A5 | 闸门 → 点卡 → **FAILED** | 缺口① |
| A6 | 闸门 → 点卡 → **FAILED** | 缺口④ |
| A7（非解除态） | S11 假 done → 闸门 → 点卡 → **FAILED** | 缺口⑤ |
| A1 人退回 | S2 422 → **FAILED** | 退回续跑陷阱 |
| A1 / A4 经纯文本进入且无结构化信号 | S1 / S7 422 → **FAILED** | 缺口⑥ |
| FALLBACK | cancel → **CANCELED** / 点卡 → **FAILED** | clarify 无执行器 |

---

## 十五、已知缺口与待拍板项

**实现缺口**（代码层）：

- ① **未登记恢复闸**：`issue_stop_order`（A3）/ `decide_shelter`（A5）/ `clarify`（FALLBACK）不在 `resume._GATE_EXECUTORS`（有卡型无执行器，加载器按「执行器 ∪ 卡型」放行）→ 人点卡即 `execute_gate` blocked → 步 failed → Task FAILED。
- ② **长跑步完成后 Task 不收口**：`_tick_job → refresh_long_running` 只置步 done，不 `transition(COMPLETED)`；`_finalize` 只在 `_execute_skill_turn / _execute_resume_turn` 内被调。补恢复卡无效（非 INPUT_REQUIRED 且有 artifact 直接返回）；只有重发才收口。
- ③ **恢复轮丢 constraints**：`ResumeInput` 无 constraints → 续跑步回落 `["no_control_write"]`，首轮 `draft_only_external` 失效。
- ④ **A6 闸门 ref 不组装**：`_gate_ref("approve_document")` 只读 `step_input.document_id`，大脑在 S9 跑完前不可能知道；S9 产物 `document_id` 不回填 → 恢复轮 `_exec_approve_document` 报「挂起闸引用的文书不存在」→ FAILED。
- ⑤ **软失败被记 done**：`s11.run` 非解除态、`s13.run` 无实例返回 `{ok: False, note}`（非信封形态），`skill_runner` S11 / S13 分支原样透传，`_summarize` 取不到 `result` 回落 `env.get("status", "ok")` → 步 done / summary "ok"。
- ⑥ **纯文本不喂环节入参**：`request.text` 只用于路由判定，不翻译成 `description` / 颜色等；A4 经纯文本进入 → S7 无 description 必 422；A1 经纯文本进入 → S1 只能取库里最新预警，无则 422。与 1203 清单决策 #2「text 必填承载原文」的预期不符。

**设计待拍板**（产品 / 大脑组）：

- 静态闸门：A3 无违规也挂停工令、A4 未达启动也挂定级卡——是否改为「上游 `human_gate` 非空才挂」。
- A4 定级卡缺「不启动」选项。
- A1 退回后续跑 S2 → FAILED——退回是否应视为流程正常结束（COMPLETED）。
- 名片 S0–S14 明细去留（1203 清单 I-05 拍板项未闭环）。

---

## 十六、路径速查表

| 环节 | 文件 | 关键函数 / 数据 |
|---|---|---|
| 开门 / 红线 / 信号 | `app/a2a_gateway/envelope.py` | `parse_message / is_auto / AUTO_INTENT / AUTO_SKILL / RED_LINES / CONSTRAINT_TRANSLATION` |
| 预处理 | `app/a2a_gateway/router.py` → `intake.py` | `_execute_skill_turn`（首轮 warning / incident 分支）/ `prepare_warning_intake` |
| 路由判定 | `app/a2a_gateway/auto_route.py` | `decide / build_steps / _structured_agent / _keyword_agent / AGENT_FLOWS / _TEXT_HINTS` |
| 规则表 | `app/knowledge/agent_cards.yaml` | `flows`（环节链）/ `gate_cards`（卡型）/ `text_hints`（关键词）；加载器 `agent_cards.py` |
| 多步编排 | `app/a2a_gateway/flow_runner.py` | `run_flow / resume_flow / refresh_long_running / init_task_steps / compute_progress / _gate_ref / _flow_env / STEP_*` |
| 闸门恢复 | `app/a2a_gateway/resume.py` | `execute_gate / _GATE_EXECUTORS / _norm` |
| 环节执行 | `app/services/skill_runner.py` | `run / RUNNABLE / SkillRunError` |
| Task 状态机 | `app/a2a_gateway/task_store.py` | `create / transition / set_pending_gate / save_steps / save_artifact / mark_unfinished_steps_skipped / list_open_with_steps / request_cancel / reconcile_orphans` |
| 端点与收口 | `app/a2a_gateway/router.py` | `message_stream / message_send / get_task / cancel_task / _ensure_task / _execute_skill_turn / _execute_resume_turn / _finalize / _task_object` |
| 出站包装 | `app/a2a_gateway/worker_out.py` | `task_state_for / pending_gate_from_env / _options_from_gate / GATE_CARDS` |
| 定时钩子 | `app/main.py` | `_tick_job`（催办 + `refresh_long_running`）/ `lifespan`（`reconcile_orphans`） |
| 名片 | `app/a2a_gateway/agent_card.py` | `build_agent_card`（`typhoon_auto` + `x-autoRouting`） |
