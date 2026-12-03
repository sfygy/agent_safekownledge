# Gate 1（精简版）：评测数据集隔离与检索准确率 MVP 方案

- **文档日期**：2026-12-03
- **状态**：方案待审查；不修改业务代码，不写入现有 KingbaseES / Milvus 基线数据
- **目标**：用团队交付的审核切片和问题集，跑真实检索流程，输出 Top 5 检索准确率报告
- **前提**：现有 105 条数据保持 `baseline_v1` 原样；团队数据 `team_batch_v1` 只进入独立评测环境

> 说明：上一版 `dataset_id` 方案覆盖三张主表、唯一约束、全部读写路径和 A2A 透传，对本次“评测 MVP”过重。本方案改为**环境级隔离**：生产基线与评测数据使用不同的 KingbaseES 数据库和不同的 Milvus Collection，不改现有表结构、不改检索算法、不改 LangGraph / A2A / L1 业务逻辑。

---

## 0. 结论

| 决策项 | 结论 |
| --- | --- |
| 隔离方式 | **环境级物理隔离**：`lng_kb_eval` 数据库 + `clause_chunks_eval` Collection |
| 是否增加 `dataset_id` | **不增加**；MVP 不需要同一进程同时服务两套数据 |
| 现有 105 条 | 完全不动；生产库 `lng_kb` 与 `clause_chunks` 不迁移、不重建 |
| 团队数据 | 只写入评测库 / 评测 Collection |
| 评测入口 | 真实流程 `answer_question(question, limit=5)`，取最终 `output.citations` |
| 固定 Top 5 | 请求固定 `limit=5`；实际返回不足 5 条时按实际记录，不补齐 |
| 核心指标 | 问题准确率、检索准确率 |
| 代码改动 | 约 1 处环境变量支持 + 1 个评测脚本 + 少量安全守卫；不改检索主链路 |
| 回滚 | 删除评测库 / 评测 Collection 即可；生产不受影响 |

**一句话**：把评测数据放进另一个数据库和另一个向量 Collection，用真实代码跑评测；不把 `dataset_id` 铺进整个业务链路。

---

## 1. 评测目标与口径

### 1.1 输入

团队交付：

1. 审核通过的切片 JSONL（字段与现有 `leaf_schema.LEAF_FIELDS` 对齐，至少包含 `leaf_id`、`doc_name`、`locator`、`text`）。
2. 问题测试 Excel，每题对应一条或多条正确切片。

建议 Excel 至少包含以下列（列名可兼容别名）：

| 列 | 必填 | 说明 |
| --- | --- | --- |
| `question_id` | 否 | 为空时用行号生成 |
| `question` | 是 | 测试问句 |
| `correct_leaf_ids` | 二选一 | 正确切片的 `leaf_id`，多个用 `;` 或 `,` 分隔 |
| `correct_locators` | 二选一 | 正确切片的 `locator`，配合 `doc_name` 使用 |
| `doc_name` | 否 | 使用 `correct_locators` 时建议填写 |
| `question_type` | 否 | 仅用于分组统计，不参与判定 |
| `notes` | 否 | 备注 |

判定键优先级：

1. `leaf_id` 精确匹配；
2. `(doc_name, locator)` 精确匹配；
3. 归一化后的 `text` 精确匹配（仅作兜底，不做模糊匹配）。

无法映射到 JSONL 的标准答案，单独记录为 `unmapped_ground_truth`，不静默计入命中。

### 1.2 Top 5 定义

使用当前真实问答流程：

```python
result = answer_question(question, limit=5, conclude=None)
citations = result["output"]["citations"]  # 已按当前流程排序，最多 5 条
top5 = [item["leaf_id"] for item in citations]
```

说明：

- `limit=5` 与现有最终引用上限一致（`app/query.py` 的 `MAX_CITATIONS = 5`）。
- `conclude=None` 只跳过可选 LLM 收束句，不跳过检索；评测不依赖外部 LLM。
- 当前流程可能因题型、条件、引用规则返回少于 5 条；按实际返回记录，不人为补齐。
- 评测主口径是“最终返回的 Top 5 引用切片”。如果还想看召回阶段的原始 top-k，可另外调用 `/v1/knowledge/search` 记录诊断，不作为主指标。

### 1.3 指标

对每道题：

```text
correct_ids  = 标准答案切片集合
returned_ids = 最终 citations 的 leaf_id 列表（按返回顺序）
hit_ids      = correct_ids ∩ returned_ids
question_hit = 1 if hit_ids 非空 else 0
```

汇总：

```text
问题准确率 = Σ question_hit / 有效问题数
检索准确率 = Σ |hit_ids| / Σ |returned_ids|
```

补充口径：

- “有效问题”指标准答案能映射到评测 JSONL 的问题；无法映射的题单独列出并排除出分母。
- 某题返回 0 条时：`question_hit = 0`，分母 `|returned_ids| = 0`；若全部题都返回 0，检索准确率记为 `N/A`，报告中说明。
- 同时记录 `正确切片召回数 / 标准答案总数`（recall）作为诊断，不作为本次两个核心指标。
- 每道题保留：Top 5 顺序、命中位置、未命中项、`answer_status`、耗时、问句解析结果。

---

## 2. 隔离方案

### 2.1 方案选择

| 方案 | 做法 | 优点 | 缺点 | 适用 |
| --- | --- | --- | --- | --- |
| **A. 环境级隔离（推荐）** | 独立 KingbaseES 数据库 + 独立 Milvus Collection | 生产零改动；隔离最硬；无需改检索 SQL / 图 / A2A | 不能同一进程同时查两套数据 | 本次评测 MVP |
| B. `dataset_id` 行级隔离 | 三张主表加列，所有 SQL / filter 加条件 | 同一进程可切数据集 | 改动面大；迁移、唯一约束、脚本、A2A 都要动 | 生产多数据集 |
| C. 只换 Milvus Collection | 关键词仍查同一 KingbaseES | 向量隔离 | 关键词路径仍会召回 baseline，隔离不完整 | 不采用 |

**选择 A。** 本次目标是“用团队数据跑准确率”，不是“生产同时服务多知识库”。环境级隔离能用最小代码获得最可靠的隔离。

### 2.2 环境布局

| 项 | 生产基线 | 评测环境 |
| --- | --- | --- |
| KingbaseES 数据库 | `lng_kb` | `lng_kb_eval` |
| Schema | `kb` | `kb`（同一套建表 SQL） |
| 叶子数据 | 现有 105 条 | 团队审核切片 N 条 |
| Milvus 实例 | `127.0.0.1:19530` | 同一实例，或独立实例 |
| Milvus Collection | `clause_chunks` | `clause_chunks_eval` |
| 进程环境变量 | 默认值 | `KINGBASE_DB=lng_kb_eval`、`MILVUS_COLLECTION=clause_chunks_eval` |

评测进程启动时设置环境变量，代码通过现有配置读取：

- `app/retrieval.py:connect_kingbase()` 已使用 `KINGBASE_DB`；
- `app/storage_mapping.py` 的 `MILVUS_COLLECTION` 改为环境变量优先；
- `MILVUS_URI` / `MILVUS_TOKEN` 已可配置；
- `KINGBASE_HOST/PORT/USER/PASSWORD` 已可配置。

### 2.3 为什么这是“真正的隔离”

- 关键词 SQL 只连 `lng_kb_eval`，看不到 `lng_kb` 的 105 条；
- 向量检索只查 `clause_chunks_eval`，看不到 baseline 向量；
- 金仓回查和 Milvus 召回使用同一个评测库 / Collection，不存在跨库回查；
- 生产库和 baseline Collection 完全不参与评测，误操作风险最低；
- 不需要在最终引用阶段“筛掉”别的数据集，因为存储层就没有别的数据集。

### 2.4 跨数据集 `leaf_id` 规则

环境级隔离下，评测库不应保存 baseline 的叶子。仍增加一道导入前检查：

```text
team_leaf_ids ∩ baseline_leaf_ids = ∅
```

- 如果团队切片的 `leaf_id` 与 baseline 105 条任意一条相同，导入前直接失败；
- 不要自动改 ID 后继续，先确认团队数据的 `doc_id + locator` 是否与 baseline 重复；
- 只要两边 ID 不相交，用 baseline 的 `leaf_id` 在评测库回查就必然为空，满足“跨数据集回查失败”。

如果团队数据确实需要复用 baseline 的 ID，本方案不适用，应改用 `dataset_id` 方案；本次 MVP 不建议。

---

## 3. 数据准备

### 3.1 创建评测数据库

```sql
-- 用 KingbaseES 管理账号执行；若 lng_kb_eval 已存在则跳过
CREATE DATABASE lng_kb_eval;
```

建表直接复用现有 `sql/kb_leaf.sql`。`load_kb_leaves.py` 会在目标库执行 `CREATE SCHEMA IF NOT EXISTS kb` 和建表语句。

### 3.2 加载团队切片

```powershell
# 1) 指向评测库
$env:KINGBASE_DB = "lng_kb_eval"
$env:KINGBASE_PASSWORD = "<从 kingbase 容器读取，不要写入仓库>"

# 2) 加载 JSONL（会清空“评测库”的三张表，不会碰 lng_kb）
uv run python scripts/load_kb_leaves.py `
  --jsonl artifacts/team_batch_v1/leaves.jsonl `
  --manifest artifacts/team_batch_v1/leaf_manifest.json
```

注意：

- `load_kb_leaves.py` 的 psycopg 路径使用 `KINGBASE_DB`；如果没有设置 `KINGBASE_PASSWORD`，脚本会走 docker 回退路径，而回退路径当前硬编码 `-d lng_kb`（`scripts/load_kb_leaves.py:297`）。**评测导入必须设置 `KINGBASE_PASSWORD`，或先修正回退路径的数据库名**。
- 脚本会 `TRUNCATE` 目标库的 `kb.kb_leaf` / `kb.kb_ingest_batch` / `kb.kb_document`。目标库是 `lng_kb_eval` 时安全；必须在执行前打印并确认 `KINGBASE_DB`，禁止在 `lng_kb` 上执行。

### 3.3 加载评测向量

```powershell
$env:MILVUS_COLLECTION = "clause_chunks_eval"
$env:MILVUS_URI = "http://127.0.0.1:19530"   # 如用独立实例则改端口
$env:BGE_MODEL_PATH = "C:/Users/<user>/.cache/huggingface/hub/models--BAAI--bge-m3"

uv run python scripts/load_milvus_vectors.py `
  --jsonl artifacts/team_batch_v1/leaves.jsonl
```

`load_milvus_vectors.py` 当前会 drop 后重建 collection。把 `MILVUS_COLLECTION` 指向 `clause_chunks_eval` 后，只会重建评测 Collection，不影响 `clause_chunks`。

### 3.4 加载后校验

```sql
-- 评测库：应等于团队切片数 N
SELECT count(*) FROM kb.kb_leaf;
SELECT count(*) FROM kb.kb_leaf WHERE valid = '现行';

-- 生产库：应仍为 105，且指纹不变
SELECT count(*) FROM kb.kb_leaf;
```

Milvus：

```text
GET /v2/vectordb/collections/describe -> clause_chunks_eval, rowCount = N
GET /v2/vectordb/collections/describe -> clause_chunks, rowCount = 105（生产不变）
```

### 3.5 基线保护检查

评测运行脚本开始前检查：

1. `KINGBASE_DB` 不能是 `lng_kb`；
2. `MILVUS_COLLECTION` 不能是 `clause_chunks`；
3. 评测库 `kb.kb_leaf` 的 `leaf_id` 与 baseline 105 条无交集；
4. 评测 Collection 的 `leaf_id` 集合与评测库一致。

任何一项不通过，脚本直接退出，不开始评测。

---

## 4. 评测执行

### 4.1 真实流程

新增 `scripts/run_retrieval_eval_mvp.py`，按以下流程执行：

```text
读取 JSONL -> 构建 leaf_id / (doc_name, locator) / text 映射
读取 Excel -> 解析问题与标准答案
逐题：
  result = answer_question(question, limit=5, conclude=None)
  citations = result["output"]["citations"]
  top5 = [leaf_id, ...]
  匹配标准答案 -> question_hit / hit_ids
  记录明细
汇总两个指标 -> 输出 JSON + Markdown + 明细 JSONL
```

关键点：

- 直接在评测进程内调用 `answer_question`，使用真实 `understand_question`、关键词检索、向量检索、`compose`、引用选择流程；
- 不启动 A2A，不改 L1，不经过大脑；
- 每题记录原始 `speech`、`answer_status`、`paths_used`、`citations`（含 `leaf_id`、`locator`、`doc_name`、`quote`）；
- 可选 `--base-url` 模式改为调用 `POST /v1/knowledge/query`，用于端到端 HTTP 验证；两种模式使用同一套指标计算。

### 4.2 指标计算

```python
returned = [c["leaf_id"] for c in citations][:5]
correct = ground_truth_ids
hit = [leaf_id for leaf_id in returned if leaf_id in correct]
question_hit = 1 if hit else 0

question_accuracy = sum(question_hit) / len(valid_questions)
retrieval_accuracy = sum(len(hit) for each) / sum(len(returned) for each)
```

同时输出：

| 指标 | 说明 |
| --- | --- |
| `question_accuracy` | 至少命中一条正确切片的问题占比 |
| `retrieval_accuracy` | 返回切片中正确切片的占比（micro precision） |
| `recall` | 命中标准答案数 / 标准答案总数（诊断） |
| `avg_returned` | 平均实际返回条数（观察是否经常不足 5） |
| `avg_latency_ms` | 单题耗时 |
| `answer_status_distribution` | `answered / not_found / conflict / out_of_scope / need_clarify` 分布 |
| `miss_count` | 未命中问题数 |

### 4.3 输出文件

建议目录：

```text
artifacts/eval/<run_id>/
  report.json          # 汇总指标 + 环境信息 + 数据版本
  report.md            # 人类可读报告
  details.jsonl        # 每题明细
  misses.md            # 未命中案例，按题型/原因分组
```

`details.jsonl` 每题至少包含：

```json
{
  "question_id": "q-001",
  "question": "泄漏后怎么处置？",
  "answer_status": "answered",
  "correct_leaf_ids": ["kb-safety-2026-..."],
  "returned_leaf_ids": ["kb-safety-2026-...", "..."],
  "hit_leaf_ids": ["kb-safety-2026-..."],
  "hit_positions": [1],
  "question_hit": 1,
  "returned_count": 3,
  "latency_ms": 123,
  "citations": [{"leaf_id": "...", "locator": "...", "doc_name": "..."}],
  "speech": "..."
}
```

### 4.4 未命中分析

`misses.md` 至少分四类：

1. **没有检索到**：Top 5 无标准答案，且 `citations` 非空；
2. **被引用规则过滤**：检索命中但 `compose` / `select_citations` 未引用；
3. **问题解析分流**：`need_clarify` / `out_of_scope` / `not_found`；
4. **标准答案映射失败**：Excel 与 JSONL 对不上。

这样可以区分“检索不准”和“答案组装/解析过滤”，避免把流程问题误判为检索问题。

---

## 5. 最小代码改动

| 文件 | 改动 | 必要性 |
| --- | --- | --- |
| `app/storage_mapping.py` | `MILVUS_COLLECTION = os.getenv("MILVUS_COLLECTION", "clause_chunks")` | 必需；让评测用独立 Collection |
| `app/main.py` | `MilvusSearchRequest.collection` 默认值改用 `MILVUS_COLLECTION` | 可选；管理接口一致性 |
| `scripts/load_kb_leaves.py` | docker 回退路径的 `-d lng_kb` 改为目标库；增加“目标库为 lng_kb 时报错”守卫 | 推荐；防止误清生产 |
| `scripts/load_milvus_vectors.py` | 目标 Collection 为 `clause_chunks` 时报错或要求显式 `--allow-baseline` | 推荐；防止误删生产 Collection |
| `scripts/run_retrieval_eval_mvp.py` | 新增评测脚本：读 JSONL/Excel、跑 `answer_question`、算指标、写报告 | 必需 |
| `tests/test_retrieval_eval_metrics.py` | 新增指标计算与匹配规则单测 | 推荐 |
| `docs/评测脚本/` | 本方案 + 运行说明 | 必需 |

**不改**：

- `app/retrieval.py` 的检索算法与 SQL 结构；
- `app/query.py` 的合并、引用选择、冲突判定；
- `app/agent_graph.py` 的节点、边、并行关系；
- `app/a2a/*` 与 `app/l1/*`；
- 现有 KingbaseES 表结构与 105 条数据；
- 现有 `clause_chunks` Collection。

### 5.1 环境变量读取时序

`app/storage_mapping.py` 在 import 时读取 `MILVUS_COLLECTION`。因此：

- 评测进程必须在启动前设置环境变量，不能先 import 再改；
- 推荐用独立进程运行评测脚本，脚本开头检查环境变量并打印；
- 不要在生产 API 进程里动态切换 Collection。

### 5.2 备选：完全不改代码

如果审查要求“零代码改动”，可以：

- 使用独立 KingbaseES 数据库：`KINGBASE_DB` 已是环境变量；
- 使用**独立 Milvus 实例**（不同端口），让评测实例里仍然叫 `clause_chunks`；`MILVUS_URI` 已是环境变量。

这样不需要改 `storage_mapping.py`，但需要多启动一套 Milvus（etcd/minio 或 standalone）。本方案推荐“同一 Milvus + 独立 Collection”，因为只多一个环境变量；若运维不接受改代码，再选独立实例。

---

## 6. 验收测试

### 6.1 隔离验收

| 编号 | 验收项 | 方法 | 预期 |
| --- | --- | --- | --- |
| I1 | 生产 baseline 未被修改 | 对比迁移前后 `lng_kb` 的 105 条计数、`leaf_id` 集合、叶子指纹 | 完全一致 |
| I2 | 评测库只含团队数据 | `lng_kb_eval` 计数 = N；`leaf_id` 与 baseline 无交集 | 通过 |
| I3 | 评测 Collection 只含团队向量 | `clause_chunks_eval` rowCount = N；ID 集合与评测库一致 | 通过 |
| I4 | 跨数据集回查失败 | 用 baseline 的 `leaf_id` 在评测环境调 `fetch_leaves` / 单叶子接口 | 空 / 404 |
| I5 | 默认生产不受影响 | 不设置评测环境变量启动生产，查询 baseline | 仍为原 105 条行为 |
| I6 | 评测进程不会误连生产 | 评测脚本启动守卫 | `KINGBASE_DB=lng_kb` 或 `MILVUS_COLLECTION=clause_chunks` 时直接退出 |

### 6.2 评测功能验收

| 编号 | 验收项 | 预期 |
| --- | --- | --- |
| E1 | 读取团队 JSONL + Excel | 题目数、标准答案映射数正确 |
| E2 | 每题固定请求 `limit=5` | 返回 citations ≤5，明细记录实际条数 |
| E3 | 问题准确率计算 | 与手工抽查一致 |
| E4 | 检索准确率计算 | 分子/分母与明细可复核 |
| E5 | 未命中案例 | `misses.md` 包含题目、Top 5、标准答案、原因分类 |
| E6 | 可重复运行 | 同一数据同一环境下指标稳定；不修改生产 |
| E7 | L1 回归 | 现有 `test_l1_*` 与全量 `unittest discover` 不因本次改动失败 |

### 6.3 回归命令

```bash
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
```

评测脚本自身单测：

```bash
uv run python -m unittest tests.test_retrieval_eval_metrics
```

---

## 7. 迁移与回滚

### 7.1 迁移

本方案**不迁移生产数据**：

- `lng_kb` 与 `clause_chunks` 保持原样；
- 评测库 `lng_kb_eval` 新建；
- 评测 Collection `clause_chunks_eval` 新建。

“迁移”实际是评测数据准备：

1. 创建 `lng_kb_eval`；
2. 用 `sql/kb_leaf.sql` 建表；
3. 导入团队 JSONL；
4. 生成并写入 `clause_chunks_eval`；
5. 校验 ID 集合、计数、跨库无交集。

### 7.2 回滚

| 场景 | 动作 |
| --- | --- |
| 评测数据有问题 | 删除 `lng_kb_eval` 数据库，删除 `clause_chunks_eval` Collection；生产不受影响 |
| 环境变量误配 | 停止评测进程，恢复 `KINGBASE_DB` / `MILVUS_COLLECTION` 默认值；生产进程未重启则不受影响 |
| 评测脚本改动有问题 | 回退脚本提交；不影响业务代码 |
| 误在 `lng_kb` 上执行 loader | 立即停止，使用生产备份恢复；这是脚本守卫要防的场景 |

### 7.3 生产保护

- 评测脚本启动前检查数据库名和 Collection 名；
- `load_kb_leaves.py` / `load_milvus_vectors.py` 增加“目标为生产时拒绝执行”的守卫；
- 所有评测命令在独立 shell / 独立进程中执行，不污染生产 API 进程环境。

---

## 8. 风险与待确认

1. **Top 5 口径**：本方案按“最终 citations”评测；如果评审要求“原始检索 top 5（未经过引用选择）”，需要新增评测专用合并函数或接口。当前不做，先确认口径。
2. **Excel 字段**：团队 Excel 的实际列名和标准答案形式未定；需要先对齐 `correct_leaf_ids` / `correct_locators` 模板。
3. **标准答案映射**：如果 Excel 只给自然语言答案、没有 `leaf_id` / `locator`，需要人工映射或补充字段；否则会产生 `unmapped_ground_truth`。
4. **`leaf_id` 冲突**：团队数据必须与 baseline 105 条无交集；冲突时先修数据，不自动改 ID。
5. **`MILVUS_COLLECTION` 环境变量**：代码在 import 时读取；评测必须用独立进程，不能在生产进程内切换。
6. **loader 回退路径**：`scripts/load_kb_leaves.py` 和 `scripts/load_milvus_vectors.py` 的 docker 回退路径硬编码 `lng_kb`；评测导入要么设置 `KINGBASE_PASSWORD` 走 psycopg，要么先修正回退路径。
7. **同一进程多数据集**：如果后续要求生产同时服务 baseline 和团队数据，本方案不满足，需要回到 `dataset_id` 行级隔离；那是另一个阶段。
8. **评测数据规模**：如果团队切片达到数万条，独立 Collection 仍可用；需观察 Milvus 索引构建时间和评测耗时。
9. **LLM 收束**：评测固定 `conclude=None`，避免外部 LLM 不稳定影响指标；这不改变检索流程。

---

## 9. 实施顺序

| 阶段 | 内容 | 产出 |
| --- | --- | --- |
| P0 | 确认 Excel 字段、Top 5 口径、团队 `leaf_id` 与 baseline 无交集 | 数据契约确认 |
| P1 | 创建 `lng_kb_eval` + `clause_chunks_eval`，导入团队数据 | 评测环境 |
| P2 | 增加 `MILVUS_COLLECTION` 环境变量支持与 loader 守卫 | 最小代码改动 |
| P3 | 实现 `scripts/run_retrieval_eval_mvp.py` 与指标单测 | 评测脚本 |
| P4 | 跑全量问题，生成 `report.json` / `report.md` / `details.jsonl` / `misses.md` | 评测报告 |
| P5 | 人工抽查命中/未命中，确认指标口径 | 报告评审 |

### 交付物

1. 本方案；
2. 评测环境准备记录（数据库、Collection、计数、ID 集合）；
3. 评测脚本与单测；
4. 评测报告（两个核心指标 + 每题明细 + 未命中案例）；
5. 生产基线未变更证明（105 条计数、指纹、Collection 105 条）。

---

## 10. 与上一版方案的区别

| 项 | 上一版 | 本版 |
| --- | --- | --- |
| 隔离键 | `dataset_id` 列 + Milvus 标量字段 | 独立数据库 + 独立 Collection |
| 生产表结构 | 三张表加列、改唯一约束 | 不改 |
| 检索代码 | 所有 SQL/filter 加 dataset_id | 不改检索算法与 SQL 结构 |
| A2A | 可选加字段 | 不改 |
| 数据迁移 | 生产库迁移 + 回滚 | 生产零迁移 |
| 适用场景 | 生产多数据集 | 评测 MVP |
| 风险 | 漏加过滤、约束变更、脚本兼容 | 环境变量误配、数据导入误连生产 |

---

## 11. 最终建议

**本次评测采用“独立数据库 + 独立 Milvus Collection”的环境级隔离。** 它满足：

- 真实检索流程不变；
- 现有 105 条数据零改动；
- 不引入 `dataset_id` 的跨表迁移；
- 评测数据与生产数据物理分离；
- 代码改动仅限一个环境变量和评测脚本。

如果后续业务要求“生产进程内同时服务 baseline 与团队数据”，再单独设计 `dataset_id` 方案；不要把它塞进本次评测 MVP。
