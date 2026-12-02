# Gate A 复核报告

复核日期：2026-11-30。依据 `接口梳理输出/03_Gate_A独立审核报告.md` 的 GA-01 至 GA-16，对照三份修正稿和当前源码复核。本次不修改业务代码、测试代码和这三份修正稿。

## 1. 复核版本及范围

| 项 | 内容 |
| --- | --- |
| 分支 | `接口梳理` |
| 复核时 HEAD | `3886b4fe919c3dc08d85e771e4dfe834180ed586` |
| 修正稿所写提交 | `32eb073` |
| 上一份审核 HEAD | `42c574f` |
| 服务版本 | `0.1.0` |
| 复核对象 | `接口梳理输出/02_源码核查报告_P1P2修正.md`、`接口梳理输出/01_安全经验知识智能体_接口梳理_P1P2修正.xlsx`、`接口梳理输出/当前仓库接口源码核查_P1P2修正.json` |
| 原件 | `接口梳理参考/02_源码核查报告.md`、`接口梳理参考/01_安全经验知识智能体_接口梳理.xlsx`、`接口梳理输出/当前仓库接口源码核查.json` 仍在，修正稿没有覆盖它们 |

`3886b4f` 只新增上述三份修正稿。`474f968..3886b4f` 没有 `app/` 或 `tests/`。工作区干净。

## 2. 复核采用的证据

- 上一份审核报告中的必须修正项和非阻断项。
- 三份修正稿的对应段落、字段行和 JSON `notes`。
- 源码抽查：`app/milvus_admin.py`、`app/a2a/router.py`、`app/a2a/models.py`、`app/a2a/service.py`、`app/a2a/adapter.py`、`app/ingest.py`、`app/retrieval.py`、`app/query.py`、`app/agent_graph.py`、`app/ontology.py`、`app/agent_invoke.py`、`sql/kb_leaf.sql`。
- Excel 与 `接口梳理_1127.xlsx` 的工作表名称、顺序和表头一致。数据区非空行：接口总清单 20，字段明细 205，同义字段对照 9，形态字典 11。
- 本次没有重跑 149 项测试。业务源码相对上一份审核中的复跑没有变化，因此不把原先的“149 项通过”改判为失实，也不把它当成一次新的执行记录。

## 3. 原问题闭合情况

| 编号 | 原分级 | 复核结果 |
| --- | --- | --- |
| GA-01 | P1 | 闭合。三个 Milvus 接口的出参改为 `collections`、`samples`、`query`/`hits`。字段明细有元素字段，没有 `samples/hits/collections`。JSON 备注一致。 |
| GA-02 | P1 | 闭合。`message:send` 出参是 `task` 及其子字段。读取和取消的出参是顶层 `id`、`contextId`、`status`、`artifacts`。流式出参是 `task`、`artifactUpdate`、`statusUpdate` 三选一。 |
| GA-03 | P1 | 闭合。入库 10 个键都在字段明细中，含 `skipped_by_status`。报告写明 `skipped` 是各项之和。 |
| GA-04 | P1 | 闭合。检索元素按 `keyword[]` 和 `vector[]` 列出 15 个 `LEAF_COLUMNS` 字段以及 `path`、`score`，没有把现行叶子的 23 列抄进来。 |
| GA-05 | P1 | 闭合。报告、同义字段对照和 `object_ids` 说明都写明它只到 `preflight_query`、图 state 和 configurable，不进入 `run_path1`。`ontology_pack` 进入路径 1。 |
| GA-06 | P1 | 闭合。`actor.user_id` 在报告、ISSUE-004、同义字段对照和字段说明中都改为只做请求校验，不进入 `answer_question`，不写入任务表或 Artifact。 |
| GA-07 | P2 | 闭合。叶子列、入库计数和问答嵌套字段不再使用 `array/object/string` 这类占位。抽查 `sql/kb_leaf.sql`，叶子列的字符串、数组、可空和 `jsonb` 与字段表一致。 |
| GA-08 | P2 | 闭合。接口总清单的工人输出包含 `progress` 和 `remote`，并写明二者固定为空对象。 |
| GA-09 | P2 | 闭合。读取接口写明 `historyLength` 会被解析，当前响应不出现 `history`。 |
| GA-10 | P2 | 闭合。无仓库内调用点的入口标为待确认，并保留基线用途。`web/brain.html` 仍标为 health、ready 和工人入口的仓库内调用方。 |
| GA-11 | P2 | 部分闭合。指令文件不再写成 0 字节或空文件，JSON 写明该状态已失效。提交号从 `474f968` 改为 `32eb073`，但包含这三份文件的提交是 `3886b4f`。见 R-01。 |
| GA-12 | P2 | 闭合。形态字典改为“协议事件和固定空进度”，并写明幂等重放只有 task 帧。 |
| GA-13 | P2 | 闭合。知识检索写明去空白后不足两个字符时返回空数组且 HTTP 200。Milvus 管理检索写明去空白后不足两个字返回 400。 |
| GA-14 | P2 | 闭合。报告第 3 节、问答字段和接口总清单都写明范围外时顶层 `status` 仍是 `completed`，`output.answer_status` 为 `out_of_scope`。 |
| GA-15 | P3 | 未改，修正稿已声明不在本次范围。`/ready` 的 `status` 仍只由 LLM 是否配置决定。 |
| GA-16 | P3 | 未改，修正稿已声明不在本次范围。状态机仍允许 `TASK_STATE_COMPLETED` 配产物状态 `need_clarify`，默认适配器不产生这个组合。 |

路由数量仍是 20。修正稿没有新增虚构接口，也没有删掉已核对的入口。

## 4. 复核新见

### R-01　P2　修正稿写的当前提交比包含它的提交早一个

报告和 JSON 写当前提交为 `32eb073`。Git 中这三份文件由 `3886b4f` 新增，其父提交才是 `32eb073`。`32eb073..3886b4f` 只有这三份文件，没有 `app/` 或 `tests/`。实现结论仍然指向同一份业务源码，版本句本身落后于交付提交。

### R-02　P2　入库 `updated` 的说明窄成了正文变化

字段明细把 `updated` 解释为“正文变化后更新条数”。`plan_ingest` 在已有叶子的规范化内容不同时计入 `updated`；只有 `text` 不同才额外进入 `vector_records`，随后体现为 `milvus_upserted`。依据 `app/ingest.py` 第 67–76 行和第 220–229 行。

字段名、整数类型和“成功响应含该键”都是对的。报告正文只列出键名，没有重复这句过窄说明。影响限于按字段表理解“更新”与“向量重写”的差别。

## 5. 必须修正的内容

没有新的阻断项。GA-01 至 GA-06 的字段和调用链错误已经从三份修正稿中去掉。

建议在后续文档整理时改两处，不要求为此再走一轮完整 Gate A：

1. 把修正稿中的当前提交从 `32eb073` 改为 `3886b4f`，或写明 `32eb073` 是编写时的父提交。
2. 把 Excel 中 `updated` 的说明改为“已存在且规范化内容有变化的条数”。正文变化只对应 `milvus_upserted`。

## 6. 仍然保留的非阻断项

- GA-15：`/ready` 的 `status` 只看 `llm_configured`。
- GA-16：状态机允许、当前适配器不产生的 `COMPLETED` + `need_clarify`。
- R-01、R-02。

上一份审核已经确认的实现边界继续有效：A2A 五接口主流程、幂等、SSE 主顺序、SQLite 三表、ISSUE-001 至 ISSUE-003，以及检索命中不是 23 列。

## 7. 最终复核结论

**CONDITIONAL PASS**

上一份审核的阻断项已经闭合。20 个注册入口、Milvus 响应键、任务读取和取消的响应形状、入库的 `skipped_by_status`、检索命中的 17 个元素字段，以及 `object_ids` 和 `actor.user_id` 的去向，三份修正稿与当前源码一致。可以按这三份修正稿进入下一阶段。

留下的是非阻断说明：提交号仍比包含修正稿的提交早一个，入库 `updated` 的文字说明窄于源码，GA-15 和 GA-16 按修正稿声明继续挂起。这些不推翻已经修正的接口基线。

本次复核到此停止，不修改修正稿，也不进入业务开发。
