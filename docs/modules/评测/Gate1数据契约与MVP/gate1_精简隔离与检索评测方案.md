# Gate 1（精简版）：最小数据隔离与检索准确率评测方案

- **文档日期**：2026-12-03
- **状态**：按四次审查意见修订；只输出方案，不修改代码、不写数据库
- **代码基线**：`42736b5`（`1f94000` 及其前两个提交只新增文档，检索代码未变）
- **任务依据**：Gate 1 数据集隔离与检索评测实施任务（`docs/modules/评测/Gate1数据契约与MVP/` 内方案与核查文档）
- **审查结论**：修改后通过；已落实 A1–A11（Milvus 独立守卫、空 token、I6/I6b 分工）

---

## 0. Grok 审查意见落实表

| 编号 | 审查意见 | 本方案落实位置 |
| --- | --- | --- |
| A1 | 导入脚本：`argparse` 承载 `--allow-baseline`；默认硬拦截生产；人工 baseline 不进 Gate | §2.3、§5.2、§5.3 |
| A2 | 评测变量不能写入项目 `.env`，否则 compose 会把应用容器切到评测库 | §2.4 |
| A3 | 团队 JSONL 必须按 `validate_leaf_record` 的完整契约导入；一次运行一份文档 | §2.5 |
| A4 | 只有 `valid='现行'` 进入关键词召回和金仓回查，标准答案必须核对 | §2.6、§3.4 |
| A5 | 内部召回 8 条、最终引用最多 5 条，不能混写；主指标只看 `citations` | §3.3 |
| A6 | 删除 `--base-url`；8000 端口进程默认连生产数据，不能用于评测 | §3.2 |
| A7 | `correct_locators` 须有 locator 映射规则；禁止只写条款号却被记为 unmapped | §3.4 |
| A8 | 隔离验收 I4 不得请求 8000 HTTP；仅在评测进程内 `fetch_leaves` / `get_current_leaf` | §2.7、§6.1 I4 |
| A9 | 标准答案映射任一 token 失败须整题作废，不得保留部分 `correct_ids` | §3.4 |
| A10 | Gate 不得对现网执行 I6b 生产重装；`--allow-baseline` 仅交付/人工路径，验收用守卫单测或临时库 | §2.3、§6.1 I6/I6b |
| A11 | Milvus 守卫只认 Collection；未设 `MILVUS_COLLECTION` 默认 `clause_chunks` 仍拦截；与 `OPENGAUSS_DB` 独立 | §2.3 |
| B1 | `leaf_id` 与 baseline 重叠只告警，不退回 `dataset_id` | §2.7 |
| B2 | 检索准确率分母是实际返回条数；返回 0 条的题不进入分母，打印 `avg_returned` | §3.5、§4 |
| B3 | 删除“召回了但没被引用”的未命中分类 | §3.6 |
| B4 | 不改 `app/main.py` 管理接口默认集合；不另写运行说明 | §5、§7 |
| B5 | `--allow-baseline` 在 `parse_args()` 之后守卫，不用 `sys.argv` | §2.3 |
| B6 | docker 回退库名经 `_database_name()` 校验 | §2.3 |
| B7 | 全重叠时 I4 用假 `leaf_id` | §2.7、§6.1 I4 |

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
4. 与标准答案按 `leaf_id` 或 `locator` 映射后精确比对；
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
OPENGAUSS_DB=lng_kb_eval
MILVUS_COLLECTION=clause_chunks_eval
```

让三条链路同时指向评测数据：

1. **关键词 SQL**：`connect_kingbase()` 使用 `OPENGAUSS_DB`，只查 `lng_kb_eval`；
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

- `scripts/load_kb_leaves.py` 只有在 `OPENGAUSS_PASSWORD` 非空时才走 `OPENGAUSS_DB`；未设置密码时，第 297 行和计数查询写死 `-d lng_kb`，并且会 TRUNCATE `kb.kb_document`、`kb.kb_ingest_batch`、`kb.kb_leaf`。
- `scripts/load_milvus_vectors.py` 的金仓核对回退同样写死 `-d lng_kb`，并且先 `drop_collection` 再插入。
- 评测脚本的启动检查发生在导入之后，挡不住导入脚本这一步。

**必须修改为**：两个脚本仍是正式 baseline 的 105 条装载入口，不能改成“只能写评测库”。守卫放在 **`argparse` 的 `parse_args()` 之后**、任何 TRUNCATE / `drop_collection` 之前（不能只用 `"--allow-baseline" in sys.argv`：现有 `ArgumentParser` 会把未知参数当错误，重装参数进不了守卫）。

- 两个脚本均增加：`parser.add_argument("--allow-baseline", action="store_true", help="显式允许写入生产 Kingbase/Milvus 目标")`。
- **各脚本只判断自己的目标**，禁止「Kingbase 写了评测库就放过 Milvus」或反向放行：评测 shell 里常见 `OPENGAUSS_DB=lng_kb_eval` 但**未设** `MILVUS_COLLECTION` 时，Milvus 仍落在默认 `clause_chunks`，必须**单独拦截**，不得 `drop_collection` 生产集合。
- **默认（未传 `--allow-baseline`）**：未设置 `OPENGAUSS_PASSWORD` → 两脚本均退出；Kingbase 生产目标（`lng_kb`）或 Milvus 生产目标（`clause_chunks`，含未设置环境变量时的代码默认）→ 各自退出，不执行 TRUNCATE / drop。
- **显式 baseline 重装（`--allow-baseline`）**：供交付/运维**人工**恢复 105 条；**不是 Gate 1 必跑步骤**。生产路径上须已设密码、**显式**写出对应生产环境变量，并在破坏性操作**之前** `print` 目标名称（仅 Kingbase/Milvus 各自的生产分支）。

#### `scripts/load_kb_leaves.py`（只判库名）

守卫在 `parse_args()` 之后、任何 schema / TRUNCATE / INSERT 之前：

```python
parser.add_argument("--allow-baseline", action="store_true")
args = parser.parse_args()
target_db = _database_name()  # 含库名字符合法性校验；与 Milvus 无关
password = os.getenv("OPENGAUSS_PASSWORD", "").strip()
is_production_db = target_db == "lng_kb"

if not password:
    raise SystemExit("必须设置 OPENGAUSS_PASSWORD；未设密码禁止导入")
if is_production_db and not args.allow_baseline:
    raise SystemExit("禁止指向生产库 lng_kb；评测请设 OPENGAUSS_DB=lng_kb_eval，或人工 --allow-baseline 重装")
if args.allow_baseline and is_production_db:
    if os.getenv("OPENGAUSS_DB", "").strip() != "lng_kb":
        raise SystemExit("--allow-baseline 须在环境中显式设置 OPENGAUSS_DB=lng_kb")
    print(f"即将 TRUNCATE/写入 Kingbase 目标库: {target_db}")
# 之后才连接、schema、TRUNCATE、INSERT
```

#### `scripts/load_milvus_vectors.py`（只判 Collection 名）

守卫在 `parse_args()` 之后、**`_ensure_collection()` 之前**（`drop_collection` 在该函数内）。集合名与导入时一致：读取 `app.storage_mapping.MILVUS_COLLECTION`（实现为 `os.getenv("MILVUS_COLLECTION", "clause_chunks")`）；**未设置环境变量时即为 `clause_chunks`，视为生产目标**。

```python
parser.add_argument("--allow-baseline", action="store_true")
args = parser.parse_args()
password = os.getenv("OPENGAUSS_PASSWORD", "").strip()
collection = os.getenv("MILVUS_COLLECTION", "clause_chunks").strip() or "clause_chunks"
is_production_collection = collection == "clause_chunks"

if not password:
    raise SystemExit("必须设置 OPENGAUSS_PASSWORD；未设密码禁止导入")
if is_production_collection and not args.allow_baseline:
    raise SystemExit(
        "禁止写生产 Collection clause_chunks；请设 MILVUS_COLLECTION=clause_chunks_eval，或人工 --allow-baseline"
    )
if args.allow_baseline and is_production_collection:
    if os.getenv("MILVUS_COLLECTION", "").strip() != "clause_chunks":
        raise SystemExit("--allow-baseline 须在环境中显式设置 MILVUS_COLLECTION=clause_chunks")
    print(f"即将 drop/重建 Milvus Collection: {collection}")
# 之后才 MilvusClient、_ensure_collection()、insert
```

**docker 回退路径**（若仍保留）：Kingbase 脚本里 `-d` 后的库名必须先经 `_database_name()`（或同等 `re.fullmatch` 校验），再拼进 `docker exec`；Milvus 脚本内金仓核对回退亦用同一 `_database_name()`，不得写死 `lng_kb` 绕过守卫。

**Gate 验收与生产重装分离**：

- **I6（必跑）**：守卫**合入主干前禁止**拿未写完的脚本对现网 `lng_kb` / `clause_chunks` 试跑。在 CI 或本地用**非生产目标**（如 `lng_kb_eval` + `clause_chunks_eval`）或 **mock**（不建立真实连接）验证拒绝路径：无密码、无 `--allow-baseline` 且脚本认定的生产目标、有 `--allow-baseline` 但未显式生产环境变量——进程须在**发起连接**或执行 TRUNCATE / `drop_collection` **之前**退出（exit code 非 0）。
- **I6b（不对现网）**：
  - **临时库 / 临时 Collection**（名称不为 `lng_kb` / `clause_chunks`）：断言「已设密码且目标非生产 → 守卫放行进入装载逻辑」；**不要求**打印目标名（非生产分支无 `print` 亦正常）。
  - **打印目标名**：仅在 mock **生产目标**、且**不连接真实** Milvus/Kingbase 的守卫单测中断言——`--allow-baseline` + 显式 `OPENGAUSS_DB=lng_kb` 或 `MILVUS_COLLECTION=clause_chunks` 时，必须先 `print` 再调用被 mock 的 TRUNCATE / drop。
  - **恢复 baseline 105 条仅人工**；不写入 Gate 通过条件。

**不把安全寄托在操作说明上**：默认拒绝各自的生产目标；人工 baseline 重装走 `--allow-baseline` + 显式环境变量 + 打印目标名。

### 2.4 评测变量不能写入项目 `.env`（A2）

`compose.yaml:10-18` 会通过 `env_file: .env` 注入应用容器，且 `OPENGAUSS_DB: ${OPENGAUSS_DB:-lng_kb}`。如果把 `OPENGAUSS_DB=lng_kb_eval` 写进 `.env`，正在运行的应用会连到评测库。

因此：

- **禁止**把 `OPENGAUSS_DB`、`MILVUS_COLLECTION` 写入项目 `.env`；
- 评测变量只放在**独立进程的临时环境**中；
- 不重启、不修改生产 app 容器；
- 每次评测使用新的 PowerShell / shell，命令结束后变量不影响其他进程。

示例：

```powershell
$env:OPENGAUSS_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
$env:OPENGAUSS_PASSWORD = "<从 kingbase 容器读取，不写入仓库>"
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

**多文档不能靠连续执行两次解决**，因为第二次会清空第一次的数据。

**G1.0 先确认团队 JSONL 是否只有一个 `doc_id`**。若仅此一份文档，按现有「一份 manifest + 一批 JSONL = 一份文档」导入，**本阶段不做**「多文档补 `kb_document` 行」的 loader 扩展。若日后确有多 `doc_id` 批次，再单独立项扩展 `manifest["documents"]` 与批量 `kb_document` 插入，不塞进本次 Gate 1 MVP。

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
- 跨库回查测试（I4）：在**已设置评测环境变量的同一独立进程**内调用 `fetch_leaves()` / `get_current_leaf()`；优先用**评测库中不存在**的 baseline `leaf_id`；若团队 `leaf_id` 与 baseline **全部重叠**、找不到独有 ID，改用一条评测库中一定不存在的假 `leaf_id`（符合 `leaf_id` 格式的占位值），预期 `get_current_leaf()` 为 `None`、`fetch_leaves()` 为空。
- **禁止**用 HTTP 请求本机 8000 端口做 I4：生产 app 默认连 `lng_kb`，用 baseline 的 `leaf_id` 请求会返回正文，隔离验收会误失败。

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
OPENGAUSS_DB != lng_kb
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
- 一题允许多个正确切片；Excel 可填 `correct_leaf_ids` 和/或 `correct_locators`（`;` 或 `,` 分隔）。

#### 标准答案映射到 `leaf_id`（写死顺序，整题作废）

评测启动时用 `--jsonl` 建索引：`leaf_id -> 记录`、`locator -> leaf_id`（`kb.kb_leaf.locator` 在库内唯一；导入后亦可用 JSONL 建同等映射）。

**先合并 token 列表**：将本题 `correct_leaf_ids` 与 `correct_locators` 按 `;` / `,` 拆开后**合并为一个有序 token 列表**（两列同时填写时一并参与映射，不分开计分母）。

**去空白后若没有任何 token**（两列皆空或仅有分隔符）→ **整题** `unmapped_ground_truth`，不进入有效问题分母，**不**当作有效题内的未命中。

对合并后的**每个** token，按下列顺序尝试解析为 `leaf_id`（仅用于本步校验，见下「整题裁决」）：

1. **若 token 已是 `leaf_id` 格式**（`^kb-safety-2026-[0-9a-f]{12}$`）：在索引中查找；不存在则本 token 失败。
2. **否则把 token 当作 `locator`**：在索引中查 `locator`；无命中或**多义**（一个 locator 对应多个 leaf）则本 token 失败。
3. **不做正文模糊匹配**；不靠 `doc_name` 单独定位切片。

若 Excel 填写了 `doc_name`：每个成功映射的 `leaf_id` 均须与 JSONL/库中该叶的 `doc_name` 一致；**任一侧不一致则本 token 失败**。

**整题裁决（A9，防止部分标准答案抬高准确率）**：

- 若**任一** token 无法映射、`locator` 多义，或 `doc_name` 与叶子不一致 → **整题**记 `unmapped_ground_truth`，**不**把已映射成功的 token 写入 `correct_ids`，本题**不**进入有效问题分母。
- 仅当**全部** token 映射成功且通过 `doc_name` 校验后，才得到本题 `correct_ids` 集合；再检查：若任一叶子 `valid != '现行'` → **整题**记 `ground_truth_not_current`，同样不进入有效分母（不保留部分 `correct_ids`）。

实现须用「先收集失败原因 → 有失败则丢弃全部映射结果」的两阶段逻辑，禁止「边映射边 append 到 `correct_ids`」。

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
问题准确率 = Σ question_hit / 有效问题数   （有效问题数 = 0 时记 N/A）

检索准确率 = Σ |hit_ids| / Σ |returned_ids|   （returned 分母为 0 时记 N/A）
```

口径说明（B2）：

- 检索准确率分母是**实际返回条数**，不是固定的 5；
- 某题返回 0 条时，`question_hit = 0`，该题不进入检索准确率的分母；
- 若所有题都返回 0 条，检索准确率记为 `N/A`，报告中说明；
- **有效问题数为 0** 时，`question_accuracy` 与 `avg_returned` 均记 **`N/A`**（不写 0.0）；
- 报告打印 `avg_returned = returned_total / valid_questions`（`valid_questions = 0` 时为 `N/A`）；
- 诊断项 `recall = Σ|hit_ids| / Σ|correct_ids|`（分母为 `ground_truth_total`）可选输出，不作为本次两个核心指标。

### 3.6 未命中分类（B3）

`answer_question` 只返回最终 citations，不返回内部召回的 8 条候选，因此**无法可靠判断“召回了但没被引用”**。该分类删除。

`misses` / 报告中的未命中归类**每题只出现一次**：先按 `answer_status` 与 citations 归主类，再附 `unmapped` / `not_current` 标签，避免同一题因「无引用」与「问题分流」重复记账。

主类（互斥，每题取其一）：

1. **最终引用未命中**：`citations` 非空，且 `question_hit = 0`；
2. **无引用 / 分流**：`citations` 为空（含 `not_found` / `need_clarify` / `out_of_scope` 等），在明细里保留 `answer_status`，报告 `answer_status_distribution` 按状态聚合，**不再**为同一题单独列一条「问题分流」；
3. **标准答案数据问题**（不进主命中率分母）：`unmapped_ground_truth`、`ground_truth_not_current`。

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
- **`correct_total` = Σ |hit_ids|**：**返回结果中的命中切片数**（与 citations 对齐的命中条数）；**不是**标准答案切片总数；
- **`ground_truth_total` = Σ |correct_ids|**：标准答案侧切片总数（映射后的正确 `leaf_id` 个数）；
- 检索准确率 = `correct_total / returned_total`；`returned_total = 0` 时为 `N/A`；
- `question_accuracy` / `avg_returned`：当 `valid_questions = 0` 时为 `N/A`。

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
5. 返回结果中的命中切片数（`correct_total`，非 `ground_truth_total`）；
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
| `scripts/load_kb_leaves.py` | ① `argparse` 增加 `--allow-baseline`；② `parse_args()` 后守卫；③ docker 回退用 `_database_name()` 校验后的库名 | 必需（A1） |
| `scripts/load_milvus_vectors.py` | ① 同上 `--allow-baseline` + `parse_args()` 后守卫；② 打印目标后再 drop | 必需（A1） |
| `tests/test_loader_guards.py`（或同等） | I6 拒绝路径（mock/非生产）；I6b 临时目标放行 + mock 生产目标 print 断言 | 建议（I6/I6b） |
| `scripts/run_retrieval_eval_mvp.py` | 新增评测脚本：读 JSONL/Excel、调用 `answer_question`、算指标、写报告 | 必需 |
| `tests/test_retrieval_eval_metrics.py` | 指标与匹配规则单测 | 可选；不作为通过条件 |
| `docs/modules/评测/Gate1数据契约与MVP/` | 本方案 | 必需 |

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

### 5.2 / 5.3 导入脚本守卫

见 §2.3：Kingbase / Milvus **各一套守卫**；Milvus 在 `_ensure_collection()` 前；docker 回退走 `_database_name()`；I6 不对现网试跑。

---

## 六、测试与验收标准

### 6.1 隔离验收

| 编号 | 验收项 | 方法 | 预期 |
| --- | --- | --- | --- |
| I1 | 生产 105 条未变 | 评测前后对 `lng_kb`：`kb.kb_leaf` 行数 + `leaf_id` 集合（**叶子指纹 = 行数 + ID 集合**）；评测变量只在该次独立 shell 设置，**不在此窗口再启动**连生产的 app 服务 | 完全一致 |
| I2 | 评测库只含团队数据 | `lng_kb_eval` 计数 = N | 通过 |
| I3 | 评测 Collection 只含团队向量 | `clause_chunks_eval` rowCount = N，ID 集合与评测库一致 | 通过 |
| I4 | 跨库回查失败 | 评测进程内调 `fetch_leaves()` / `get_current_leaf()`；优先 baseline 独有 ID，全重叠则用假 `leaf_id`；**不**调 HTTP `:8000` | `None` 或空 |
| I5 | 默认生产行为不变 | 不设置评测变量启动生产查询 | 仍查 `lng_kb` + `clause_chunks` |
| I6 | 导入脚本硬拦截（必跑） | 守卫合入前不对现网试跑；用非生产目标或 mock 验证：无密码 / 无 flag 且生产目标 / 有 flag 未显式生产 env | **连接或** TRUNCATE/drop **之前**退出 |
| I6b | 放行路径（不对现网） | 临时目标：非 `lng_kb`/`clause_chunks` + 密码 → 放行（无需 print）；mock 生产目标：断言先 print 再 mock drop/TRUNCATE | 不对现网 Gate 实跑 |
| I7 | `.env` 未被修改 | 检查项目 `.env` 不含评测变量 | 通过 |

### 6.2 评测功能验收

| 编号 | 验收项 | 预期 |
| --- | --- | --- |
| E1 | JSONL 契约 | 字段、`leaf_id` 格式、`valid`、manifest 均通过现有校验 |
| E2 | 标准答案 `valid` | 映射后任一叶非现行则整题 `ground_truth_not_current` |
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
| G1.0 | 确认 JSONL **仅一个 `doc_id`**、manifest、Excel 列（含 `correct_locators`）、标准答案映射与 `valid` | 数据契约确认 |
| G1.1 | `--allow-baseline` + `parse_args()` 后守卫；`MILVUS_COLLECTION` 环境变量；可选守卫单测 | 最小代码改动 |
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
- **导入**：JSONL 按现有 `validate_leaf_record` 完整契约；G1.0 确认单 `doc_id` 后一次运行一份文档；本阶段不扩多文档 `kb_document`。
- **安全**：导入脚本 `argparse` 承载 `--allow-baseline`，默认拦截生产；人工 baseline 重装与 Gate 验收分离（I6 必跑、I6b 单测/临时库）；评测变量不进 `.env`。
- **评测**：只在独立进程内调用 `answer_question(question, limit=5, conclude=None)`；内部召回 8、最终引用 5；主指标只看 `output.citations`。
- **报告**：`summary.json`、`details.csv`、`report.md`；保留每题明细和未命中；检索准确率分母为实际返回条数。
- **边界**：不改检索算法、不改 LangGraph / A2A / L1，不建设数据集管理平台。
