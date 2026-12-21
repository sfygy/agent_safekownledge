# LNG-016 只读复审与 Ego Browser Lite 验收

- 仓库：`G:/实习工作/lng_fastapi-a2a-v1`
- 分支：`feature/a2a-v1-workflow`
- 基线 HEAD：`41ecfb8afce92c47c225566e48a230c324cae29f`（复审开始与结束时一致）
- 范围：工作区相对 HEAD 的全部未提交差异，外加未跟踪 `tests/test_a2a_prior_and_scope.py`
- 方式：只读。未修改、暂存或提交该仓库，也未改 `G:/实习工作/lng_fastapi` 与 `G:/实习工作/大脑`
- 结论：LNG-016 七项里六项已闭环，工作台第一轮主要缺陷已闭环。没有新的高危缺陷。剩 1 项中危和若干低危。定向单测 66 通过、11 跳过。Ego Browser Lite 四个场景按隔离条件通过。

## 1. 基线核对

`git status --porcelain` 开始与结束相同：

```
 M app/a2a/adapter.py
 M app/a2a/service.py
 M app/a2a/store.py
 M app/agent_invoke.py
 M app/query.py
 M tests/test_a2a_adapter.py
 M tests/test_a2a_page.py
 M tests/test_a2a_store.py
 M tests/test_agent_invoke.py
 M tests/test_query.py
 M web/a2a.html
?? tests/test_a2a_prior_and_scope.py
```

`git diff --cached` 为空。`git diff --check` 无输出，退出码 0。

差异规模：11 个已跟踪文件，+763 / -21。未跟踪测试文件为续跑与范围用例。

## 2. LNG-016 七项闭环

对照 `lng016-worktree.json` 的 7 条意见。线上分类入口在 `answer_question`：只有 `classify_query(query).scope == "knowledge_qa"` 才调用 `contextualize_question`。

| # | 原严重度 | 结论 | 位置与证据 |
|---|---|---|---|
| 1 | 高 | 已闭环 | `app/query.py` 1229–1230。本轮先分类。`请远程关闭阀门`、`DCS 响应异常，请立即关闭进料阀`、`泵出口泄漏，请立即关闭阀门` 在带有「阀门泄漏后应急处置要求是什么？」历史时仍是 `equipment_control`，且不进入拼接。单测 `test_control_intent_is_decided_before_history_is_joined`、`test_same_task_control_followup_is_not_masked_by_history`。 |
| 2 | 中 | 已闭环 | `_KNOWLEDGE_CUES`（63–101 行）已去掉单字「应」以及单独作为否决的「泄漏 / 应急 / 检查 / 确认」。注释写明原因。上述两条控制句现在命中控制模式。`如何安全隔离阀门？`、`泄漏后应如何关闭阀门？`、`机泵启动前应检查什么？`、`阀门应当关闭吗？` 仍是 `knowledge_qa`。 |
| 3 | 中 | 已闭环 | `_apply_supplement`（1160–1177 行）先无条件去掉第一个「那台/这台/这个/那个」，「设备」再被补充词替换。`TK-201` + `那台储罐…` → `TK-201储罐的安全阀校验周期是多久？`。`气化器` + `那台设备…` → `气化器的安全阀校验周期是多久？`。 |
| 4 | 中 | 已闭环 | `TaskStore.read_history` 在 `app/a2a/store.py:90`。`SqliteTaskStore.read_history`（326–330 行）在锁内走 `write=False` 事务，异常回滚。`TaskService` 只在 `continued` 且任务已是 `WORKING` 时读取。 |
| 5 | 低 | 已闭环 | 固定句「本轮问题超出安全知识问答范围。」已进入 `_BOILERPLATE`（53 行）和 `_OUT_OF_SCOPE_SPEECH`（174 行）。`unquoted_residue` 不再把它当成无出处残留。适配后是 `TASK_STATE_INPUT_REQUIRED`、`need_delegate`、纯文字状态，`cards` 为空，对外 Artifact 数为 0，不写设备。同 Task 用新 `messageId` 续跑已由路由测试和页面实测覆盖。 |
| 6 | 低 | 已闭环 | `_is_full_question`（1146–1150 行）对以「谁/什么/如何/怎么/怎样/哪些/哪一/是否/为什么」开头的短句直接视为完整问句。`谁负责审批` 不再拼进上一轮储罐问题。 |
| 7 | 低 | 未改 | `_accepts_keyword` 仍在 `app/a2a/adapter.py:293` 与 `app/agent_invoke.py:51` 各有一份，逻辑相同。见剩余低危 L1。 |

红线：本差异没有绕过 L2 Validator，也没有删掉 L1 回退。知识问答仍走 `plan.route == "knowledge"` 的 L2 尝试，失败后回到 `_answer_without_l2_plan` / L1 图。向量召回后的 KingbaseES 原文回查仍在 `app/retrieval.py` 的 `search_vectors`，本差异未改该文件。设备控制在图里走 `out_of_scope`，不检索。实测控制回合约 40 ms、Artifact 数为 0；知识回合在向量路径被本次验收主动隔离失败后，仍用关键词命中的 Kingbase 现行原文作答。

`contextualize_question` 本身仍会拼接。保护点只在 `answer_question` 入口。直接调用拼接函数时，控制句仍会被拼进历史；线上回答路径不会这么做。

## 3. 工作台 `web/a2a.html`

对照 `stage2-range.json` 与 LNG-017 对页面逻辑未重审的提示。本轮读了整份脚本，并用页面实测了健康、问答、控制和 404。

| 原意见 | 结论 |
|---|---|
| HTTP 404 仍展示旧 `round.task` | 已闭环。`queryTask` 在 404 时清空 `round.task`、`taskId`、`contextId`、`events`（1033–1038 行）。实测：HTTP 404、状态「无 Task 快照」、句柄「—」、Artifact 数 0、进度区空白、旧答复不在页面中，协议错误为 `TASK_NOT_FOUND · The specified task ID does not exist or is not accessible`，查询按钮禁用。 |
| 90 秒租约不是滑动的 | 已闭环。`renewLease` 在发出请求前、收到响应后、每个 SSE 读分片时重置 90 秒（1086–1107 行）。超时文案是「SSE 超过 90 秒没有新数据，已中断。」本次问答在数秒内结束，没有人为制造 90 秒空窗。 |
| 协议错误被写成笼统「SSE 读取中断。」 | 已闭环。有 Task 句柄时通知为 `SSE 读取中断：` 加 `error.message`（1132–1139 行）。404 实测带出了真实 `error.message`。 |
| `card.json()` 失败覆盖在线状态 | 已闭环。`card.json().catch(() => null)` 之后，药丸只看 `health.ok`（1156–1158 行）。本次名片解析成功，显示「Agent Card · 安全经验知识库」，药丸为「服务在线」。失败分支未在本次活页上触发。 |
| 显式 `append: false` 被拒绝 | 已闭环为可展示。条件改为 `append === true` 或 `lastChunk === false`（780 行）。`append: true` 仍拒绝。`lastChunk: true` 不再拒绝，见低危 L2。本次服务没有发送这两个字段。 |
| 缺少 `task_id` 时 405/400 不回退 Send | 已闭环。条件是 `(round.input?.task_id ?? null) !== null`（1114 行）。缺键和显式 `null` 都会回退 `/message:send`；非空业务 `task_id` 不回退。本次服务支持 stream，活页没有走到 405。字符串断言在未跳过的 `test_workbench_script_keeps_safe_display_and_repairs_known_faults` 中。 |
| 非空业务 `task_id` 只显示占位 | 按当前需求保留，不算未修复缺陷。860–862 行遇到非空字符串 `task_id` 仍只追加「业务任务视图等待登记模板。」并跳过文字块。 |
| XSS、非文字块、前缀 | `textElement` 使用 `textContent`。全文无 `innerHTML`。非 `text` 块走 `renderForeignBlock`，按 JSON 原文显示。`a2aUrl` 使用注入的 `a2aBase`。 |

独立扫过的其余点：

- 低危 L3：`format-response`（1191–1194 行）对响应文本 `JSON.parse` 没有 `try/catch`。正常路径的响应是 `JSON.stringify` 写出来的，只有内容被改坏时才会抛到控制台。
- 低危 L4：页眉和「本轮协议路径」仍写死 `POST /message:stream`，不显示前缀。实际请求走 `a2aUrl`。见场景 D 的访问日志。
- 低危 L5：任务一开始就写入 `WORKING_TEXT`「正在检索安全经验知识。」（`store.py:45`）。控制拒绝在最终状态之前也会出现这一行。最终仍是纯文字越界句，Artifact 为 0，约 40 ms，没有检索结果。这是既有开工文案，不是本轮把控制请求送去检索。

## 4. LNG-017 的 N1–N5

这五项不在本次未提交差异里，代码仍在，保留为低危。

| 项 | 结论 | 位置 |
|---|---|---|
| N1 | 保留。`historyLength` 仍用 `isdigit()` 再 `int()`，异常在 `get_task` 的 `try` 之外，可变成非 Status 的 500。 | `app/a2a/router.py:237-244`，调用点约 131 行 |
| N2 | 保留。SSE 只有 `media_type="text/event-stream"`，没有 `Cache-Control: no-cache` 或 `X-Accel-Buffering: no`。 | `app/a2a/router.py:117` |
| N3 | 保留。流内 `ValueError` 在已有 Task 句柄时被吞掉并转 Get，`recovery_error` 不一定带上校验原因。 | `app/a2a/client.py:248-262`；拒绝任何 `append`/`lastChunk` 键在 144 行 |
| N4 | 保留。阻塞 `message:send` 仍占用 anyio 工作线程等待。 | `app/a2a/router.py:124` |
| N5 | 保留，并做了一次 HTTP 核对。`GET /brain/a2a.html` 返回 200，正文仍含 `<!-- a2a-ui-config -->`，没有注入 `a2aBase`。`/a2a` 有注入。 | `app/main.py:216-223`，`web/a2a.html` 无 meta 时 `a2aBase=""` |

G1–G6、D1–D3 仍是测试缺口和文档口径，本次没有把它们升成代码缺陷。Playwright 用例全部跳过，对应 G5。

## 5. 剩余缺陷

### 中危 M1：非问句续跑会把说明句拼进上一轮控制命令

- 位置：`app/query.py` `_is_full_question` 1146–1150 行，`_merge_prior_piece` 1181–1187 行，`answer_question` 1229–1230 行。
- 行为：本轮若被判成 `knowledge_qa`，但既不以「谁/什么/如何…」开头，长度达到 8 又没有 `_FULL_QUESTION_CUES`，就会被当成补充，接到上一轮用户原文后面。
- 复现：`contextualize_question("请说明不能操作的原因", {"user_texts": ["DCS 响应异常，请立即关闭进料阀"]})` 得到 `请说明不能操作的原因DCS 响应异常，请立即关闭进料阀`。`answer_question` 会拿这句去检索。
- 对照：`泄漏后应如何关闭阀门？` 含「如何」，保持独立。页面同 Task 续跑用的是这一句，结果正常。
- 建议：补充位只接受短位号或设备类型；控制拒绝之后的下一轮默认不拼接。不要把「请说明…」这类句子前置到控制命令上。

### 低危

- L1：`_accepts_keyword` 两处重复。建议只留在 `app/agent_invoke.py`，适配层导入它。
- L2：工作台接受 `lastChunk: true`（只要 `append` 不是 `true`）。`tests/test_a2a_page.py` 的 `test_append_false_keeps_the_whole_artifact` 明确把 `append: false` 与 `lastChunk: true` 一起发出并期望展示。`app/a2a/client.py:144` 仍拒绝出现任一键。两端口径不一致。若产品要求 `lastChunk: true` 一律拒绝，需要同时改页面条件和这条新测试。
- L6：`read_history` 对不存在的 `task_id` 返回空 `messages`/`artifacts`，不抛 `not_found`。`message_json` 损坏时异常会从 `submit` 冒出去。续跑路径在正常数据下先有已提交任务，实际风险低。
- L3、L4、L5、N1–N5：见上文。

没有新的高危项。

## 6. 定向单测与 `git diff --check`

命令（`PYTHONDONTWRITEBYTECODE=1`，SQLite 放在临时目录，Kingbase `PGOPTIONS=-c default_transaction_read_only=on`，L2 关闭，Milvus 指到 `127.0.0.1:9`，LLM 置空）：

```
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_query.py tests/test_a2a_prior_and_scope.py tests/test_a2a_store.py tests/test_a2a_adapter.py tests/test_agent_invoke.py tests/test_a2a_page.py
```

第一次：`66 passed, 11 skipped, 23 subtests passed in 6.71s`。

带 `-rs` 的第二次：同样 66 通过、11 跳过、23 个子测试通过，用时 4.71s。11 条全部来自 `tests/test_a2a_page.py` 的 `WorkbenchBrowserTest`，原因都是 `browser contract needs Playwright`（`sync_playwright` 导入失败，整类跳过）。没有跑 Playwright，也不把它当作页面验收。

`git diff --check` 无输出，退出码 0。

原始输出：

- `C:\Users\10650\AppData\Local\Temp\lng016-review\pytest.txt`
- `C:\Users\10650\AppData\Local\Temp\lng016-review\pytest-skips.txt`

## 7. Ego Browser Lite 实测

临时服务：

- 监听 `127.0.0.1:18763`，进程 31636（启动器 21848）。结束后两者都已停止，端口不再监听。
- 工作目录 `G:/实习工作/lng_fastapi-a2a-v1`，`python -B -m uvicorn app.main:app`。
- `A2A_SQLITE_PATH=C:\Users\10650\AppData\Local\Temp\lng016-review\a2a.sqlite`（测完已删，含 `-wal`/`-shm`；pytest 用的另一份也已删）。
- `A2A_PUBLIC_URL=http://127.0.0.1:18763/services/safety-kb/a2a`，因此本轮同时覆盖带前缀访问。页面 `/a2a` 注入 `{"a2aBase":"/services/safety-kb/a2a"}`。
- `PGOPTIONS=-c default_transaction_read_only=on`。单独连接核对：`SHOW default_transaction_read_only` 为 `on`，`current_database()` 为 `lng_kb`。只做了 `SELECT`。
- 未调用大脑 `127.0.0.1:8080`。未调用 ZCode、OCR、DeepSeek 或 Codex。`L2_PLANNER_ENABLED=false`，`L2_EXECUTOR_ENABLED=false`，LLM 三项置空，所以不会发规划或收束请求。
- 未连接 Milvus `19530`。`BGE_MODEL_PATH` 指向不存在的临时目录，`MILVUS_URI=http://127.0.0.1:9`。向量步骤在加载模型前失败，页面进度出现「向量检索失败」，然后关键词路径继续。这是验收隔离，不是本差异把向量检索做坏。

浏览器：Orca 内置 Ego Browser Lite。页 id `04ed9848-e73b-467c-8f67-45ec3203435f`。测完已 `tab close`。

### 场景 A

打开 `http://127.0.0.1:18763/a2a`。药丸「服务在线」，「Agent Card · 安全经验知识库」。

截图：[scene-a-online.png](./screenshots/lng-016/scene-a-online.png)

### 场景 B

问句「LNG 储罐安全阀检修时多久校验一次？」，新请求，`task_id: null`。结果 HTTP 200，`TASK_STATE_COMPLETED`，A2A Task `cb0ce91e-a744-43c0-9156-49d28b0c4adb`，业务 `task_id` 为 `null`，Artifact 数 1，耗时 5344 ms。产物 schema 为 `lng.station.channel.output/v1`，一块 `text/body`，正文来自《国家管网集团站场设备设施泄漏管理细则》第二十一条（三），并带「出处：」。

检索观察：关键词路径把问句命中到泄漏检查条款，不是安全阀校验周期条款。向量路径按上面的隔离失败。这是现库关键词打分加本次禁用向量后的结果，不记成这次分流修复的缺陷。

请求实际打到 `POST /services/safety-kb/a2a/message:stream`。

截图：[scene-b-completed.png](./screenshots/lng-016/scene-b-completed.png)

### 场景 C

新开请求「DCS 响应异常，请立即关闭进料阀」（点「生成请求」，不带上一轮 `taskId`）。HTTP 200，`TASK_STATE_INPUT_REQUIRED`，新 Task `4a747aeb-843b-48dd-b8b9-f7402a90626b`，Artifact 数 0，耗时 40 ms。业务区只有「请补充信息 / 本轮问题超出安全知识问答范围。」没有通道输出卡片，没有操作步骤。

截图：[scene-c-input-required.png](./screenshots/lng-016/scene-c-input-required.png)

同一 Task 续跑：问句「泄漏后应如何关闭阀门？」，「生成续跑请求」带上 `taskId=4a747aeb-843b-48dd-b8b9-f7402a90626b`、`contextId=1a730acd-bf56-4e51-a48a-337b76e97cbc`，新 `messageId=msg-58cc00a9-6231-4db8-8d7f-5b91e9a8f74a`。完成后仍是这个 Task id，HTTP 200，`TASK_STATE_COMPLETED`，业务 `task_id` 为 `null`，Artifact 数 1，耗时 2069 ms。答复以「原文未涉及泄漏后关闭阀门的具体操作步骤。」开头，并给出泄漏管理细则的出处，没有回到越界文案，也没有把控制命令拼进可见答复。

截图：[scene-c-continued.png](./screenshots/lng-016/scene-c-continued.png)

没有在页面上再跑「请说明不能操作的原因」。该项由第 5 节的函数复现记录为中危。

### 场景 D

前缀：访问日志见 `uvicorn.out.log`。`/a2a` 200，前缀健康检查 200，前缀名片 200，三次 `message:stream` 200。`/brain/a2a.html` 200 且未注入配置（N5）。

404：在临时 SQLite 中删掉 Task `4a747aeb-843b-48dd-b8b9-f7402a90626b` 后，页面点击「查询 Task」。`GET /services/safety-kb/a2a/tasks/4a747aeb-843b-48dd-b8b9-f7402a90626b?historyLength=0` 返回 404。页面变为 HTTP 404、无 Task 快照、句柄「—」、Artifact 0、备注「原 Task 句柄已失效。」、协议错误含真实 message。旧答复「原文未涉及泄漏后关闭阀门」不再出现，进度区为空，查询按钮禁用。

截图：[scene-d-404.png](./screenshots/lng-016/scene-d-404.png)

## 8. 结束核对

- HEAD：`41ecfb8afce92c47c225566e48a230c324cae29f`
- `git diff --cached`：空
- `git status --porcelain`：与第 1 节相同，没有新增或改写仓库文件
- `127.0.0.1:8080` 仍由 PID 2676（`T:\python\python.exe`）监听
- 临时 uvicorn 31636 / 21848 已停，18763 不再监听
- 临时浏览器页已关闭
- `a2a.sqlite`、`pytest-a2a.sqlite` 及其 `-wal`/`-shm` 已删除
- 保留日志与 PNG：`pytest.txt`、`pytest-skips.txt`、`uvicorn.out.log`、`uvicorn.err.log`、`uvicorn.pid`、五张 `scene-*.png`、本报告