# Gate 1：数据集隔离方案

- **文档日期**：2026-12-03
- **依据**：`docs/评测脚本/gate1_数据集隔离实施任务.md`
- **状态**：方案待审查；**不执行数据库写入，不修改业务代码**
- **目标数据集**：`baseline_v1`（现有 105 条）、`team_batch_v1`（团队后续交付）

---

## 0. 方案结论

| 决策项 | 结论 |
| --- | --- |
| 隔离方式 | **行级逻辑隔离**：KingbaseES `dataset_id` 列 + Milvus `dataset_id` 标量字段 |
| 默认数据集 | `baseline_v1`；所有未指定数据集的旧调用保持原行为 |
| Milvus 方案 | **标量字段过滤**，不采用独立 Collection；过滤在 `search` 阶段下推 |
| `leaf_id` | 保留现有 105 条原始 `leaf_id` 与正文；全局主键不变 |
| `locator` | 从全局唯一改为 **`(dataset_id, locator)` 唯一** |
| 隔离生效点 | 关键词 SQL、Milvus 向量召回、金仓原文回查、摄入写入；`compose` 只做第二道校验 |
| 排序算法 | 不改变关键词打分、向量相似度、引用排序、冲突判定 |
| LangGraph | 不改变节点、边、并行关系；只增加 `dataset_id` 状态与配置透传 |
| A2A / L1 | L1 不改；A2A 阶段 1 不改逻辑，后续只增加可选 `dataset_id` 字段，默认 `baseline_v1` |
| 数据迁移 | 先加列并回填 `baseline_v1`，再改唯一约束；Milvus 原地加字段或一次性重建；全程可回滚 |

**一句话**：用 `dataset_id` 把“召回范围”切小，而不是在最终引用阶段把别的数据集结果筛掉。最终阶段的 `compose` 校验只是纵深防御，不是隔离的主机制。

---

## 1. 现状与约束

### 1.1 Gate 0 已确认的事实

- KingbaseES `kb.kb_leaf`：105 条现行叶子，1 份文档；`leaf_id` 全局主键，`locator` 全局唯一；没有 `dataset_id`。
- Milvus `clause_chunks`：105 条，字段只有 `leaf_id`（VarChar 64，主键）和 `vector`（FloatVector 1024，COSINE）；`enableDynamicField=false`。
- 检索路径：
  - 路径 2：`app/retrieval.py:43-90` 关键词 SQL，只过滤 `valid='现行'`；
  - 路径 3：`app/retrieval.py:182-209` Milvus top-k，再用 `fetch_leaves` 回查 `app/retrieval.py:92-96`；
  - 路径 1：空本体适配器，不产生引用；
  - 汇总：`app/agent_graph.py:215-249`、`app/query.py:316-332`、`app/query.py:636-678`。

### 1.2 本方案的硬约束

来自任务书：

1. 隔离必须在检索前置生效，不能只在最终引用阶段过滤。
2. 覆盖关键词 SQL、Milvus 召回、金仓回查、`compose` 汇总、数据导入。
3. 现有 105 条数据保留原始 `leaf_id` 和正文，不得丢失或覆盖。
4. 统一检索入口增加 `dataset_id`，默认 `baseline_v1`。
5. 不改变关键词、向量和结果排序算法。
6. 不重构 LangGraph 主图。
7. 不修改 A2A 和 L1 业务逻辑。
8. 评估 Milvus 独立 Collection 与标量字段过滤，选最小且可靠的方案。
9. `scripts/load_kb_leaves.py` 会清空全库，禁止直接用它导入新批次。
10. 所有数据库变更先有迁移和回滚方案。

### 1.3 非目标

本阶段不做：

- chunk 级切分与 `chunk_id`；
- 多租户强安全隔离（RLS、独立数据库实例、独立只读账号）；
- 路径 1 的真实本体接入；
- 关键词分层模式（BM25 / ZhTextRank）上线；
- 引用排序、冲突判定、答案生成逻辑的调整；
- 数据物理搬迁（除非 Milvus 无法原地加字段，见 3.4）。

---

## 2. 目标架构

### 2.1 请求链路

```text
HTTP / A2A / 内部调用
  │  dataset_id（缺省 baseline_v1）
  ▼
answer_question(dataset_id)
  │
  ├─ LangGraph state / configurable: dataset_id
  │
  ├─ path_keyword
  │    └─ search_keywords(query, limit, dataset_id)
  │         └─ SQL: WHERE valid='现行' AND dataset_id = :dataset_id
  │
  ├─ path_vector
  │    └─ search_vectors(query, limit, dataset_id)
  │         ├─ Milvus search(filter="dataset_id == :dataset_id")
  │         └─ fetch_leaves(ids, dataset_id)
  │              └─ SQL: WHERE valid='现行' AND dataset_id = :dataset_id AND leaf_id = ANY(...)
  │
  └─ compose
       ├─ 再次校验每个 hit 的 dataset_id
       ├─ filter_vector_hits / merge_hits / select_citations
       └─ citations（只含当前数据集）
```

### 2.2 写入链路

```text
审核通过的 JSONL + dataset_id
  │
  ├─ plan_ingest：检查 leaf_id 是否已被其他数据集占用
  ├─ kb.kb_leaf.dataset_id = 目标数据集
  ├─ kb.kb_document.dataset_id = 目标数据集
  ├─ kb.kb_ingest_batch.dataset_id = 目标数据集
  └─ Milvus upsert: {leaf_id, vector, dataset_id}
```

### 2.3 数据集语义

- 一个叶子只属于一个数据集。
- `leaf_id` 全局唯一，不随数据集变化；现有 105 条 ID 不动。
- 同一份文档如果要在两个数据集各存一份，必须使用不同的 `doc_id`/`leaf_id`，不能共用一行。
- `dataset_id` 建议格式：`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`，例如 `baseline_v1`、`team_batch_v1`。
- `dataset_id` 不接受空串、引号、反斜杠、空格；这是 Milvus 表达式安全的前提。

---

## 3. Milvus 方案选型

### 3.1 两种方案对比

| 维度 | 方案 A：标量字段过滤（推荐） | 方案 B：独立 Collection |
| --- | --- | --- |
| 数据组织 | 一个 `clause_chunks`，每行带 `dataset_id` | 每个数据集一个 collection，如 `clause_chunks__team_batch_v1` |
| 隔离位置 | `search(filter=...)`，召回前过滤 | 直接切换 collection，天然隔离 |
| 现有 105 条 | 加字段并回填 `baseline_v1` | 保留原 collection，或新建 `baseline_v1` 后迁移 |
| 代码改动 | 改 schema、搜索 filter、写入字段 | 需要 collection 名映射、搜索/写入/管理/脚本全部按数据集选 collection |
| 运维 | 一个 collection，统一索引 | 多 collection，多套索引与监控 |
| 误查风险 | 依赖每条搜索都带 filter | collection 选错会查空或报错，边界更硬 |
| 扩展性 | 单 collection 数据量增长后需考虑分区/分片 | 天然按数据集拆分 |
| 最小性 | **较高** | 较低 |
| 可靠性 | 过滤下推 + 回查二次校验 + 测试可控 | 最高，但复杂度也最高 |

### 3.2 选择

**选择方案 A：标量字段 `dataset_id` + `search(filter=...)`。**

理由：

1. 当前只有 105 条 baseline，团队批次规模也不会让单 collection 成为瓶颈；
2. `clause_chunks` 集合名在 `app/storage_mapping.py:49` 是常量，独立 Collection 需要把 collection 选择逻辑扩散到 `search_vectors`、`ingest`、`load_milvus_vectors`、`milvus_admin` 等多个入口，改动面更大；
3. Milvus 的 `filter` 在 top-k 之前生效，满足“检索前置隔离”；
4. 一个 collection 保持现有 COSINE 索引、监控、备份方式不变；
5. 通过“filter 下推 + 金仓回查二次过滤 + compose 校验 + 自动化测试”可以把误查风险压到可接受范围。

**保留方案 B 作为回退**：如果审查要求“硬隔离优先于最小改动”，则改用独立 Collection。届时的实现方式是：

```python
def collection_for(dataset_id: str) -> str:
    return "clause_chunks" if dataset_id == "baseline_v1" else f"clause_chunks__{dataset_id}"
```

并在 `search_vectors`、`load_milvus_vectors`、`ingest`、`milvus_admin` 统一走这个函数。该回退方案不改变检索算法，但会增加 collection 生命周期管理。

### 3.3 目标 Schema

```text
collection: clause_chunks
fields:
  leaf_id     VarChar(64)   primary key, autoId=false
  vector      FloatVector   dim=1024
  dataset_id  VarChar(64)   nullable=false, default_value="baseline_v1"
index:
  vector      AUTOINDEX / COSINE
  dataset_id  INVERTED（可选；小数据量可先不加）
enableDynamicField: false
```

检索：

```python
safe_dataset = validate_dataset_id(dataset_id)
hits = client.search(
    collection_name="clause_chunks",
    data=[vector],
    limit=limit,
    filter=f'dataset_id == "{safe_dataset}"',
    output_fields=["leaf_id"],
)
```

注意：

- `dataset_id` 虽然来自服务端参数，仍必须走白名单校验后再拼 Milvus 表达式；
- `output_fields` 仍只需要 `leaf_id`，正文继续回查金仓；
- 不在 Milvus 保存正文、引用文本或 `dataset_id` 之外的业务字段，保持“Milvus 不作为原文出处”的现有原则。

### 3.4 现有 Collection 的迁移

优先尝试原地加字段：

```python
client.add_collection_field(
    collection_name="clause_chunks",
    field_name="dataset_id",
    data_type=DataType.VARCHAR,
    max_length=64,
    nullable=False,
    default_value="baseline_v1",
)
```

需在审查环境确认当前 Milvus 3.0.2 / pymilvus 版本支持该调用及 `default_value`。若支持，现有 105 行会自动得到 `baseline_v1`，不需要重新编码。

若不支持，使用一次性重建：

1. 从旧 `clause_chunks` 导出 `leaf_id` 和 `vector`（105 × 1024，数据量很小）；
2. 创建临时 collection `clause_chunks_new`，schema 增加 `dataset_id`；
3. 写入 `{leaf_id, vector, dataset_id: "baseline_v1"}`；
4. 校验 105 条、ID 集合一致、抽样搜索分数一致；
5. 在维护窗口内切换 collection 名，或删除旧 collection 后重建；
6. 保留旧 collection 的导出文件作为回滚快照。

不建议使用 partition key：它要求查询必带分区键，且当前数据量不需要额外分区复杂度。

---

## 4. KingbaseES 修改方案

### 4.1 表结构变更

```sql
-- 1. 文档表：记录数据集归属
ALTER TABLE kb.kb_document
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';

-- 2. 批次表：便于按数据集审计和删除
ALTER TABLE kb.kb_ingest_batch
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';

-- 3. 叶子表：隔离键
ALTER TABLE kb.kb_leaf
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';

-- 4. locator 从全局唯一改为数据集内唯一
ALTER TABLE kb.kb_leaf
    DROP CONSTRAINT IF EXISTS kb_leaf_locator_key;
ALTER TABLE kb.kb_leaf
    DROP CONSTRAINT IF EXISTS kb_leaf_dataset_locator_key;
ALTER TABLE kb.kb_leaf
    ADD CONSTRAINT kb_leaf_dataset_locator_key UNIQUE (dataset_id, locator);

-- 5. 常用检索索引
CREATE INDEX IF NOT EXISTS idx_kb_leaf_dataset_valid
    ON kb.kb_leaf (dataset_id, valid);
```

保留：

- `leaf_id` 全局主键不变；
- `doc_id` 全局主键不变；
- `kb_leaf.doc_id` 外键不变；
- 现有 105 条 `leaf_id`、`text`、`doc_name`、`locator` 不变。

### 4.2 视图与只读账号

`kb.v_kb_leaf_overview` 增加 `dataset_id`：

```sql
CREATE OR REPLACE VIEW kb.v_kb_leaf_overview AS
SELECT
    leaf_id,
    doc_id,
    doc_name,
    title_name,
    locator,
    leaf_type,
    valid,
    level,
    text,
    dataset_id
FROM kb.kb_leaf;
```

`sql/kb_readonly.sql` 仍然是实例级 `SELECT`，本阶段不改。若后续要求只读账号也不能跨数据集，再增加数据集级视图或 RLS；这属于 P2，不影响 Gate 1 验收。

### 4.3 查询条件变更

| 函数 | 旧条件 | 新条件 |
| --- | --- | --- |
| `search_keywords` | `WHERE valid = '现行'` | `WHERE valid = '现行' AND dataset_id = %(dataset_id)s` |
| `fetch_leaves` | `WHERE valid = '现行' AND leaf_id = ANY(...)` | 追加 `AND dataset_id = %(dataset_id)s` |
| `get_current_leaf` | `WHERE leaf_id = %s AND valid = '现行'` | 追加 `AND dataset_id = %(dataset_id)s` |
| 分层关键词 `LAYER1_PREDICATE` | `leaf.valid = %(valid)s` | 追加 `AND leaf.dataset_id = %(dataset_id)s` |
| BM25 统计/倒排 | 通过 `JOIN kb.kb_leaf` 过滤 | 追加 `leaf.dataset_id` 后，统计也只覆盖目标数据集 |
| 单叶子 API | 按 `leaf_id` 直查 | 增加 `dataset_id` 查询参数，默认 `baseline_v1` |

### 4.4 数据唯一性与 ID 规则

- `leaf_id` 仍全局唯一。新批次导入前必须做冲突检查：
  ```sql
  SELECT leaf_id, dataset_id
  FROM kb.kb_leaf
  WHERE leaf_id = ANY(%(ids)s);
  ```
  只要返回行中存在 `dataset_id != team_batch_v1`，导入直接失败，不做覆盖。
- `locator` 允许不同数据集重复；同一数据集内仍唯一。
- `doc_id` 仍全局唯一。团队批次必须使用与 baseline 不同的 `doc_id`；如果团队批次与 baseline 是同一份文档的不同版本，应使用新的 `doc_id`（现有 `_stable_leaf_id` 会把 `doc_id + locator` 变成新 ID）。
- 如果团队批次的文件中 `leaf_id` 不符合 `^kb-safety-2026-[0-9a-f]{12}$`，需要在导入前决定：
  - 推荐：按现有生成规则重新生成，保持格式一致；
  - 或放宽 `leaf_schema.py:66` 的正则并增加全局唯一校验。该决定在实施前确认。

---

## 5. 数据迁移方案

### 5.1 迁移前快照

1. KingbaseES 逻辑备份：
   ```bash
   # 使用 KingbaseES 对应版本的逻辑备份工具（sys_dump / pg_dump），
   # 或在 kingbase 容器内用 ksql 导出 kb schema；不要只在开发机上假设工具名。
   sys_dump -h 127.0.0.1 -p 54321 -U system -d lng_kb -n kb -f kb_before_gate1.sql
   ```
   若无 `sys_dump`，使用容器内 KingbaseES 自带的备份工具，或按表导出 `kb.kb_leaf` / `kb.kb_document` / `kb.kb_ingest_batch`。
2. 叶子指纹：
   ```sql
   SELECT md5(string_agg(leaf_id || ':' || md5(text), ',' ORDER BY leaf_id))
   FROM kb.kb_leaf
   WHERE valid = '现行';
   ```
   记录迁移前值；迁移后同一条 SQL 必须一致。
3. Milvus：
   - 记录 collection 名、rowCount=105、字段定义、索引参数；
   - 导出 `leaf_id` 与 `vector` 到本地快照（若走重建路径）；
   - 记录一次基准搜索的 top-k `leaf_id` 与距离，迁移后抽样对比。

### 5.2 迁移步骤

| 步骤 | 操作 | 校验 |
| --- | --- | --- |
| M1 | 执行 4.1 的 KingbaseES DDL | `\d+ kb.kb_leaf` 出现 `dataset_id`；105 行全为 `baseline_v1` |
| M2 | 校验 `locator` 唯一约束已变为 `(dataset_id, locator)` | `\d kb.kb_leaf` |
| M3 | 更新视图，增加 `dataset_id` | `SELECT * FROM kb.v_kb_leaf_overview LIMIT 1` |
| M4 | Milvus 加字段或重建 collection，回填 `baseline_v1` | rowCount=105；`dataset_id` 全为 `baseline_v1`；ID 集合一致 |
| M5 | 部署带默认 `baseline_v1` 的代码 | 旧接口不传 `dataset_id` 时行为不变 |
| M6 | 跑 105 条 baseline 回归与 L1 回归 | 引用集合、`paths_used`、答案与迁移前一致 |
| M7 | 导入 `team_batch_v1` | baseline 计数仍 105；team 计数等于批次数；两边 ID 无交集 |
| M8 | 跑隔离验收 | 见第 8 节 |

### 5.3 迁移 SQL 执行顺序

1. `ALTER TABLE ... ADD COLUMN`（三张表）；
2. `DROP CONSTRAINT kb_leaf_locator_key`；
3. `ADD CONSTRAINT kb_leaf_dataset_locator_key UNIQUE (dataset_id, locator)`；
4. `CREATE INDEX idx_kb_leaf_dataset_valid`；
5. `CREATE OR REPLACE VIEW`；
6. 提交事务（DDL 在 KingbaseES 中可事务化；若版本限制，则逐条执行并记录）。

迁移脚本建议单独放在 `sql/migrations/`，不直接改 `sql/kb_leaf.sql` 的历史语义；同时更新 `sql/kb_leaf.sql` 的 `CREATE TABLE` 定义，保证全新环境一次建对。

### 5.4 回滚方案

| 层级 | 回滚动作 |
| --- | --- |
| 代码 | 回退到迁移前提交；旧代码不读 `dataset_id`，仍可读 baseline 数据 |
| KingbaseES | 保留 `dataset_id` 列不影响旧代码；如需彻底回滚，先删除 `team_batch_v1` 数据，再恢复 `kb_leaf_locator_key` 全局唯一约束；最稳妥是从 `kb_before_gate1.sql` 恢复 |
| Milvus | 若原地加字段：删除/忽略字段即可；若重建：从导出快照恢复旧 collection，或切回旧 collection 名 |
| 数据 | 删除团队数据：`DELETE FROM kb.kb_leaf WHERE dataset_id='team_batch_v1'`，并删除同数据集的 batch/document；Milvus 按 `dataset_id` 删除对应实体 |

回滚顺序：先停用团队数据集入口 → 再回滚代码 → 最后回滚存储。不要先删列/删 collection，避免无法定位问题。

---

## 6. 代码修改清单

> 以下为方案，不在本阶段实施。所有函数改动都保持默认参数 `dataset_id="baseline_v1"`，确保旧调用不变。

### 6.1 常量与校验

**`app/storage_mapping.py`**

```python
DEFAULT_DATASET_ID = "baseline_v1"
MILVUS_DATASET_FIELD = "dataset_id"
DATASET_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

def validate_dataset_id(value: str | None) -> str:
    dataset = (value or DEFAULT_DATASET_ID).strip()
    if not DATASET_ID_PATTERN.fullmatch(dataset):
        raise ValueError("invalid dataset_id")
    return dataset
```

`baseline_v1` 是默认值；`team_batch_v1` 由调用方显式传入。

### 6.2 检索层

**`app/retrieval.py`**

| 函数/常量 | 改动 |
| --- | --- |
| `LEAF_COLUMNS` | 增加 `"dataset_id"`，让命中行携带归属，供 `compose` 二次校验 |
| `_KEYWORD_SQL` | 在 `WHERE valid = '现行'` 后追加 `AND dataset_id = %(dataset_id)s` |
| `_BY_IDS_SQL` | 追加 `AND dataset_id = %(dataset_id)s` |
| `_CURRENT_LEAF_SQL` | 追加 `AND dataset_id = %(dataset_id)s` |
| `search_keywords` | 增加 `dataset_id: str = DEFAULT_DATASET_ID`；参数传 SQL |
| `fetch_leaves` | 增加 `dataset_id`；返回仍只含当前数据集的行 |
| `get_current_leaf` | 增加 `dataset_id`；跨数据集按不存在处理 |
| `search_vectors` | 增加 `dataset_id`；Milvus `filter`；`fetch_leaves` 再带一次 `dataset_id` |
| `search_leaves` | 增加 `dataset_id`，透传给两条路径 |

伪代码：

```python
def search_vectors(query: str, limit: int = 5, dataset_id: str = DEFAULT_DATASET_ID) -> list[dict]:
    dataset = validate_dataset_id(dataset_id)
    vector = _embedder().encode([query.strip()])[0]
    hits = _milvus().search(
        collection_name=MILVUS_COLLECTION,
        data=[vector],
        limit=limit,
        filter=f'{MILVUS_DATASET_FIELD} == "{dataset}"',
        output_fields=[MILVUS_PRIMARY_KEY],
    )
    ...
    rows = fetch_leaves(ids, dataset_id=dataset)  # 第二道校验
    ...
```

### 6.3 图与问答层

**`app/agent_graph.py`**

- `AnswerState` 增加 `dataset_id: str`。
- `path_keyword` / `path_vector` 从 `configurable` 读取 `dataset_id`，传给搜索函数。
- `compose` 用 `dataset_id` 过滤 `keyword_hits`、`vector_hits`、`eligible`。
- 不新增节点，不改边，不改并行汇合关系。

伪代码：

```python
def path_keyword(state, config):
    dataset = validate_dataset_id(_configurable(config).get("dataset_id"))
    hits = search(state["query"], limit=_recall_limit(state), dataset_id=dataset)
    return {"keyword_hits": list(hits), "keyword_error": False}

def compose(state, config):
    dataset = validate_dataset_id(_configurable(config).get("dataset_id"))
    keyword_hits = [h for h in state.get("keyword_hits") or [] if _in_dataset(h, dataset)]
    vector_hits = [h for h in state.get("vector_hits") or [] if _in_dataset(h, dataset)]
    eligible = filter_vector_hits(intent.question_type, keyword_hits, vector_hits)
    ...
    allowed = {h["leaf_id"] for h in keyword_hits + eligible}
```

`_in_dataset` 的兼容规则：

```python
def _in_dataset(hit: dict, dataset: str) -> bool:
    value = hit.get("dataset_id")
    return value is None or value == dataset
```

说明：生产环境 `LEAF_COLUMNS` 已包含 `dataset_id`，跨数据集行会被拒绝；`None` 只用于测试桩或旧调用，不代表生产路径。

**`app/query.py`**

- `answer_question(..., dataset_id: str = DEFAULT_DATASET_ID)`。
- `_invoke_graph` 增加 `dataset_id`，写入初始 state 和 `config["configurable"]`。
- `_answer_compound` 增加 `dataset_id`，每个子问调用 `_invoke_graph` 时透传。
- `answer_from_hits` / `merge_hits` / `select_citations` 不改算法；它们只接收已过滤的 hits。
- `out_of_scope` / `not_found` / `clarify` 不需要数据集。

### 6.4 HTTP 与 A2A

**`app/main.py`**

| 接口 | 改动 |
| --- | --- |
| `KnowledgeSearchRequest` | 增加 `dataset_id: str = DEFAULT_DATASET_ID` |
| `KnowledgeQueryRequest` | 增加 `dataset_id: str = DEFAULT_DATASET_ID` |
| `GET /v1/kb/leaves/{leaf_id}` | 增加查询参数 `dataset_id`，默认 `baseline_v1` |
| `POST /v1/knowledge/search` | 传入 `search_leaves(..., dataset_id=...)` |
| `POST /v1/knowledge/query` | 传入 `answer_question(..., dataset_id=...)` |
| `POST /v1/kb/ingest` | `IngestRequest` 增加 `dataset_id`，默认 `baseline_v1` |

**`app/agent_invoke.py`**

- 阶段 1：不改 `StepInput`，A2A 默认 `baseline_v1`，满足“不过度改 A2A”。
- 阶段 2（可选）：`StepInput` 增加 `dataset_id: str = "baseline_v1"`，`invoke_agent` 调用 `answer_question(..., dataset_id=step.dataset_id)`。这不改变任务状态、进度、SSE、存储逻辑，只增加一个可选入参。
- 如果团队批次评测需要走 `scripts/run_retrieval_testset.py`（它调用 A2A worker 入口），则阶段 2 是必要的；否则 Gate 1 可先用 `/v1/knowledge/query` 验收。

**`app/a2a/adapter.py`**

- 若启用阶段 2：`_answer` 把 `step.dataset_id` 传给 `answer_question`；自定义 `answer` 回调的测试桩需要接受该参数。
- 不改 `_adapt_result`、`TaskState`、artifact 结构、L1 reporter。

**`app/milvus_admin.py`**

- `search_collection(..., dataset_id)`：增加 filter。
- `sample_collection(..., dataset_id)`：增加 filter。
- `list_collections` 保持全局元数据视图；返回内容不含正文，风险低。

### 6.5 摄入与脚本

**`app/ingest.py`**

| 位置 | 改动 |
| --- | --- |
| `ingest_reviewed(..., dataset_id=DEFAULT_DATASET_ID)` | 新增参数 |
| `plan_ingest(..., dataset_id=DEFAULT_DATASET_ID)` | 现有行带 `dataset_id`；若同一 `leaf_id` 属于其他数据集，抛错 |
| 查询现有行 | `SELECT LEAF_FIELDS, dataset_id FROM kb.kb_leaf WHERE leaf_id = ANY(...)` |
| `_upsert_sql` | 插入列增加 `dataset_id`；`ON CONFLICT` 更新业务列但不改 `dataset_id` |
| `_leaf_row` | 追加 `dataset_id` 值 |
| `kb_document` upsert | 增加 `dataset_id`；若 `doc_id` 已属于其他数据集，拒绝 |
| `kb_ingest_batch` insert | 增加 `dataset_id` |
| Milvus upsert | 每条记录带 `dataset_id` |
| 返回统计 | 保留 `leaf_count` 总计数，新增 `dataset_leaf_count` 便于验收 |

**`scripts/load_kb_leaves.py`**

当前行为（`scripts/load_kb_leaves.py:165-187`）：`TRUNCATE kb.kb_leaf, kb.kb_ingest_batch, kb.kb_document`，会清空全库。禁止直接用于团队批次。

改造建议：

1. 增加 `--dataset`，默认 `baseline_v1`；
2. 默认只删除指定数据集：
   ```sql
   DELETE FROM kb.kb_leaf WHERE dataset_id = %(dataset)s;
   DELETE FROM kb.kb_ingest_batch WHERE dataset_id = %(dataset)s;
   DELETE FROM kb.kb_document WHERE dataset_id = %(dataset)s;
   ```
3. 只有显式 `--reset-all` 才允许 `TRUNCATE`，并在执行前打印警告；
4. insert 的列追加 `dataset_id`，值取参数；
5. `_document_sql`、`_batch_sql` 也写入 `dataset_id`；
6. 团队批次命令示例：
   ```bash
   uv run python scripts/load_kb_leaves.py \
     --jsonl artifacts/team_batch_v1/leaves.jsonl \
     --manifest artifacts/team_batch_v1/leaf_manifest.json \
     --dataset team_batch_v1
   ```
7. 如果审查更倾向“不动原脚本”，则新增 `scripts/load_dataset_leaves.py`，复用读取/校验函数，只实现数据集内删除与插入；原脚本保持不变。推荐前者，因为脚本已有 schema/校验逻辑，避免复制。

**`scripts/load_milvus_vectors.py`**

当前行为（`scripts/load_milvus_vectors.py:53-61`）：drop 后重建 `clause_chunks`，会清空所有向量。

改造建议：

1. 增加 `--dataset`，默认 `baseline_v1`；
2. 增加 `--recreate`，仅用于 schema 迁移；默认使用 `upsert`，不 drop；
3. schema 增加 `dataset_id`；
4. insert/upsert 每条带 `dataset_id`；
5. `_kingbase_text(leaf_id)` 增加 `dataset_id` 条件，防止取到其他数据集同 ID 文本；
6. 团队批次命令示例：
   ```bash
   uv run python scripts/load_milvus_vectors.py \
     --jsonl artifacts/team_batch_v1/leaves.jsonl \
     --dataset team_batch_v1
   ```
7. 如果 collection 已存在但没有 `dataset_id` 字段，脚本应明确报错并提示先执行迁移，不能静默按旧 schema 写入。

**`scripts/grant_kb_reader.py`、`sql/dbeaver_leaf_queries.sql`、`docs/DBeaver查看指南.md`**

- 按 `locator` 查询的示例增加 `dataset_id` 条件，避免团队数据入库后 `fetchone()` 返回多条。
- 这是文档/脚本适配，不是业务逻辑变更。

### 6.6 分层关键词模式（P2）

`app/keyword_modes/pipeline.py:49-62` 的 `LAYER1_PREDICATE` 增加：

```sql
AND leaf.dataset_id = %(dataset_id)s
```

`StructuredFilter` 增加 `dataset_id` 字段；`resolve_filter` 默认 `baseline_v1`；`LayeredKeywordSearch.search` 透传。

这样 `BM25_STATS_SQL`、`BM25_POSTING_SQL`、`_EXACT_SQL`、`_LOAD_SQL` 都会因为 `JOIN kb.kb_leaf` 或直接查询而只统计目标数据集。侧表本身不必加 `dataset_id`，因为 `leaf_id` 全局唯一且最终都回到 `kb.kb_leaf` 过滤。

当前实时问答不读这些表（`app/agent_graph.py:159-174`），所以此项不影响 Gate 1 验收，但方案里必须一并覆盖，避免后续启用时重新出现跨库统计。

### 6.7 测试适配

- `tests/test_agent_graph.py` 中的 `keyword_search(_query, limit)` / `vector_search(_query, limit)` 测试桩需要接受 `dataset_id`，或改为 `**kwargs`。
- `tests/test_query.py` 的 `leaf()` 测试数据没有 `dataset_id`，`_in_dataset` 的 `None` 兼容规则保证现有测试通过；新增跨数据集测试会显式带 `dataset_id`。
- `tests/test_leaf_lookup.py` 按 `locator` 查 baseline 的 SQL 增加 `dataset_id='baseline_v1'`。
- `tests/test_ingest.py` 的 `plan_ingest` 调用默认数据集，现有用例不变；新增冲突用例。
- `tests/test_milvus_admin.py` 的 FakeMilvus 需要接受/记录 `filter` 参数。

---

## 7. 数据导入方案

### 7.1 baseline_v1

- **不需要重新导入**。迁移只加列并回填 `baseline_v1`，现有 105 条 `leaf_id`、`text` 保持不变。
- 如果必须重跑基线导入，使用数据集内替换模式，并先确认：
  - `--dataset baseline_v1`；
  - 不传 `--reset-all`；
  - 导入前后叶子指纹一致。

### 7.2 team_batch_v1

推荐使用 `ingest_reviewed` 路径，而不是直接跑全库 loader：

```python
ingest_reviewed(
    leaves_path=Path("artifacts/team_batch_v1/leaves.jsonl"),
    review_path=Path("artifacts/team_batch_v1/leaf_review.xlsx"),
    manifest_path=Path("artifacts/team_batch_v1/leaf_manifest.json"),
    dataset_id="team_batch_v1",
)
```

或使用改造后的 `load_kb_leaves.py --dataset team_batch_v1`。

导入前检查：

1. `leaf_id` 与 baseline 是否冲突；
2. `doc_id` 是否与 baseline 冲突；
3. 团队批次内部 `leaf_id` 是否唯一；
4. 团队批次内部 `(dataset_id, locator)` 是否唯一；
5. `leaf_id` 格式是否符合 `leaf_schema.py:66`；
6. `manifest` 中的 `doc_id` 是否已存在于 baseline。

导入后检查：

```sql
SELECT dataset_id, count(*) FROM kb.kb_leaf GROUP BY dataset_id ORDER BY dataset_id;
-- baseline_v1 | 105
-- team_batch_v1 | N
```

Milvus：

```text
query(filter='dataset_id == "baseline_v1"') -> 105
query(filter='dataset_id == "team_batch_v1"') -> N
```

### 7.3 禁止事项

- **禁止**直接运行未改造的 `scripts/load_kb_leaves.py` 导入团队批次；它会 `TRUNCATE` 全部三张表。
- **禁止**直接运行未改造的 `scripts/load_milvus_vectors.py` 导入团队批次；它会 drop `clause_chunks`。
- **禁止**在 `plan_ingest` 中让团队批次覆盖 baseline 的同一 `leaf_id`；冲突必须报错。
- **禁止**用 `locator` 唯一查询而不带 `dataset_id`；团队数据入库后可能返回多行。

---

## 8. 测试用例

### 8.1 验收矩阵

| 编号 | 验收项 | 测试方式 | 预期 |
| --- | --- | --- | --- |
| A1 | baseline 只检索自身 | 真实 Kingbase/Milvus，baseline 专属问题 | 返回 `leaf_id` 全部属于 `baseline_v1` |
| A2 | team 只检索自身 | 真实库，team 专属问题 | 返回 `leaf_id` 全部属于 `team_batch_v1` |
| A3 | 跨数据集 leaf_id 回查失败 | 用 team 的 `leaf_id` 以 `dataset_id=baseline_v1` 调 `fetch_leaves` / 单叶子 API | 返回空 / 404 |
| A4 | 未指定数据集默认 baseline | 不传 `dataset_id` 调 `search_keywords`、`answer_question`、HTTP 接口 | SQL/filter 使用 `baseline_v1`，结果与迁移前一致 |
| A5 | L1 回归通过 | 现有 `test_l1_*` + 全量 `unittest discover` | 无新增失败；终态、进度、artifact 不变 |
| A6 | 关键词 SQL 前置过滤 | 检查 SQL 参数或 fake connection | `dataset_id` 出现在 WHERE，且由参数绑定 |
| A7 | 向量召回前置过滤 | FakeMilvus 捕获 `filter` | `filter` 精确为 `dataset_id == "..."` |
| A8 | 向量回查二次过滤 | Fake Milvus 返回跨库 `leaf_id`，`fetch_leaves` 为空 | 该 hit 被丢弃 |
| A9 | compose 纵深校验 | 直接给 `compose` 注入跨数据集 hit | 跨库 hit 不进入 `citations` |
| A10 | 非法 dataset_id | 传 `baseline_v1"; drop`、空串、超长值 | 400/ValueError，不拼接 Milvus 表达式 |
| A11 | 摄入冲突 | 用 team 的 dataset 导入已有 baseline `leaf_id` | 报错，baseline 行不变 |
| A12 | 复合问句隔离 | team 数据集下的复合问题 | 所有子问 citations 都属于 team |
| A13 | 管理接口隔离 | `/v1/admin/milvus/search` 带 `dataset_id` | 只返回该数据集 `leaf_id` |

### 8.2 新增测试文件建议

- `tests/test_dataset_isolation.py`
  - `test_keyword_sql_binds_dataset`
  - `test_fetch_leaves_filters_dataset`
  - `test_vector_search_passes_dataset_filter`
  - `test_vector_hit_from_other_dataset_is_dropped`
  - `test_compose_drops_other_dataset_hits`
  - `test_default_dataset_is_baseline_v1`
  - `test_invalid_dataset_id_rejected`
- `tests/test_ingest.py`
  - `test_ingest_rejects_leaf_id_owned_by_other_dataset`
  - `test_ingest_defaults_to_baseline_v1`
- `tests/test_leaf_lookup.py`
  - `test_cross_dataset_leaf_lookup_is_not_found`
  - `test_default_dataset_leaf_lookup_still_works`
- `tests/test_agent_graph.py`
  - `test_search_receives_dataset_id`
  - `test_custom_search_without_dataset_still_supported`（如果保留 `_in_dataset` 兼容）
- `tests/test_milvus_admin.py`
  - `test_search_collection_applies_dataset_filter`

### 8.3 真实环境验收脚本

新增 `scripts/verify_gate1_dataset_isolation.py`（只读，需审查通过后再写）：

1. 断言 `baseline_v1` 计数 105，`team_batch_v1` 计数为预期 N；
2. 用 baseline 专属词查询关键词路径，断言所有 `leaf_id` 的 `dataset_id='baseline_v1'`；
3. 用 team 专属词查询，断言所有 `leaf_id` 的 `dataset_id='team_batch_v1'`；
4. 用 team 的 `leaf_id` 以 baseline 调 `fetch_leaves`，断言空；
5. 用 Milvus 查询两种 filter，断言计数互不交叉；
6. 调 `/v1/knowledge/query` 不传 `dataset_id`，断言与迁移前基线报告一致；
7. 跑 `tests.test_l1_*` 定向回归。

### 8.4 回归命令

```bash
uv run python -m unittest discover -s tests -p "test_*.py"
uv run pytest tests/test_load_kb_sql.py -q
uv run python -m unittest tests.test_l1_path tests.test_l1_regressions tests.test_l1_a2a_stream tests.test_l1_compound_order tests.test_l1_gate_d1 tests.test_l1_gate_d2_sse_http tests.test_l1_gate_d4_stream_cancel
```

---

## 9. 实施顺序与工作量

### 9.1 P0：隔离主链路（必须先做）

1. 常量与 `dataset_id` 校验；
2. KingbaseES 迁移 SQL；
3. Milvus 加字段/重建；
4. `app/retrieval.py` 四个读函数加数据集条件；
5. `app/agent_graph.py` / `app/query.py` 透传；
6. `app/ingest.py` 写入归属与冲突检查；
7. 单元测试 + 真实库隔离验收。

### 9.2 P1：入口与脚本

1. `app/main.py` 请求模型与接口；
2. `scripts/load_kb_leaves.py` 数据集内替换 + `--reset-all` 保护；
3. `scripts/load_milvus_vectors.py` 数据集参数 + 禁止误 drop；
4. `app/milvus_admin.py` 过滤；
5. A2A 可选 `dataset_id`（仅在团队评测需要走 A2A 时）。

### 9.3 P2：加固与文档

1. `app/keyword_modes/pipeline.py` 的 `LAYER1_PREDICATE`；
2. 只读账号/视图/RLS（如需要）；
3. DBeaver 示例与部署文档更新；
4. 性能观察（数据集过滤后的索引使用）。

### 9.4 审查门禁

进入实施前需要确认：

- [ ] Milvus 3.0.2 是否支持 `add_collection_field` + `default_value`；
- [ ] `team_batch_v1` 的 `leaf_id` / `doc_id` 是否与 baseline 全局唯一；
- [ ] 团队批次是否允许与 baseline 出现相同 `locator`（本方案允许，按数据集唯一）；
- [ ] 团队评测是否需要走 A2A（决定是否加 `StepInput.dataset_id`）；
- [ ] 是否接受 `dataset_id` 应用级逻辑隔离，还是要求独立 Collection / RLS；
- [ ] 迁移窗口与备份责任人。

---

## 10. 风险与应对

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| Milvus 不支持原地加字段 | 需要重建 collection | 预先导出 105 条向量；维护窗口重建；保留快照 |
| 忘记给某条检索加 filter | 跨数据集召回 | 统一走 `search_keywords`/`search_vectors`；`fetch_leaves` 二次过滤；`compose` 校验；隔离测试覆盖 |
| `leaf_id` 冲突 | 团队数据覆盖 baseline | 导入前全局唯一检查；冲突直接失败 |
| `locator` 全局唯一约束未改 | 团队数据无法写入相同条款号 | 迁移时改为 `(dataset_id, locator)` |
| 测试桩签名不兼容 | 回归失败 | 测试桩加 `dataset_id`/`**kwargs`；`_in_dataset` 对缺失字段兼容 |
| 按 `locator` 的旧查询返回多行 | 脚本/DBeaver 取错行 | 所有按 `locator` 的查询加 `dataset_id` |
| BM25 统计跨数据集 | 启用分层模式后排序受污染 | `LAYER1_PREDICATE` 加 `dataset_id`，统计 SQL 通过 JOIN 自动过滤 |
| A2A 契约变更 | 调用方不兼容 | 阶段 1 不改；阶段 2 只加可选字段，默认 baseline |
| 只读账号仍可看全库 | 数据面越权 | Gate 1 不承诺；P2 用视图/RLS/独立账号加固 |

---

## 11. 审查通过后的实施清单

1. 评审本方案，确认第 9.4 节的六个待确认项；
2. 备份 KingbaseES / Milvus；
3. 执行 KingbaseES 迁移 SQL，记录叶子指纹；
4. 执行 Milvus 迁移，校验 105 条与 ID 集合；
5. 提交代码改动（P0），跑全量回归；
6. 导入 `team_batch_v1`，跑隔离验收脚本；
7. 输出 Gate 1 验收记录（命令、输出、计数、指纹、测试结果）；
8. 评审通过后再进入 Gate 2。

---

## 附录 A：关键文件与改动位置

| 文件 | 当前职责 | 本方案改动 |
| --- | --- | --- |
| `sql/kb_leaf.sql` | 三张主表、索引、视图 | 新环境建表增加 `dataset_id`；`locator` 唯一约束改组合 |
| `sql/migrations/`（新增） | 迁移脚本 | Gate 1 DDL、回滚 SQL |
| `app/storage_mapping.py` | 表/集合/字段映射 | 默认数据集、Milvus 字段、校验函数 |
| `app/retrieval.py` | 路径 2/3 | 四个读函数与 SQL 加数据集条件 |
| `app/agent_graph.py` | 三路并行与 compose | state/config 透传；compose 校验 |
| `app/query.py` | 问答编排 | `answer_question` / `_invoke_graph` / `_answer_compound` 透传 |
| `app/main.py` | HTTP 入口 | 请求模型与接口参数 |
| `app/agent_invoke.py` | A2A worker 契约 | 阶段 2 可选 `dataset_id` |
| `app/a2a/adapter.py` | worker 适配 | 阶段 2 透传，不改状态机 |
| `app/ingest.py` | 复核叶子入库 | 写入归属、冲突检查、Milvus 字段 |
| `scripts/load_kb_leaves.py` | 全库建表/导入 | 数据集内替换；`--reset-all` 保护 |
| `scripts/load_milvus_vectors.py` | 重建 collection | 数据集参数；禁止误 drop |
| `app/keyword_modes/pipeline.py` | 分层关键词 | `LAYER1_PREDICATE` 加数据集条件 |
| `app/milvus_admin.py` | Milvus 管理视图 | sample/search 加 filter |
| `tests/*` | 回归 | 新增隔离用例，适配测试桩 |

## 附录 B：建议的迁移 SQL 文件

`sql/migrations/20261203_gate1_dataset_isolation.sql`：

```sql
BEGIN;

ALTER TABLE kb.kb_document
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';
ALTER TABLE kb.kb_ingest_batch
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';
ALTER TABLE kb.kb_leaf
    ADD COLUMN IF NOT EXISTS dataset_id varchar(64) NOT NULL DEFAULT 'baseline_v1';

ALTER TABLE kb.kb_leaf DROP CONSTRAINT IF EXISTS kb_leaf_locator_key;
ALTER TABLE kb.kb_leaf DROP CONSTRAINT IF EXISTS kb_leaf_dataset_locator_key;
ALTER TABLE kb.kb_leaf
    ADD CONSTRAINT kb_leaf_dataset_locator_key UNIQUE (dataset_id, locator);

CREATE INDEX IF NOT EXISTS idx_kb_leaf_dataset_valid
    ON kb.kb_leaf (dataset_id, valid);

CREATE OR REPLACE VIEW kb.v_kb_leaf_overview AS
SELECT leaf_id, doc_id, doc_name, title_name,
       locator, leaf_type, valid, level, text, dataset_id
FROM kb.kb_leaf;

COMMIT;
```

回滚 SQL（在删除团队数据后执行）：

```sql
BEGIN;
ALTER TABLE kb.kb_leaf DROP CONSTRAINT IF EXISTS kb_leaf_dataset_locator_key;
ALTER TABLE kb.kb_leaf ADD CONSTRAINT kb_leaf_locator_key UNIQUE (locator);
DROP INDEX IF EXISTS idx_kb_leaf_dataset_valid;
-- dataset_id 列可保留；彻底回滚时从备份恢复
COMMIT;
```

---

## 12. 方案总结

- **隔离主机制**：`dataset_id` 写入三张主表与 Milvus 标量字段，关键词 SQL、Milvus `filter`、金仓回查三处强制过滤。
- **最小实现**：一个 collection、一个 `dataset_id` 字段、默认 `baseline_v1`，不改变现有 105 条 ID 和正文。
- **可靠性**：`fetch_leaves` 二次校验 + `compose` 纵深校验 + 全套隔离测试，防止漏加 filter。
- **兼容性**：旧调用不传数据集时仍走 `baseline_v1`；L1 与 A2A 主逻辑不动。
- **可回滚**：先迁移存储、后部署代码；Milvus 保留旧集合快照；KingbaseES 保留备份。
- **下一步**：审查第 9.4 节待确认项，通过后按 P0 → P1 → P2 实施。
