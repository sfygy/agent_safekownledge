# LNG-098 单会话记忆与缓存

Item 55，基线 e2459f9。按《记忆机制调研报告》§3–5 方案 B，在 A2A 通道增加一张独立轮次表。默认关闭。普通单轮 API、知识库检索、结论生成和大脑代码均保持原样。

## 大脑适配核对

只读核对 G:\实习工作\大脑 下 configs/agents.yaml、configs/runtime.yaml 和 src/adapters/a2a.py。qa_agent 使用 A2A。以下是源码契约，未运行大脑联调。

- _input_parts 及其数据构造逻辑（约 998–1025 行）转发用户 text、identity.session_id 和 actor.user_id。会话问答传空串业务 task_id。启用时服务将该空串归一为 null，关闭时仍按原有校验。业务 task_id 和信封 taskId 含义不同。
- _message（约 840–850 行）仅在已有句柄时传 taskId，不传 contextId。服务创建上下文，显式续跑仍核验传入的 contextId。_message_id（约 957 行）按请求生成，新轮换号，重试复用。协议层先做 messageId 重放校验。
- _remember_channel（约 853–873 行）在无业务号且 completed、failed、finish 时丢弃会话句柄。启用记忆后，真正的 TASK_STATE_COMPLETED 遇到无 taskId 新消息时，在同一事务释放旧任务的唯一 session_id 绑定并创建新任务。旧任务、原消息和产物仍保留。没有改动 a2a_* 的表定义或索引。
- INPUT_REQUIRED 保留句柄，继续使用原 taskId。当前知识问答 worker 通常把已回答的一轮也映射到 INPUT_REQUIRED，只有未决 need_clarify 或 need_delegate 会建立 prior_turn。该链优先，按原逻辑处理补充，存储时复用 contextualize_question。显式续跑也校验用户。活跃任务上用户不符会拒绝，不能共享未决链。

## 数据流与限制

1. TaskService 仅在开启时初始化 SessionTurns，持久层与缓存均用 (user_id, session_id)。不按用户单独回查。新会话空窗。任务 ID、上下文 ID 和业务号不参与记忆键。
2. 在调用 worker 前按最近 N 轮倒序读取，按紧凑 JSON 的 UTF-8 字节数保守估计 token，超预算停止，不拆轮。普通指代只看最近已回答的当前轮，最近轮未回答则不回退。明确指定“上上轮的设备”才访问前一轮。换题词、独立问题或显式新设备、作业等跳过补全。规则复用 extract_entities，歧义时可注入 TaskService.subject_selector 轻量模型接口，只能在给定实体中选一个，异常或越界保留原问。默认不调用模型。未覆盖的省略表达沿用原问，未做滚动摘要、跨轮向量检索或外部记忆框架。
3. 仅将补全后的 question 送入既有问答流程。历史短结论、出处、leaf_ids 均不作为检索结果或 conclude.py 证据。finish 在任务锁内检查取消、过期及产物后，同事务追加轮次。turn_json 仅含原问、补全问句、状态、实体、通过 conclusion_supported 的短结论、文档名和定位、leaf_ids，不复制 quote 或 speech。联合主键保证轮序，联合唯一键防同一来源消息重复入库。
4. 每个服务实例持有进程内 LRU，TTL 使用单调时钟。写入先失效，提交成功才更新尚有效的窗口，回滚后冷读。只缓存轮次，不缓存检索结果、Embedding 或单独的结论。无跨进程失效广播，多副本需会话亲和或关闭缓存。TTL 只管内存，数据库保留期限由部署方另定。

## 部署与回滚

默认值在 app/configs/memory.yaml，环境变量覆盖 YAML，Pydantic 校验。窗口 1–20，预算、TTL 和容量为正整数。

| 环境变量 | 默认值 | 含义 |
|---|---|---|
| LNG_MEMORY_ENABLED | false | 总开关 |
| LNG_MEMORY_WINDOW_TURNS | 3 | 最多轮数 |
| LNG_MEMORY_TOKEN_BUDGET | 1200 | 整轮估算预算 |
| LNG_MEMORY_CACHE_ENABLED | true | 总开关打开后启用热缓存 |
| LNG_MEMORY_CACHE_TTL_SECONDS | 300 | 缓存有效秒数 |
| LNG_MEMORY_CACHE_CAPACITY | 256 | 缓存会话数上限 |

openGauss PG 兼容模式新装使用 sql/opengauss_safeqa.sql，已有 safeqa 由 DBA 先执行 sql/migrations/002_session_turns.sql。两者使用相同的幂等 DDL，运行角色 agents_user 仅需新表 SELECT、INSERT。自定义 schema 需同步替换脚本中的 safeqa 并配置 A2A_OPENGAUSS_SCHEMA。SQLite 和无前缀本地适配器按需建表。不开启时不访问轮次表。没有 kb_leaf 或 a2a_* 的 DDL 迁移。

回滚时将 LNG_MEMORY_ENABLED 设为 false 并重启全部实例，清除进程缓存，保留历史表和已创建任务。旧句柄不会重新绑定。仅关闭缓存可设 LNG_MEMORY_CACHE_ENABLED=false。重新开启会继续读取同键已存轮次。

## 离线验收

在本子工作树 PowerShell 执行以下命令。定向验收可在最后追加 tests/test_session_memory.py。

~~~powershell
$env:A2A_OPENGAUSS_TEST_DSN=''; $env:PYTHONDONTWRITEBYTECODE='1'; $env:PYTHONUTF8='1'; & 'G:\实习工作\lng_fastapi\.venv\Scripts\python.exe' -m pytest -q --tb=short
~~~

定向 9 项通过。全量 640 通过、18 跳过、150 个子测试通过。全量依赖 Git 忽略的 处理文件lng_kb/泄漏细则测试用例.jsonl，本树从主工作树只读复制，未纳入提交。Agent Card 测试快照同步到基线已有 a9048b9 的描述，未改运行名片。SQL 通过 SQLite 重复建表、脚本对照及 OfflinePostgresConnection 方言模拟验证。未连接真实数据库、生产服务或外部模型。
