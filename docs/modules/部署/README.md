效力：部署现行操作指引。

# 在 agents.safeqa 部署知识库和 A2A

本机 A 库迁往 PG 库的建库、导入、复验和回退命令见 [LNG-086 本地迁移与 LNG-088 补验](LNG-086-本地PG迁移.md)。请勿将本地容器命令用于公司环境。

## 会话迁移验收

每次运行 sql/migrate_a2a_sessions.sql 后，核对人工指定的会话归属。PG 模式必须执行以下收尾步骤。迁移脚本重跑时会再次把空串转成 NULL。两者在业务上均表示未绑定。A 模式自动把空串存为 NULL。

~~~sql
UPDATE safeqa.a2a_tasks SET session_id='' WHERE session_id IS NULL;
~~~

读取任务时 _load 只认 session_id 列，不再从首条消息推导归属。已解绑的历史任务若携带旧 taskId 和已改绑的会话续跑，预期返回 session_mismatch。验收时还要省略外层 taskId 和 contextId，以同一用户、原 session_id 和新 messageId 续跑，确认命中人工指定的任务。上述报告记录了三条历史任务的验证结果。

## 驱动与配置

在独立部署环境安装场站提供的 openGauss 7.0.0 版 psycopg2。核对操作系统、CPU 架构、Python ABI 和随包 libpq 的动态库搜索路径。若交付 wheel，用该环境的 python -m pip install 加本地 wheel 路径安装。不要混装同名的社区 psycopg2-binary。以下检查只导入模块。

~~~sh
python -c "import psycopg2; from psycopg2 import sql; from psycopg2.extras import RealDictCursor, Json; print(psycopg2.__file__)"
~~~

宿主机（场站直启进程）使用场站提供的 openGauss-Python-7.0.0-*.tar.gz 和 LNG_DB_DRIVER=psycopg2，与 .env.example 一致。未设置驱动时默认 psycopg（测试环境通用镜像自带 psycopg 3，不保证支持现场认证；如需容器派生镜像，需匹配 OS、glibc、CPU 和 Python ABI，在派生镜像中安装场站 wheel 并设置 LNG_DB_DRIVER=psycopg2）。正式运行不经过这些镜像，服务直接 python 起。修改环境后重启。按根目录 `.env.example` 配置，另由部署环境注入主账号密码。旧金仓环境变量已废弃，没有兼容别名。

~~~ini
LNG_DB_DRIVER=psycopg2
OPENGAUSS_HOST=127.0.0.1
OPENGAUSS_PORT=54329
OPENGAUSS_USER=agents_user
OPENGAUSS_PASSWORD=
OPENGAUSS_READONLY_USER=kb_reader
OPENGAUSS_READONLY_PASSWORD=
OPENGAUSS_DB=agents
OPENGAUSS_SCHEMA=safeqa
# 仅供 JDBC 客户端参考。Python 使用分项连接参数。
OPENGAUSS_URL=jdbc:opengauss://127.0.0.1:54329/agents
OPENGAUSS_STATEMENT_TIMEOUT_MS=5000
A2A_OPENGAUSS_SCHEMA=safeqa
A2A_STORE_BACKEND=opengauss
A2A_OPENGAUSS_DSN=
MILVUS_COLLECTION=clause_chunks
~~~

显式 DSN 优先。opengauss 后端留空 DSN 时，程序用主账号生成 libpq 关键字连接串，自动转义单引号与反斜杠，密码原样注入，无需 URI 编码。只读密码留空时查询也用主账号。后端未配置或留空时默认使用 opengauss。旧版 postgres 开关须改为 opengauss，旧 DSN 和模式变量须改用上方名称，残留非空旧值会阻止 openGauss 启动。仅显式设置 A2A_STORE_BACKEND=sqlite 时使用 A2A_SQLITE_PATH 指定的文件。

OPENGAUSS_SCHEMA 默认为 safeqa，A2A_OPENGAUSS_SCHEMA 留空时，自动复用连接会沿用知识库模式，显式 DSN 则保留无前缀自动建表。模式名须完整匹配 [a-z_][a-z0-9_]*。auto 优先导入 psycopg，无法导入时使用 psycopg2。显式指定驱动时导入失败会报错。SQLite 不使用 PostgreSQL 模式。

## 建库对象与权限

1. DBA 在 agents 库确认已有 agents_user 角色。无需创建其他角色。
2. 用对象所有者身份在 agents 执行 `sql/opengauss_safeqa.sql`。脚本不创建登录凭据，不搬迁旧数据。已有同名表需先核对列和约束。索引语法见 [openGauss 7.0 CREATE INDEX](https://docs.opengauss.org/en/docs/7.0.0/sql_reference/create_index.html)。
3. agents_user 可在线入库、读写 A2A 并使用消息序列。指定 A2A 模式后应用仅探测三张预建表。agents + safeqa 下，加载和建索引脚本跳过默认建表模板。
4. agents_user 具备六张知识库表的读写及 TRUNCATE 权限，可执行批量重装和索引重建。评测继续使用隔离库。
5. 业务 SQL 使用完整模式名，无需修改 SEARCH_PATH。核对 safeqa 下 9 张表、1 个视图、13 个显式索引，以及 kb_leaf.obligation 可以为 NULL。已有表不会自动更改约束。
6. 需要独立只读账号时，DBA 可设置 OPENGAUSS_READONLY_PASSWORD 后运行 `python -m scripts.grant_kb_reader`，会创建 kb_reader 或重置其口令。须用有角色管理和授权权限的账号执行，核对继承权限，脚本不会修改 .env。

## 部署与运行

服务在场站直接用 Python 启动，不使用 Docker；openGauss、Milvus 等中间件独立部署，本仓库不再附带离线交付包。按根目录 README 第 1 节安装依赖（场站驱动用上面的 psycopg2 流程）、按 `.env.example` 配置 `.env`，再以 uvicorn 单进程启动并配置守护（如 systemd）。测试环境的镜像与 K8s 清单只用于 CI 联调，见根目录 README 第 4、5 节。

下列 Python 命令在源码根目录直接执行；先确认数据库、驱动和 Milvus 就绪。

旧部署须由 DBA 单独撤销 kb_reader 历史宽泛权限和默认授权，并检查继承权限。新脚本仅授权七个知识库对象。

## 导入 10 份资料的 903 条正式标准叶子

场站唯一正式知识库为 `agents.safeqa`。只使用交付包的 `formal_903/`，禁止用 phase2 的 105 条基线替代。转换沿用 LNG-034 的 `--eval-override`，将待核实资料标为现行。manifest 保留原始状态和不可引用标记，上线前须由业务方核准效力和引用权限。

先备份数据库和集合，核对上述环境变量、OPENGAUSS_PASSWORD、MILVUS_URI 和 BGE_MODEL_PATH。在解压根目录逐条执行，任一步失败即停止。`--allow-baseline` 显式授权生产重装。第一步按子目录名排序，清空知识库三表后批量装入，第二步重建三张关键词侧表，第三步先验证 10 个文档、903 条唯一叶子及 agents.safeqa.kb_leaf 双向 ID 一致，再向 clause_chunks_staging 写入向量，核对行数并抽检检索结果与原文。验证通过后才删除旧集合并将临时集合改名为 clause_chunks。

请在维护窗口单独执行重建。删除和改名是两次独立操作，期间集合可能短暂不可用。若改名失败，先核对两个集合的状态。若正式集合缺失且临时集合仍在，重跑会中止并保留临时集合。请先核对 903 条数据，再手动执行 `rename_collection('clause_chunks_staging', 'clause_chunks')`。

~~~sh
python scripts/load_eval_documents.py --bundle-dir formal_903/docs --allow-baseline
python scripts/build_keyword_mode_index.py --cut bigram --allow-baseline
python scripts/load_milvus_vectors.py --jsonl formal_903/all_leaves_903.jsonl --allow-baseline
~~~

第一步确认 loaded 为 903，按 leaf_type 核对 clause 892 条、definition 11 条。第三步确认 added 为 903，并核对集合与 safeqa.kb_leaf 的 leaf_id 双向差集均为空。

## 现场验收

在隔离环境验证 9 张表、主外键、消息自增序列、数组 GIN、JSONB、tsvector 和 [ON CONFLICT](https://docs.opengauss.org/en/docs/7.0.0/sql_reference/insert.html)。检查 kb_reader 可查叶子且不能修改知识库或读取 A2A。用同一消息 ID 复投并重启，核对任务状态、历史顺序和 Artifact 去重，再分别执行字符串、zh、BM25 检索。

A 模式把空串转为 NULL。obligation 允许空串，读取时将 NULL 还原为空串。已有旧表需由 DBA 执行 `ALTER TABLE safeqa.kb_leaf ALTER COLUMN obligation DROP NOT NULL;`，再应用新版授权。文档、叶子、批次和任务必填文本拒绝空值及纯空白，允许为空的字段仍按业务传入。空分词向量用空格构造。现场应验证空串、中文、事务回滚和并发锁。切回本地时恢复原连接和配置并重启，已写数据需单独迁移。
