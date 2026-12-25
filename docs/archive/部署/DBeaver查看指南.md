> 路径注记：正文保留当时位置，参见[迁移对照](../../README.md)。 deploy/ 与 Milvus 旧部署路径已失效，现行步骤见[部署指引](../../modules/部署/README.md)。

# DBeaver 查看指南

> 归档说明：环境变量名称已按 LNG-054 更新，历史参数仅供本地金仓参考。当前场站配置见仓库根目录 .env.example。

更新时间为 2026-11-24。

DBeaver 用来查看金仓里的叶子正文和出处。Milvus 没有 DBeaver 驱动。向量只通过本服务的只读接口查看，看到 `leaf_id` 后再回金仓取正文。向量和分数都不是引用。

## 1. 准备只读账号

在仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe scripts\grant_kb_reader.py
```

脚本创建或更新登录用户 `kb_reader`。密码读取本机 `.env` 的 `OPENGAUSS_READONLY_PASSWORD`。这个键还不存在时，脚本会生成一串密码并追加到 `.env`。`.env` 不提交。示例文件里只写占位符 `<OPENGAUSS_READONLY_PASSWORD>`。

该用户可以查询 `kb` 下的表和视图，包括 `kb.kb_leaf` 和 `kb.v_kb_leaf_overview`。不能插入、更新或删除这些表。

已核对：现行叶子 105 条。第三条（二）的 `leaf_id` 是 `kb-safety-2026-c6bfc482a961`，正文包含「逸散性泄漏」。更新和插入返回权限不足，SQLSTATE 为 `42501`。

## 2. 在 DBeaver 中连接金仓

先准备人大金仓 JDBC 驱动包，类名是 `com.kingbase8.Driver`。驱动包放在本机，不放进仓库。

在 DBeaver 中打开驱动管理，新建驱动：

- 驱动名称：`KingbaseES`
- 类名：`com.kingbase8.Driver`
- URL 模板：`jdbc:kingbase8://{host}:{port}/{database}`
- 默认端口：`54321`
- 添加本机的 `kingbase8` JDBC 包

然后新建连接：

| 项 | 值 |
| --- | --- |
| 主机 | `127.0.0.1` |
| 端口 | `54321` |
| 数据库 | `lng_kb` |
| URL | `jdbc:kingbase8://127.0.0.1:54321/lng_kb` |
| 用户 | `kb_reader` |
| 密码 | `.env` 中的 `OPENGAUSS_READONLY_PASSWORD` |

不要勾选把密码保存进项目文件。对照文件是 `deploy/dbeaver-data-sources.example.json`，其中的密码是占位符。

本机已用上述主机、端口、数据库和用户连上金仓并完成查询。DBeaver 图形界面本次没有打开。

## 3. 查询正文和出处

打开 `sql/dbeaver_leaf_queries.sql`，用 `kb_reader` 执行。

现行叶子的正文和出处：

```sql
SELECT leaf_id, doc_name, locator, title_name, level, text
FROM kb.v_kb_leaf_overview
WHERE valid = '现行'
ORDER BY locator;
```

按条款定位回看原文：

```sql
SELECT leaf_id, doc_name, locator, text
FROM kb.kb_leaf
WHERE locator = '第三条（二）' AND valid = '现行';
```

## 4. 查看 Milvus 后再回查金仓

DBeaver 不连接 Milvus。集合、抽样和向量检索走本服务的只读接口。这些响应没有条款正文。

服务地址是 `http://127.0.0.1:8000`。

列出集合：

```text
GET /v1/admin/milvus/collections
```

抽样只看主键和向量前 8 个数：

```text
GET /v1/admin/milvus/collections/clause_chunks/sample?limit=5
```

按问句召回主键和分数：

```text
POST /v1/admin/milvus/search
{"query":"泄漏后怎么处置","collection":"clause_chunks","limit":1}
```

已核对这一问。接口返回 `kb-safety-2026-a0803648eacd`，分数约为 0.780。再用只读用户在金仓执行：

```sql
SELECT leaf_id, doc_name, locator, text
FROM kb.kb_leaf
WHERE leaf_id = 'kb-safety-2026-a0803648eacd' AND valid = '现行';
```

回查结果是《国家管网集团站场设备设施泄漏管理细则》第二十四条，正文以「对于不能及时消除的泄漏应当进行风险评估，」开始。引用以这里的 `text` 为准。

Attu 可以看向量集合，地址是 `http://127.0.0.1:3000`。在 Attu 里填写 `milvus:19530`，不要填写 `127.0.0.1:19530`。Attu 里的向量同样不是引用。

`brain.kb_vector_audit` 等审计视图还没有建立。现在不要在 DBeaver 里找这些视图。
