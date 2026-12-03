# Gate 1（精简版）：最小数据隔离与检索准确率评测方案

- **文档日期**：2026-12-03
- **状态**：按 Grok 审查意见修订；只输出方案，不修改代码、不写数据库
- **代码基线**：`42736b5`（`1f94000` 及其前两个提交只新增文档，检索代码未变）
- **任务依据**：`docs/评测脚本/评测脚本实施总览.md`
- **审查结论**：修改后通过；本版已落实 A1–A6，采纳 B1–B4

---

## 0. Grok 审查意见落实表

| 编号 | 审查意见 | 本方案落实位置 |
| --- | --- | --- |
| A1 | 两个导入脚本未设密码时会打生产库；必须在脚本内硬拦截 | §2.3、§5.2、§5.3 |
| A2 | 评测变量不能写入项目 `.env`，否则 compose 会把应用容器切到评测库 | §2.4 |
| A3 | 团队 JSONL 必须按 `validate_leaf_record` 的完整契约导入；一次运行一份文档 | §2.5 |
| A4 | 只有 `valid='现行'` 进入关键词召回和金仓回查，标准答案必须核对 | §2.6、§3.4 |
| A5 | 内部召回 8 条、最终引用最多 5 条，不能混写；主指标只看 `citations` | §3.3 |
| A6 | 删除 `--base-url`；8000 端口进程默认连生产数据，不能用于评测 | §3.2 |
| B1 | `leaf_id` 与 baseline 重叠只告警，不退回 `dataset_id` | §2.7 |
| B2 | 检索准确率分母是实际返回条数；返回 0 条的题不进入分母，打印 `avg_returned` | §3.5、§4 |
| B3 | 删除“召回了但没被引用”的未命中分类 | §3.6 |
| B4 | 不改 `app/main.py` 管理接口默认集合；不另写运行说明 | §5、§7 |

---

## 一、现状与目标

### 1.1 现状

已核对当前源码与运行数据：

| 项 | 现状 |
| --- | --- |
| KingbaseES | `lng_kb` 中 `kb.kb_leaf` 105 条现行叶子，1 份文档 |
| Milvus | `clause_chunks` 105 条，字段只有 `leaf_id` 和 `vector(1024)` |
| 对齐键 | 两边通过 `leaf_id` 对齐 |
| 关键词路径 | `app/retrieval.py:43-90`，只过滤 `valid='现行'` |
| 向量路径 | `app/retrieval.py:182-209`，Milvus 召回后回查金仓 |
| 金仓回查 | `app/retrieval.py:92-96`，只过滤 `valid='现行'` |
| 内部召回上限 | `_RECALL_FLOOR = 8`（`app/query.py:22`） |
| 最终引用上限 | `MAX_CITATIONS = 5`（`app/query.py:17`） |
| 评测入口 | `answer_question()` 最终返回 `output.citations` |
| 导入脚本 | `scripts/load_kb_leaves.py` 会 TRUNCATE 三张主表；`scripts/load_milvus_vectors.py` 会先 drop collection |

关键调用链：

```text
answer_question(question, limit=5)
  bounded = min(5, MAX_CITATIONS) = 5
  recall  = max(5, _RECALL_FLOOR) = 8
  path_keyword -> search_keywords(limit=8)
  path_vector  -> search_vectors(limit=8)
  compose      -> answer_from_hits(limit=5)
  output.citations 最多 5 条
```

因此：**内部召回是 8，最终引用是 5。评测主指标只能看 `output.citations`，不能拿 `/v1/knowledge/search` 的 `limit=5` 结果冒充正式链路。**

### 1.2 目标

团队交付审核切片 JSONL 和问题 Excel 后：

1. 新数据独立入库，不污染现有 105 条；
2. 用真实检索流程逐题查询；
3. 取最终 `output.citations` 的 Top 5；
4. 与标准正确 `leaf_id` 精确比对；
5. 输出两项准确率、每题明细和未命中案例。

### 1.3 明确不做

- 不增加 `dataset_id` 字段，不改三张主表结构；
- 不重构 LangGraph 主图，不改四项问句处理；
- 不改 A2A 接口、任务状态机和 L1 功能；
- 不建设数据集管理平台、RLS、租户权限、评测后台；
- 不重写关键词/向量检索，不使用 LLM-as-a-Judge；
- 不修改生产库、不重建生产 `clause_chunks`；
- 不把本次评测扩成知识库管理功能。

---

## 二、最小化数据隔离方案

### 2.1 选择：环境级物理隔离

| 项 | 生产 | 评测 |
| --- | --- | --- |
| KingbaseES 数据库 | `lng_kb` | `lng_kb_eval` |
| Schema / 表 | `kb.*` | 同一套 `sql/kb_leaf.sql` |
| 叶子数据 | 现有 105 条 | 团队审核切片 N 条 |
| Milvus Collection | `clause_chunks` | `clause_chunks_eval` |
| 进程环境 | 默认值 | 独立进程设置评测变量 |

不在生产进程内切换，不修改生产表结构，不增加 `dataset_id`。评测进程通过：

```text
KINGBASE_DB=lng_kb_eval
MILVUS_COLLECTION=clause_chunks_eval
```

让三条链路同时指向评测数据：

1. **关键词 SQL**：`connect_kingbase()` 使用 `KINGBASE_DB`，只查 `lng_kb_eval`；
2. **向量召回**：`MILVUS_COLLECTION` 指向 `clause_chunks_eval`，只查团队向量；
3. **金仓原文回查**：`fetch_leaves()` 复用同一次评测库连接，不会回到 `lng_kb`。

这满足任务要求：新旧数据互不召回，关键词和向量都在召回阶段隔离，回查也有库级校验。

### 2.2 为什么不采用 `dataset_id`

`dataset_id` 方案需要改：

- `kb_document`、`kb_ingest_batch`、`kb_leaf` 三张表；
- `locator` 唯一约束；
- 关键词 SQL、`fetch_leaves`、`get_current_leaf`、摄入、脚本、A2A 可选透传；
- 自动迁移和回滚。

本次评测只需要“两套数据分开跑”，环境级隔离更小、更可靠。若未来要求生产同一进程同时服务两套数据，再单独设计 `dataset_id`，不要塞进本次 MVP。

### 2.3 导入脚本必须在脚本内硬拦截（A1）

**现状问题**：

- `scripts/load_kb_leaves.py` 只有在 `KINGBASE_PASSWORD` 非空时才走 `KINGBASE_DB`；未设置密码时，第 297 行和计数查询写死 `-d lng_kb`，并且会 TRUNCATE `kb.kb_document`、`kb.kb_ingest_batch`、`kb.kb_leaf`。
- `scripts/load_milvus_vectors.py` 的金仓核对回退同样写死 `-d lng_kb`，并且先 `drop_collection` 再插入。
- 评测脚本的启动检查发生在导入之后，挡不住导入脚本这一步。

**必须修改为**（在脚本 main 的最前面，任何 SQL / drop 之前）：

`scripts/load_kb_leaves.py`：

```python
target_db = os.getenv("KINGBASE_DB", "lng_kb").strip()
password = os.getenv("KINGBASE_PASSWORD", "").strip()

if not password:
    raise SystemExit("评测导入必须设置 KINGBASE_PASSWORD，禁止走 docker 回退路径")
if target_db in {"", "lng_kb"}:
    raise SystemExit("评测导入禁止指向生产库 lng_kb；请设置 KINGBASE_DB=lng_kb_eval")
```

同时把 docker 回退路径中的 `-d lng_kb` 改为目标库，避免以后绕过守卫时仍然打生产。

`scripts/load_milvus_vectors.py`：

```python
password = os.getenv("KINGBASE_PASSWORD", "").strip()
collection = MILVUS_COLLECTION

if not password:
    raise SystemExit("评测导入必须设置 KINGBASE_PASSWORD，禁止走 docker 回退路径")
if collection in {"", "clause_chunks"}:
    raise SystemExit("评测导入禁止写生产 Collection clause_chunks；请设置 MILVUS_COLLECTION=clause_chunks_eval")
```

守卫必须在 `_ensure_collection()`（内部会 `drop_collection`）之前执行。其 `_kingbase_text()` 的 docker 回退也改为目标库。

**不把安全寄托在操作说明上**：脚本本身拒绝生产目标，未设置密码直接退出。

### 2.4 评测变量不能写入项目 `.env`（A2）

`compose.yaml:10-18` 会通过 `env_file: .env` 注入应用容器，且 `KINGBASE_DB: ${KINGBASE_DB:-lng_kb}`。如果把 `KINGBASE_DB=lng_kb_eval` 写进 `.env`，正在运行的应用会连到评测库。

因此：

- **禁止**把 `KINGBASE_DB`、`MILVUS_COLLECTION` 写入项目 `.env`；
- 评测变量只放在**独立进程的临时环境**中；
- 不重启、不修改生产 app 容器；
- 每次评测使用新的 PowerShell / shell，命令结束后变量不影响其他进程。

示例：

```powershell
$env:KINGBASE_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
$env:KINGBASE_PASSWORD = "<从 kingbase 容器读取，不写入仓库>"
# 在同一个独立 shell 中执行导入和评测
```

### 2.5 JSONL / Manifest 契约（A3）

团队 JSONL 必须通过现有 `validate_leaf_record()`，不能按“至少四个字段”宽松导入。

#### 2.5.1 字段必须完全一致

`app/leaf_schema.py:15-39` 的 `LEAF_FIELDS`：

```text
leaf_id, doc_id, doc_name, title_name, locator, leaf_type,
question_types[], text, keywords[], obligation,
limit_name, limit_value, limit_unit, limit_condition,
work_type[], post[], equipment_type[], area[], hazard[], safety_topic[],
level, valid, ontology_refs
```

要求：

- JSONL 每行字段集合与 `LEAF_FIELDS` **完全一致**，不能多、不能少；
- `leaf_id` 必须匹配 `^kb-safety-2026-[0-9a-f]{12}$`；
- `valid` 只能是 `现行`、`废止`、`待确认`；
- `leaf_type`、`question_types`、`obligation`、限值四字段的完整性由现有校验器检查；
- `ontology_refs` 必须是 list。

#### 2.5.2 Manifest 契约

`manifest["source_pdf"]` 必须包含：

```text
doc_id, doc_name, level, valid, sha256, pages
```

#### 2.5.3 一次运行一份文档

`load_kb_leaves.py` 当前行为：

- 插入 `manifest.source_pdf` 对应的 1 行 `kb_document`；
- 插入 1 行 `kb_ingest_batch`；
- 插入全部叶子；
- 叶子的 `doc_id` 必须等于 `manifest.source_pdf.doc_id`，否则外键失败；
- 再跑一次会先清空评测库。

因此默认契约是：

```text
一份 manifest + 一批 JSONL = 一份文档
所有 record["doc_id"] == manifest["source_pdf"]["doc_id"]
```

**多文档不能靠连续执行两次解决**，因为第二次会清空第一次的数据。若团队数据确有多份文档，只在这个脚本里做最小扩展：

1. 从 JSONL 收集所有不同 `doc_id`；
2. `manifest["source_pdf"]` 对应主文档；
3. 其他文档在 `manifest["documents"]` 中提供同结构元数据；
4. 同一次事务中先插入所有 `kb_document` 行，再插入叶子；
5. `kb_ingest_batch` 可用 `source_pdf` 主文档写一条批次记录，`leaf_count` 为本批总叶子数；若需要按文档审计，再为每个文档写一条批次记录；
6. 缺少元数据时直接报错，不用占位 SHA/页数糊弄外键。

不新增独立导入系统，不改知识加工主流程。

### 2.6 `valid = '现行'` 是评测前提（A4）

关键词 SQL（`app/retrieval.py:80-82`）和 `fetch_leaves`（`app/retrieval.py:92-96`）都只查 `valid='现行'`。

因此：

- `废止`、`待确认` 的叶子即使导入评测库，也不会出现在任何 citations 中；
- 如果标准答案指向这类叶子，准确率会被误算成“未命中”；
- 开评前必须逐题检查标准答案对应的叶子 `valid`；
- 不是 `现行` 的，记录为 `ground_truth_not_current`，从有效问题分母中排除并单独列出，不静默算错。

### 2.7 `leaf_id` 重叠只告警（B1）

两个库物理分开，`leaf_id` 重叠不会把两边正文混在一起；重叠只是 ID 语义有歧义。

- 导入前扫描团队 `leaf_id` 与 baseline 105 条的交集；
- 有交集时**打印告警**，并在报告“数据说明”中记录；
- 不因重叠退回 `dataset_id` 方案；
- 跨库回查测试时，选一个**评测库中不存在**的 baseline `leaf_id`，调用 `fetch_leaves` / 单叶子接口，预期为空 / 404。

---

## 三、测试脚本设计

### 3.1 脚本与输入

新增独立脚本：

```text
scripts/run_retrieval_eval_mvp.py
```

输入：

| 参数 | 说明 |
| --- | --- |
| `--jsonl` | 团队审核切片 JSONL，用于标准答案映射和 `valid` 校验 |
| `--questions` | 问题 Excel，至少含 `question` 和 `correct_leaf_ids` 或 `correct_locators` |
| `--dataset-id` | 报告标签（如 `team_batch_v1`）；**不传给检索函数**，只用于报告和环境校验 |
| `--top-k` | 固定 5；其他值直接拒绝 |
| `--out` | 输出目录 |

`--dataset-id` 在本 MVP 中是标签，不是数据库过滤参数。脚本启动时仍检查：

```text
KINGBASE_DB != lng_kb
MILVUS_COLLECTION != clause_chunks
```

如果标签是 `baseline_v1`，脚本直接退出：本次 MVP 只评测隔离环境，避免误连生产。

Excel 建议列：

```text
question_id, question, correct_leaf_ids, correct_locators, doc_name, question_type, notes
```

`correct_leaf_ids` 与 `correct_locators` 至少填一个；多个值用 `;` 或 `,` 分隔。

### 3.2 只调用进程内真实流程（A6）

```python
result = answer_question(question, limit=5, conclude=None)
citations = result["output"]["citations"]
```

- **删除 `--base-url` 模式**；不调用 8000 端口；
- 8000 端口上的生产进程默认连 `lng_kb` + `clause_chunks`，没有评测环境变量，不能用于评测；
- 进程内调用保留问句解析、三路检索、`compose`、引用选择；
- `conclude=None` 不改变 citations，只跳过可选 LLM 收束；
- 不重新实现关键词/向量检索，不使用 LLM-as-a-Judge；
- 不修改 `app/retrieval.py`、`app/query.py`、`app/agent_graph.py`、`app/a2a/*`、`app/l1/*`。

### 3.3 召回 8 与引用 5 的口径（A5）

`answer_question(question, limit=5)` 的真实调用链：

```text
bounded = min(5, MAX_CITATIONS) = 5
recall  = max(bounded, _RECALL_FLOOR) = 8

path_keyword -> search_keywords(limit=8)
path_vector  -> search_vectors(limit=8)
compose      -> answer_from_hits(limit=5) -> citations 最多 5 条
```

因此：

- **不要**把 `query.py` 的召回上限改成 5；
- **不要**用 `POST /v1/knowledge/search` 的 `limit=5` 代表正式链路，它会把 5 原样传给 `search_keywords` / `search_vectors`，只召回 5 条；
- 主指标只看 `output.citations`；
- 返回不足 5 条按实际数量统计，不补齐。

### 3.4 结果提取与标准答案匹配

```python
returned = []
for item in citations:
    leaf_id = item.get("leaf_id")
    if leaf_id and leaf_id not in returned:
        returned.append(leaf_id)
returned = returned[:5]
```

- 同一 `leaf_id` 重复出现只计一次（任务要求）；
- 标准答案按 `leaf_id` 精确匹配；
- 一题允许多个正确 `leaf_id`；
- 标准答案无法映射到 JSONL 时，记录 `unmapped_ground_truth`，从有效问题分母排除并单独列出；
- 标准答案对应叶子 `valid != '现行'` 时，记录 `ground_truth_not_current`，同样排除并列出。

### 3.5 两项准确率

对每道有效题：

```text
correct_ids  = 标准答案 leaf_id 集合
returned_ids = 最终 citations 的 leaf_id 列表（去重后，最多 5）
hit_ids      = correct_ids ∩ returned_ids
question_hit = 1 if hit_ids 非空 else 0
```

汇总：

```text
问题准确率 = Σ question_hit / 有效问题数

检索准确率 = Σ |hit_ids| / Σ |returned_ids|
```

口径说明（B2）：

- 检索准确率分母是**实际返回条数**，不是固定的 5；
- 某题返回 0 条时，`question_hit = 0`，该题不进入检索准确率的分母；
- 若所有题都返回 0 条，检索准确率记为 `N/A`，报告中说明；
- 报告打印 `avg_returned = 实际返回总条数 / 有效问题数`；
- 诊断项 `recall = Σ|hit_ids| / Σ|correct_ids|` 可选输出，不作为本次两个核心指标。

### 3.6 未命中分类（B3）

`answer_question` 只返回最终 citations，不返回内部召回的 8 条候选，因此**无法可靠判断“召回了但没被引用”**。该分类删除。

`misses` 只保留可从现有返回值观察到的类别：

1. **最终引用未命中**：`citations` 非空，但不含正确切片；
2. **无引用**：`citations` 为空（可能是 `not_found` / `need_clarify` / `out_of_scope`）；
3. **问题分流**：`answer_status` 为 `out_of_scope` / `need_clarify` / `not_found`；
4. **标准答案数据问题**：`unmapped_ground_truth`、`ground_truth_not_current`。

### 3.7 脚本行为

- 只读评测库 / 评测 Collection，不写数据库；
- 不建 BM25 / 中文倒排侧表；实时问答不读这些表；
- 不生成或修改知识数据；
- 单次运行输出一个完整结果目录。

---

## 四、评测报告设计

每次运行自动生成：

```text
artifacts/eval/<run_id>/
  summary.json
  details.csv
  report.md
```

### 4.1 `summary.json`

至少包含：

```json
{
  "dataset_id": "team_batch_v1",
  "kingbase_db": "lng_kb_eval",
  "milvus_collection": "clause_chunks_eval",
  "total_questions": 0,
  "valid_questions": 0,
  "hit_questions": 0,
  "returned_total": 0,
  "correct_total": 0,
  "ground_truth_total": 0,
  "question_accuracy": 0.0,
  "retrieval_accuracy": 0.0,
  "avg_returned": 0.0,
  "avg_latency_ms": 0.0,
  "answer_status_distribution": {},
  "unmapped_ground_truth": [],
  "ground_truth_not_current": [],
  "started_at": "",
  "finished_at": ""
}
```

字段说明：

- `returned_total = Σ |returned_ids|`，实际返回的切片总数；
- `correct_total = Σ |hit_ids|`，实际返回中命中的正确切片数；
- `ground_truth_total = Σ |correct_ids|`，标准答案切片总数；
- 检索准确率 = `correct_total / returned_total`；`returned_total = 0` 时为 `N/A`。

### 4.2 `details.csv`

每题一行，至少包含：

```text
question_id, question, question_type, answer_status,
returned_count, returned_leaf_ids, correct_leaf_ids, hit_leaf_ids,
hit_positions, question_hit, latency_ms, top1, top2, top3, top4, top5, notes
```

- `returned_leaf_ids` / `correct_leaf_ids` / `hit_leaf_ids` 用 `;` 分隔；
- `hit_positions` 从 1 开始；
- `returned_count` 是去重后的实际条数。

### 4.3 `report.md`

包含：

1. 测试数据集名称和版本；
2. 测试问题数量、有效问题数量；
3. 命中问题数量；
4. 实际检索切片数量（`returned_total`）；
5. 正确切片数量（`correct_total`）；
6. 问题准确率；
7. 检索准确率，并注明分母是实际返回条数；
8. `avg_returned`；
9. 每道题的 Top 5 明细；
10. 未命中问题列表；
11. `unmapped_ground_truth` 与 `ground_truth_not_current` 列表；
12. 数据说明（`leaf_id` 重叠告警、环境变量、运行时间）。

报告不写“召回了但没被引用”的分类。

---

## 五、代码修改清单

| 文件 | 改动 | 必要性 |
| --- | --- | --- |
| `app/storage_mapping.py` | `MILVUS_COLLECTION = os.getenv("MILVUS_COLLECTION", "clause_chunks")` | 必需；评测 Collection 可切换 |
| `scripts/load_kb_leaves.py` | ① 未设 `KINGBASE_PASSWORD` 退出；② 目标库为 `lng_kb` 退出；③ docker 回退改目标库；④ 多文档时按 JSONL 补 `kb_document` 行 | 必需（A1/A3） |
| `scripts/load_milvus_vectors.py` | ① 未设密码退出；② Collection 为 `clause_chunks` 退出；③ 守卫在 `drop_collection` 之前；④ 回退改目标库 | 必需（A1） |
| `scripts/run_retrieval_eval_mvp.py` | 新增评测脚本：读 JSONL/Excel、调用 `answer_question`、算指标、写报告 | 必需 |
| `tests/test_retrieval_eval_metrics.py` | 指标与匹配规则单测 | 可选；不作为通过条件 |
| `docs/评测脚本/` | 本方案 | 必需 |

**明确不改**：

- `app/retrieval.py` 的检索算法和 SQL 结构；
- `app/query.py`（包括 `_RECALL_FLOOR=8`、`MAX_CITATIONS=5`）；
- `app/agent_graph.py` 的节点、边、并行关系；
- `app/a2a/*`、`app/l1/*`；
- `app/main.py` 的管理接口默认集合名（B4）；
- 现有 KingbaseES 表结构、105 条数据、`clause_chunks`；
- 项目 `.env`。

### 5.1 环境变量读取时序

`app/storage_mapping.py` 在 import 时读取 `MILVUS_COLLECTION`。评测脚本必须是独立进程，启动前设置环境变量；不要在已启动的生产进程内改。

### 5.2 `load_kb_leaves.py` 守卫伪代码

```python
def main():
    target_db = os.getenv("KINGBASE_DB", "lng_kb").strip()
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if not password:
        raise SystemExit("评测导入必须设置 KINGBASE_PASSWORD")
    if target_db in {"", "lng_kb"}:
        raise SystemExit("评测导入禁止指向 lng_kb")

    # 之后才读取 JSONL、manifest、执行 schema / TRUNCATE / INSERT
```

### 5.3 `load_milvus_vectors.py` 守卫伪代码

```python
def main():
    collection = MILVUS_COLLECTION
    password = os.getenv("KINGBASE_PASSWORD", "").strip()
    if not password:
        raise SystemExit("评测导入必须设置 KINGBASE_PASSWORD")
    if collection in {"", "clause_chunks"}:
        raise SystemExit("评测导入禁止写 clause_chunks")

    # 守卫通过后，才允许 _ensure_collection() 里的 drop_collection
```

---

## 六、测试与验收标准

### 6.1 隔离验收

| 编号 | 验收项 | 方法 | 预期 |
| --- | --- | --- | --- |
| I1 | 生产 105 条未变 | 评测前后 `lng_kb` 计数、`leaf_id` 集合、叶子指纹 | 完全一致 |
| I2 | 评测库只含团队数据 | `lng_kb_eval` 计数 = N | 通过 |
| I3 | 评测 Collection 只含团队向量 | `clause_chunks_eval` rowCount = N，ID 集合与评测库一致 | 通过 |
| I4 | 跨库回查失败 | 选一个评测库中不存在的 baseline `leaf_id`，在评测环境回查 | 空 / 404 |
| I5 | 默认生产行为不变 | 不设置评测变量启动生产查询 | 仍查 `lng_kb` + `clause_chunks` |
| I6 | 导入脚本硬拦截 | 不设密码 / 目标为 `lng_kb` / 目标为 `clause_chunks` 分别执行 | 脚本在 TRUNCATE / drop 之前退出 |
| I7 | `.env` 未被修改 | 检查项目 `.env` 不含评测变量 | 通过 |

### 6.2 评测功能验收

| 编号 | 验收项 | 预期 |
| --- | --- | --- |
| E1 | JSONL 契约 | 字段、`leaf_id` 格式、`valid`、manifest 均通过现有校验 |
| E2 | 标准答案 `valid` | 非现行答案被列入 `ground_truth_not_current`，不静默算错 |
| E3 | 固定 `limit=5` | 最终 citations ≤5；内部召回仍为 8 |
| E4 | 问题准确率 | 与手工抽查一致 |
| E5 | 检索准确率 | 分母为实际返回条数；0 返回题不进入分母 |
| E6 | 明细与未命中 | `details.csv`、`misses`、`unmapped`、`not_current` 完整 |
| E7 | 可重复运行 | 同一数据同一环境下指标稳定；不修改生产 |
| E8 | L1 / A2A 回归 | 现有测试与默认环境行为不变 |

### 6.3 回归命令

```bash
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
```

如实现指标单测：

```bash
uv run python -m unittest tests.test_retrieval_eval_metrics
```

---

## 七、Gate 实施顺序

| 阶段 | 内容 | 产出 |
| --- | --- | --- |
| G1.0 | 确认团队 JSONL 契约、manifest、Excel 列、标准答案 `leaf_id` 与 `valid` | 数据契约确认 |
| G1.1 | 给两个导入脚本加生产守卫；`MILVUS_COLLECTION` 支持环境变量 | 最小代码改动 |
| G1.2 | 创建 `lng_kb_eval` 与 `clause_chunks_eval`，导入团队数据，跑隔离验收 | 评测环境 |
| G1.3 | 实现 `scripts/run_retrieval_eval_mvp.py`（仅进程内 `answer_question`） | 评测脚本 |
| G1.4 | 跑全量问题，生成 `summary.json` / `details.csv` / `report.md` | 评测报告 |
| G1.5 | 人工抽查命中与未命中，确认指标口径 | 报告评审 |

**交付物**：

1. 本方案；
2. 评测环境准备记录（库名、Collection、计数、ID 集合）；
3. 评测脚本；
4. 评测报告（两项准确率、每题 Top 5、未命中、数据问题）；
5. 生产未变更证明（105 条计数、指纹、`clause_chunks` 105 条）。

**回滚**：删除 `lng_kb_eval` 数据库和 `clause_chunks_eval` Collection 即可；生产库和生产 Collection 不迁移、不重建。

---

## 八、方案总结

- **隔离**：`lng_kb_eval` + `clause_chunks_eval`，环境级物理隔离；不加 `dataset_id`，不改表结构。
- **导入**：JSONL 按现有 `validate_leaf_record` 完整契约；一次运行一份文档；多文档只在 loader 内补 `kb_document` 行。
- **安全**：两个导入脚本在 TRUNCATE / drop 之前硬拦截生产库、生产集合和未设密码；评测变量不进 `.env`。
- **评测**：只在独立进程内调用 `answer_question(question, limit=5, conclude=None)`；内部召回 8、最终引用 5；主指标只看 `output.citations`。
- **报告**：`summary.json`、`details.csv`、`report.md`；保留每题明细和未命中；检索准确率分母为实际返回条数。
- **边界**：不改检索算法、不改 LangGraph / A2A / L1，不建设数据集管理平台。
