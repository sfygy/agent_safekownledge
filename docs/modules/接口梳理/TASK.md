# A2A 一期线任务说明

> 本文档供任意新接手 Agent 快速了解当前分支进展、已知问题与下一步工作。
> 工作树：`G:/实习工作/lng_fastapi-a2a-v1` · 分支：`feature/a2a-v1-workflow`

---

## 1. 分支与当前进展

`feature/a2a-v1-workflow` 已完成 A2A 一期核心改造，主要包括：

| 领域 | 内容 |
| --- | --- |
| 协议边界 | `channel.input/v1` / `channel.output/v1` 迁移，替换旧 `worker.*` schema |
| 路由 | 支持部署前缀（`A2A_PUBLIC_URL`），工作台与服务端路径一致 |
| 状态映射 | `need_delegate` 映射为 `TASK_STATE_INPUT_REQUIRED` 纯文字状态，不返回卡片或选项 |
| 续跑上下文 | `prior_turn` 续跑：同 Task 内保留历史，补充/澄清沿用原 `taskId`/`contextId` 并换新 `messageId` |
| 非空业务 `task_id` 兼容 | `LNG-030`：`/message:stream` 与 `/message:send` 放开非空 `channel.task_id`，纯文字 `ChannelOutput` 原样回传 `task_id` 并附 `text` 供大脑 `_from_task` 提取；保留 `task_id=null` 纯会话问答与同 Task 续跑兼容 |
| 设备控制分流 | `answer_question` 入口先分类再拼接历史；控制意图不再被知识问答历史掩盖 |
| 工作台 | `web/a2a.html` 修复 404 清空、90 秒滑动租约、SSE 错误展示、`lastChunk` 展示等 |
| 联调与归档 | `LNG-018` 本地大脑联调完成，`LNG-023` 文档与截图已归档至本目录 |

详细实施记录见 [新版 A2A 协议迁移差异与一期实施方案](./L2交互搭建后/新版A2A协议迁移差异与一期实施方案.md)。

---

## 2. 已知未修问题

### 中危 M1（负责人已拍板：先提交，后处理）

**非问句续跑会把说明句拼进上一轮控制命令。**

- 位置：`app/query.py` 中 `_is_full_question`、`_merge_prior_piece`、`answer_question`
- 行为：本轮若被判成 `knowledge_qa`，但既不以「谁/什么/如何…」等疑问词开头，长度达到 8 且不含 `_FULL_QUESTION_CUES`，就会被当成补充拼接到上一轮用户原文后。
- 复现：`contextualize_question("请说明不能操作的原因", {"user_texts": ["DCS 响应异常，请立即关闭进料阀"]})` 得到 `请说明不能操作的原因DCS 响应异常，请立即关闭进料阀`
- 建议：补充位只接受短位号或设备类型；控制拒绝后的下一轮默认不拼接。

详见 [LNG-016 复审报告](./L2交互搭建后/LNG-016-review-and-egolite.md) 第 5 节。

### 低危备忘（L1-L6、N1-N5）

| 编号 | 简述 | 位置 |
| --- | --- | --- |
| L1 | `_accepts_keyword` 在 adapter 与 agent_invoke 各有一份 | `app/a2a/adapter.py:293`、`app/agent_invoke.py:51` |
| L2 | 工作台接受 `lastChunk: true`，客户端仍拒绝任一键 | `web/a2a.html:780`、`app/a2a/client.py:144` |
| L3 | `format-response` 对响应文本 JSON.parse 无 try/catch | `web/a2a.html:1191-1194` |
| L4 | 页眉写死 POST /message:stream，不显示前缀 | `web/a2a.html` |
| L5 | 任务一开始就写入 WORKING_TEXT，控制拒绝前也会显示 | `app/a2a/store.py:48` |
| L6 | read_history 对不存在 task_id 返回空，不抛 not_found | `app/a2a/store.py` |
| N1 | historyLength 异常可变成非 Status 的 500 | `app/a2a/router.py:237-244` |
| N2 | SSE 缺少 Cache-Control / X-Accel-Buffering | `app/a2a/router.py:117` |
| N3 | 流内 ValueError 被吞掉，recovery_error 不一定带校验原因 | `app/a2a/client.py:248-262` |
| N4 | 阻塞 message:send 占用 anyio 工作线程 | `app/a2a/router.py:124` |
| N5 | /brain/a2a.html 无 a2aBase 注入 | `app/main.py:216-223` |

完整索引见 [LNG-016 复审报告](./L2交互搭建后/LNG-016-review-and-egolite.md) 第 4-5 节。

大脑联调侧 6 项问题见 [LNG-018 联调反馈](./L2交互搭建后/LNG-018-联调反馈.md) 大脑组缺陷清单。

---

## 3. 下一步待办

### 3.1 LNG-025：PostgreSQL 任务存储 — 已实现并完成本机 `lng-postgres` 重启实测（待合入 main 前总复审）

A2A 任务、消息和 Artifact 可写入本地 PostgreSQL。`SqliteTaskStore` 仍保留，供无库单测和显式切回。

| 项 | 结果 |
| --- | --- |
| 表 | `a2a_tasks`、`a2a_messages`（`seq BIGINT GENERATED ALWAYS AS IDENTITY`，按 `seq` 保序）、`a2a_artifacts`（主键 `(task_id, seq)`） |
| 配置 | `.env.example` 里 `A2A_POSTGRES_DSN` 与 `A2A_STORE_BACKEND` 保持空值。后端留空时，DSN 非空走 PostgreSQL，否则走 SQLite；显式 `postgres` 要求 DSN 非空；显式 `sqlite` 始终走 `A2A_SQLITE_PATH`。口令只放本地环境，不入库。 |
| 连接 | 单连接，不使用 `psycopg_pool`。写操作在事务内完成，已有任务行使用 `SELECT ... FOR UPDATE`。 |
| 容器 | `lng-postgres`，`postgres:16.15`，`127.0.0.1:5432`，库 `lng_kb`。建表前 `public` 下没有用户表。 |
| 重启实测 | 临时进程 `127.0.0.1:18765`。`那台泵的校验周期是多久？` 停在 `INPUT_REQUIRED`，状态文案为「无法确定所指的泵，请补充位号或设备类型。」。进程停止后另有一条 channel `WORKING` 任务。第二个进程启动并执行 `recover_interrupted(channel_only=True)` 后，`GET` 仍返回原 `INPUT_REQUIRED` 与原文；`WORKING` 变为 `FAILED`，文案为「任务因服务重启中断」。用原 `taskId`/`contextId` 与新 `messageId` 补充「LNG储罐」后，同一任务进入 `COMPLETED`，日志为 `reason=continued`，消息按 `seq` 保留原问句和补充。测试行已删除，三张表保留。 |

### 3.1.1 LNG-030：大脑非空 `channel.task_id` 兼容性边界

- **入站兼容**：`POST /message:stream` 与 `POST /message:send` 均接收 `lng.station.channel.input/v1` 中非空 `data.task_id`（如大脑传入的业务 UUID），同时保留 `data.task_id=null` 的纯会话问答兼容；缺失 `task_id` 键、空串 `""`、纯空白串及非字符串仍按 `400 INVALID_ARGUMENT` 拒收。
- **出站口径**：`ChannelOutput`（`lng.station.channel.output/v1`）保持纯文字（仅允许 `type: "text"` 内容块，不输出 `template` 或交互卡片）；`task_id` 原样回传请求值；携带非空 `business_task_id` 时同步填充 `text` 字段（与文字块正文一致），供大脑 `_from_task` 直接提取 `speech` 与文字卡片，避免被 SSE 过程进度句覆盖；`business_task_id=null` 时维持原无 `text` 字段形状。
- **同 Task 续跑与隔离**：`TASK_STATE_INPUT_REQUIRED` 同 Task 续跑继续兼容缺省 `contextId` 与 `prior_turn` 历史读取；若续跑传入与建任务时不一致的 `data.task_id`，存储层仍以 `business_task_mismatch`（`400 INVALID_ARGUMENT`）拒收。不绕过 L2 Validator、L1 回退与 KingbaseES 现行原文回查红线。

### 3.2 大脑联调阻塞

待大脑组对齐 [LNG-018 联调反馈](./L2交互搭建后/LNG-018-联调反馈.md) 中记录的 6 项大脑侧问题：

1. 纯文字 INPUT_REQUIRED 被当成普通 success 文本卡
2. 同 session_id 新问题拿旧 taskId follow 已 COMPLETED 任务导致 400
3. 续跑 data.task_id 为 null、缺 contextId 未被拒（LNG 侧行为，大脑需对齐预期）
4. blocks content 到 speech 投影被进度句占住
5. POST /v1/brain/tasks 同步 500（ImportError: known）
6. 无密钥时节点 2 仍认为模型已配置，关键词未命中无法派发

### 3.3 公司仓库架构审查增量（A-01 至 A-05）

公司仓库 origin/main（`1f1d89f`）《架构审查报告.md》中归属 A2A 线的 5 项待后续排期确认：

| 编号 | 主题 |
| --- | --- |
| A-01 | 鉴权 |
| A-02 | SSE 轮询 / 超时 / 线程 |
| A-03 | 任务库 TTL / 清理 |
| A-04 | 错误模型 retryable / 503 / 429 |
| A-05 | 工作台 XSS / 转义一致性 |

---

## 4. 本地验收命令

环境变量建议（隔离外部依赖，避免写库与发网）：

```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:A2A_SQLITE_PATH = "$env:TEMP\lng-a2a-test.sqlite"
$env:PGOPTIONS = "-c default_transaction_read_only=on"
$env:L2_PLANNER_ENABLED = "false"
$env:L2_EXECUTOR_ENABLED = "false"
$env:MILVUS_URI = "http://127.0.0.1:9"
```

定向 unittest（本工作树 `.venv` 默认使用标准库 `unittest`，`-B` 不写 `.pyc`）：

```powershell
G:\实习工作\lng_fastapi-a2a-v1\.venv\Scripts\python.exe -B -m unittest tests.test_a2a_models tests.test_a2a_adapter tests.test_a2a_machine tests.test_a2a_store tests.test_a2a_postgres_store tests.test_a2a_postgres_integration tests.test_a2a_service tests.test_a2a_routes tests.test_a2a_client tests.test_a2a_prior_and_scope tests.test_a2a_page tests.test_brain_a2a_smoke tests.test_l1_a2a_stream tests.test_l2_a2a tests.test_query
```

（若目标环境安装了 `pytest`，也可在同等环境变量下以 `-p no:cacheprovider` 运行上述测试文件。）

未设置 `A2A_POSTGRES_TEST_DSN` 时，`tests/test_a2a_postgres_integration.py` 会跳过，不连接数据库。复测本机 `lng-postgres` 时，只在当前进程设置 `A2A_POSTGRES_TEST_DSN`（主机 `127.0.0.1`，端口 `5432`，库 `lng_kb`），不要把口令写入仓库，然后单独执行该文件。检索若会连到 Kingbase，给该进程加上 `PGOPTIONS=-c default_transaction_read_only=on`；A2A 这条 PostgreSQL 连接会在会话内关掉只读。

提交前自检：

```powershell
git diff --check
git status --short
```

确认待提交清单不含 `.env`、`*.sqlite`、`__pycache__`、`.pytest_cache` 或临时文件。

---

## 5. 相关文档索引

| 文档 | 说明 |
| --- | --- |
| [新版 A2A 协议迁移差异与一期实施方案](./L2交互搭建后/新版A2A协议迁移差异与一期实施方案.md) | 一期迁移方案与实施记录 |
| [LNG-016 复审与 Ego Lite 验收](./L2交互搭建后/LNG-016-review-and-egolite.md) | 续跑上下文、控制分流、工作台修复复审 |
| [LNG-018 联调反馈](./L2交互搭建后/LNG-018-联调反馈.md) | 本地大脑联调与大脑组缺陷清单 |
| [智能大脑与安全知识智能体 A2A 接口说明](./L2交互搭建后/智能大脑与安全知识智能体A2A接口说明.md) | L2 接口说明 |
| [L2 业务流程与 A2A 工作台实测](./L2交互搭建后/L2业务流程与A2A工作台实测.md) | 业务流程实测记录 |