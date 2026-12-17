# LNG-086 本地 openGauss 迁移记录

2026-12-17，main 36860fb。本机 127.0.0.1:54329 对应 lng-opengauss（7.0.0）。LNG-091 已将原 A 库 agents 改为 agents_a_backup，再将临时 PG 库改为 agents。日常开发仅用 agents.safeqa。

## 来源与备份

按负责人最后指令，两个 SQL 均取 backup/personal-wip-20261217-123942 的 git show 原始字节，与本机公司仓库 G:\实习工作\company-git\ExpertAgent 的本地分支 fix/a2a-opengauss-session-migration（d3927e0756323dc2d04ffd8bec5b95b8ad46d65d）只读比对一致。未核验远端或公司数据库。保留兼容版，勿撤回。opengauss_safeqa.sql 和 migrate_a2a_sessions.sql 的 Git blob 分别为 00cf3781b9a634bbde4dcef1561acc4940cd752d 和 f585cabaf109f8171025b45b28e5065c33d78a98。

在项目根目录使用 PowerShell 核对来源。按文件名对照工作区原始字节与两个仓库的 blob ID。

~~~powershell
$company = 'G:\实习工作\company-git\ExpertAgent'
git -C $company rev-parse fix/a2a-opengauss-session-migration
git -C $company ls-tree d3927e0 sql/opengauss_safeqa.sql sql/migrate_a2a_sessions.sql
git ls-tree backup/personal-wip-20261217-123942 sql/opengauss_safeqa.sql sql/migrate_a2a_sessions.sql
git hash-object --no-filters sql/opengauss_safeqa.sql sql/migrate_a2a_sessions.sql
~~~

## 从已有备份重建全新 PG 库

先暂停写入。仅使用本机可信的 gs_dump 数据文件，确认容器、端口、agents_user 与 kb_reader 已就绪。逐条运行，任一命令失败立即停止。下列为已执行步骤，仅在全新目标和空备份目录复现，禁止覆盖现有备份。

# 仅在 agents 名称空闲时执行。原始 A 库备份已在 $HOME/lng086。
python -B docs/modules/openGauss迁移/create_local_pg.py "$HOME/lng086/data.sql" agents
docker exec -u omm lng-opengauss bash -lc "gs_dump -a -n safeqa -f /tmp/lng091_recheck.sql agents"
docker cp lng-opengauss:/tmp/lng091_recheck.sql "$HOME/lng091_recheck.sql"
~~~

最后两条命令导出复核快照 lng091_recheck.sql（历史文件名 pg.sql）。对照 data.sql 与 pg.sql 中每个 COPY 区块，按行排序，仅把源 a2a_tasks 末列的 NULL 标记转换为空串后比较。下文日志和本机复验脚本属于当次证据，建库和迁移不依赖这些文件。

本地证据目录 C:\Users\10650\lng086，含历史数据，勿提交。全库 agents.sql 的 SHA256 为 55F7093D957DCCA41AF1DF9E7D5626306724220C9AD0E4DC60D98284EF59DEE4。仓库内 create_local_pg.py 用 gsql ON_ERROR_STOP 执行 CREATE DATABASE agents DBCOMPATIBILITY='PG'，同名库已存在时停止，隔离复验时才替换 CONNECT 授权目标。导入 data.sql 时去掉禁用触发器的 replica 设置，保持外键检查。随后原样运行会话迁移（两次 UPDATE 0），再执行下句（UPDATE 9），最后按 sql/kb_readonly.sql 将库和模式映射到 agents.safeqa 授权。

~~~sql
UPDATE safeqa.a2a_tasks SET session_id='' WHERE session_id IS NULL;
~~~

**PG 模式每次迁移后都必须执行上述 UPDATE**，包括重跑 sql/migrate_a2a_sessions.sql。脚本已自动执行。NULL 与空串在业务上均表示未绑定，SQL 比较语义不同。迁移会把空串重新转为 NULL 并尝试按首条消息回填，先确认人工归属未变，再将剩余 NULL 统一为空串。A 模式空串自动转 NULL，无须此步。切换前核验下列结果依次为 23、14、9、0。

~~~sql
SELECT count(*), count(DISTINCT NULLIF(session_id, '')),
       count(CASE WHEN session_id = '' THEN 1 END),
       count(*) - count(session_id)
FROM safeqa.a2a_tasks;
~~~

compare.log 对两份 COPY 数据排序逐行比较，仅规范化任务末列 NULL 到空串，九表全部相等。任务 23（14 个不同非空绑定、9 个空串、0 NULL），消息 39，Artifact 73，文档及批次各 10，叶子、中文索引和 BM25 统计各 903，倒排 85488。唯一索引条件为 length(session_id) > 0。kb_reader 可查叶子，无更新和任务读取权限。agents_user 有序列 USAGE，迁入 setval 40，回滚续跑测试后 last_value 46、max(seq) 40，序列取号不回滚。再次执行迁移会清空空串，须重新核对归属并执行上述 UPDATE。

## 本机复验（脚本为本机副本，已更新目标库）

~~~powershell
$env:PYTHONPATH=$PWD.Path
$env:LNG_KEYWORD_MODE='legacy'
.venv/Scripts/python -B "$HOME/lng091/search.py"
.venv/Scripts/python -B "$HOME/lng091/session.py" resume
.venv/Scripts/python -B "$HOME/lng091/session.py"
~~~

search.log 记录查询“泄漏”的 legacy、zh、bm25 和向量各 5 条。现有 clause_chunks_eval 与新库 903 个 leaf_id 双向一致，向量首条 kb-safety-2026-cb91c4d336cb，5 条均与数据库原文一致。未重建集合。

session.log 记录存储层进程重启验证。父进程取两条待补充记录作对照，仅将 session_id 传给全新 Python 子进程。子进程运行 recover_interrupted 后按会话查找外层任务。父进程再用新 messageId、不传 taskId 和 contextId 调用 _begin，回滚后再次启动确认状态保留。复跑 resume 会消耗序列号。该轮未重启 Docker，HTTP 补验见下文。

~~~text
84480c1f-7fc5-4351-b97a-2b458a6fae64 TASK_STATE_INPUT_REQUIRED
continued 84480c1f-7fc5-4351-b97a-2b458a6fae64
f7ec4172-12c3-40a7-9e8e-6eb7c2726b7b TASK_STATE_INPUT_REQUIRED
continued f7ec4172-12c3-40a7-9e8e-6eb7c2726b7b
~~~

~~~powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$files=(Get-ChildItem tests/test_*.py | Where-Object Name -Match '^test_(a2a|opengauss|load|keyword|retrieval_keyword|g1_2)').FullName
.venv/Scripts/python -B -m pytest -p no:cacheprovider -q -rs --tb=short @files
~~~

tests.log 记录 272 passed, 14 skipped, 66 subtests passed。11 项需 Playwright，3 项需专用本地 5432 测试 DSN。禁用 pytest 缓存和字节码写入，app、scripts、tests 未发现本次新增 pyc，无需删除既有缓存。

## LNG-088 补验与验收边界

- **人工归属优先**。_load 读取时只认任务列，NULL 映射为空串，不再从首条消息推导 session_id，防止人工解除的绑定在读取时重新出现。首条消息仅在迁移阶段参与回填。临时 PG 副本实测，已完成任务 43a863a8、62daa7c8、b181cfd3 携带旧 taskId 和原会话续跑均返回 session_mismatch。这是预期收紧。不带外层 taskId 时仍按会话定位到人工指定的 f7ec4172，另外 6 条无绑定历史没有可推导的会话。见 check088.log。
- **库名保护**。app/site_databases.py 的 SITE_DATABASES 是运行时与导入保护共同使用的不可变集合。独立常量模块不加载 .env，避免离线脚本因导入数据库配置而改变目标。
- **A 模式恢复**。以 omm 创建 lng088_restore_a（DBCOMPATIBILITY='A'），用 gsql -v ON_ERROR_STOP=1 将 agents.sql 原始字节导入空库。执行兼容建表副本（仅 CONNECT 指向临时库）及原版迁移。两次 UPDATE 0，空串 IS NULL 为真，唯一索引条件为 length(session_id) > 0。重新导出 safeqa，九张表 COPY 数据排序后与原 data.sql 逐行相等。见 restore088.py、a088.log、compare088.log。
- **PG 与 HTTP**。用上述仓库脚本将目标参数改成 lng088_verify_pg，执行 UPDATE 9。http088.py 使用项目 mount_a2a、真实 PostgresTaskStore 和本机 Uvicorn，按 /v1 前缀挂载。两次 POST /v1/message:send 之间关闭并重建服务和连接，同一用户、同一 session_id、新 messageId，不传外层 taskId、contextId。使用 fake_executor 验证路由与持久化，未验证真实模型或智能大脑。http088.log 依次输出 HTTP 状态、taskId、contextId、任务状态、Artifact 数。

~~~text
200 4c84d9ff-6ec2-471a-91d2-4f346c455c6f a0c41871-75ca-494a-af62-f7c053b15605 TASK_STATE_INPUT_REQUIRED 1
200 4c84d9ff-6ec2-471a-91d2-4f346c455c6f a0c41871-75ca-494a-af62-f7c053b15605 TASK_STATE_INPUT_REQUIRED 2
~~~

两个临时库已删除，cleanup088.log 确认仅剩原目标 当时的 A 库和临时 PG 库匹配检查条件。tests088.log 复跑上文命令，272 通过、14 跳过、66 子测试通过，跳过原因同上。未生成需清理的项目缓存。证据文件均在上述本机证据目录。

## LNG-091 改名与防误写

改名前 pg_stat_activity 两库均为零连接，核对全库备份结束标记和上述 SHA256 一致。omm 从 postgres 依次执行两次 ALTER DATABASE RENAME。项目 .env 的 OPENGAUSS_DB 和 JDBC URL 已指向 agents，A2A_OPENGAUSS_DSN 为空，沿用应用连接。已有进程须清除旧环境覆盖并重启。

agents_a_backup 设置 default_transaction_read_only=on，撤销 agents_user 在 safeqa 全部表和序列上的权限后仅恢复表 SELECT，撤销 PUBLIC 和应用账号的 public 模式 CREATE、库 CREATE 和 TEMP。实测 agents_user 可读旧库 903 叶子及 23/39/73，9 条未绑定仍是 NULL。UPDATE 任务被只读事务拒绝，主动关闭默认只读后 UPDATE 叶子仍被 ACL 拒绝。导入入口无条件拒绝备份库。所有者和管理员可调整权限，禁止用于日常连接。

改名后两库 safeqa 各 73 列。agents 为 PG，事务可写，六张知识表允许应用增删改查和 TRUNCATE，三张 A2A 表允许增删改查，消息序列允许 USAGE 和 SELECT。叶子 903，任务、消息、产物 23/39/73，绑定 14、空串 9、NULL 0。两条待补充任务仅凭 session_id 跨进程找到原任务并续跑，事务回滚，序列 48 高于最大消息号 40。三种关键词和向量各返回 5 条，向量原文一致，两端 903 个 ID 相同。上述 pytest 命令 273 通过、14 跳过、66 子测试通过，日志见 $HOME/lng091/tests.log。未重跑 HTTP 演练。

## 回退

只读核查直接连接 agents_a_backup。需写入演练时，在隔离 A 库恢复 agents.sql，并核对权限及 NULL 语义。禁止直接解锁备份库。正式回退须先停写、另备份 PG、对账并补齐切换后增量，断开连接后由 DBA 将 PG 改为保留名，再把已验收的恢复库改为 agents，复核授权后重启应用。旧快照不会自动同步增量。

## LNG-093 备份库加固与 HTTP 复验

仅在 agents_a_backup 将无关系对象的 kb_reader 模式属主转给 omm。确认对象非跨库共享后，撤销 PUBLIC 对 pg_catalog.pg_settings 的 UPDATE 和对 dbe_pldeveloper.gs_source、gs_errors 的 INSERT、UPDATE、DELETE。这也限制该库普通用户通过视图改参数及写入 PL 开发记录。默认只读仍开启。仅管理员可在维护窗口执行 ALTER DATABASE agents_a_backup RESET default_transaction_read_only 后重连并按需恢复 ACL，日常禁止解锁。

agents_user 和 kb_reader 均无库 CREATE、TEMP 权限。扫描 pg_namespace 和 pg_class，有 CREATE 权限的模式和有增删改权限的表、视图均为 0。两账号均能读取 903 叶子，关闭会话默认只读后，在 kb_reader 建表和对 safeqa.kb_leaf 增删改均报 permission denied。在线入库和读账号授权拒绝备份库及 lng_kb，保留 agents。

本机 Uvicorn + fake_executor + agents（PG）两轮 POST /v1/message:send，中间重建服务和存储。仅凭相同 session_id 和不同 messageId，两次 HTTP 200、INPUT_REQUIRED，Task 53b4a212-f094-442a-9425-c89d5c073513 和 Context 均不变，Artifact 从 1 增至 2。按随机会话删除测试产物、消息、任务，消息序列前进至 50。两库 safeqa 九表按表名排序、每表按 Python 行字典 repr 排序，逐表累加表名和行列表元组 repr 的 UTF-8 字节计算 SHA256。前后行数及摘要相同，备份库 71b40c9ee47dca4fd4629ef9ead77d2300bb05303790407692f1beb2c883a0ff，PG 库 ba8e02330afb82bf010da65151797d654ebb815ee132806d076743e46ee487a4。未接真实模型。

两份 SQL 的 git hash-object --no-filters 与上文 backup 分支 blob 一致。上述测试范围增加 test_ingest 和 test_p0_hardening 后 298 通过、14 跳过、70 子测试通过，日志位于 $HOME/lng091/tests093.log。
