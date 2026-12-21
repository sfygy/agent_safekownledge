# LNG-034 阶段 1 报告：入库数据地基（block_type 映射、约束对齐、上下文向量）

归属 LNG-012 / 事项 14。本步不改 `app/query.py` 与 `app/retrieval.py` 的检索、筛选、打分逻辑，检索逻辑保持 `main@bd5821d` 原样，只测「纯数据修对」的净收益。第 2 步 `LNG-035` 再换检索引擎。

## 1. 基线与边界

| 项 | 值 |
| --- | --- |
| 工作树 | `G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine` |
| 分支 | `ygysf/retrieval-foundation-engine` |
| 基线 | `bd5821dcf679bd79d2739623c1eadbbeddcdd72e`（`main`） |
| 主工作树 | `G:\实习工作\lng_fastapi` 仍为 `main@bd5821d`，全程未改动 |
| 评测库 / 集合 | KingbaseES `lng_kb_eval`、Milvus `clause_chunks_eval`，全程断言，未触碰 `lng_kb` 与 `clause_chunks` |
| 未执行 | `scripts/import_lng_kb_eval.ps1`、`git push`、L2 开启对照、recall 15 |

## 2. 代码改动

| 文件 | 改动 |
| --- | --- |
| `scripts/convert_team_chunks_to_leaves.py` | `block_type -> leaf_type` 如实映射；未知类型、残留容器、未支持 status 直接失败；旁路 manifest；`--eval-override` 开关 |
| `scripts/load_kb_leaves.py` | 新增 `ensure_doc_locator_unique`：写入前核对 `UNIQUE (doc_id, locator)`，旧单列 `UNIQUE (locator)` 默认拒绝，`--apply-composite-unique-migration` 才迁移 |
| `scripts/load_eval_documents.py` | 冲突检查抽成 `_existing_conflict`，`locator` 只在同一 `doc_id` 内判重；同样的约束核对与迁移开关 |
| `scripts/load_milvus_vectors.py` | `--embedding-text {text,context}`；`build_embedding_text`、`vector_dimension_errors`；集合结构与回查不变 |
| `tests/test_convert_team_chunks.py` | 样本路径改到实际存在的评测目录（不再 skip）；新增 block_type、skeleton、未知类型、status、跨文档同 locator 用例 |
| `tests/test_load_eval_documents.py` | 新增：schema / migration 对齐、旧约束拒绝与迁移、冲突查询按文档限定 |
| `tests/test_load_milvus_vectors.py` | 新增：拼接格式、默认兼容、维度检查 |

### 2.1 block_type 映射（`LNG-019_design.md` §5.2 / §5.4）

| block_type | 保留条数 | leaf_type |
| --- | ---: | --- |
| `clause` | 761 | `clause` |
| `table_row` | 126 | `clause`（原始值记入 manifest） |
| `definition` | 11 | `definition` |
| `table_block` | 4 | `clause`（原始值记入 manifest） |
| `appendix_normative` | 1 | `clause`（原始值记入 manifest） |
| `skeleton_section` | 0（原始 19） | 必须被容器规则丢弃，残留即失败 |

闭集之外的 `block_type` 直接失败，错误信息含文件名、原值和条数，不再静默写 `clause`。`question_types` 本步仍统一 `条款规定类`，只修 `leaf_type`。

### 2.2 status 与 citable_as_source（§5.3）

- 源数据 940 行 `status` 全是 `待核实`，`citable_as_source` 全是 `false`。
- 默认（不带开关）：`待核实` 映射为 `valid=待确认`；`citable_as_source=false` 的资料直接拒绝；`待核实` 以外的 status 失败。
- `--eval-override`（显式评测覆写）：允许 `citable_as_source=false`，`valid` 写 `现行`。沿用 2026-12-07 评测库口径，不代表认定文件已生效。
- `source_status`、`citable_as_source`、`revision_note`、原始 `block_type` 全部写进 `manifest.json` 的 `leaves` 旁路清单。
- 十份资料重新转换后 903 个 `leaf_id` 与 `artifacts/team_eval` 逐条相同、顺序相同，唯一字段差异是 11 条 `leaf_type`；858 道题的 `questions.jsonl` 与原缓存逐条相同。

### 2.3 UNIQUE (doc_id, locator) 对齐

`lng_kb_eval` 实库此前仍是旧单列 `UNIQUE (locator)`（约束名 `kb_leaf_locator_key`）。已对该库执行 `sql/migrations/001_unique_doc_id_locator.sql`，迁移后约束为 `uq_kb_leaf_doc_id_locator (doc_id, locator)`。回滚事务内实测：两份不同文档的同 locator `第一条` 可同时插入；同一文档内重复 locator 被 `uq_kb_leaf_doc_id_locator` 拒绝；探针行全部回滚，903 条不变。

### 2.4 向量输入文本

`--embedding-text context` 把 `doc_name`、`title_name`、`locator`、`text` 用换行拼接后编码。默认仍是单 `text`。两种输入下 Milvus 都只存 `leaf_id` 和 1024 维向量，正文引用仍回查 KingbaseES `valid='现行'`。

## 3. 备份

`C:\Users\10650\AppData\Local\Temp\lng034_eval\backup_before\`

| 文件 | 内容 |
| --- | --- |
| `kb_document.jsonl` | 10 行 |
| `kb_ingest_batch.jsonl` | 10 行 |
| `kb_leaf.jsonl` | 903 行（重载前，全部 `clause` / `现行`） |
| `clause_chunks_eval_vectors.npz` | 903 个 `leaf_id` + 1024 维纯 `text` 向量 |
| `backup_meta.json` | 行数、SHA-256、迁移前约束、库列表 |

`lng_kb_eval_backup_20261209` 在本机 KingbaseES 的库列表里不存在，因此不存在被覆盖的情况；本次全程只写 `lng_kb_eval`。

## 4. 实测（`--fresh --l2-mode off`，858 题，禁缓存）

三档都在同一台机器、同一份代码上跑。Arm 0 是重载前对现有库（903 条全 `clause`、纯 `text` 向量）的复核实跑。

| 档位 | recall | hit@1 | hit@3 | hit@5 | MRR | Recall@K | 准入存活 | 引用精确率 | qggw02062 | 相对归档 714 新增/回归 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `main@bd5821d` 归档值 | 8 / 12 | — | — | 777 / 785 | — | — | — | — | 41/57 | 63 / 0 |
| Arm 0 基线复核 | 8 | 683 | 763 | **777** | 0.8413 | 848 | 810 | 0.2139 | 41/57 | 63 / 0 |
| Arm 0 基线复核 | 12 | 690 | 771 | **785** | 0.8502 | 851 | 823 | 0.2159 | 41/57 | 71 / 0 |
| Arm A `leaf_type` 修复 | 8 | 683 | 763 | **777** | 0.8413 | 848 | 810 | 0.2149 | 40/57 | 63 / 0 |
| Arm A `leaf_type` 修复 | 12 | 689 | 770 | **784** | 0.8491 | 851 | 823 | 0.2168 | 40/57 | 70 / 0 |
| Arm B `leaf_type` + 上下文向量 | 8 | 670 | 757 | **772** | 0.8307 | 846 | 810 | 0.2136 | 39/57 | 63 / 5 |
| Arm B `leaf_type` + 上下文向量 | 12 | 676 | 764 | **781** | 0.8388 | 846 | 822 | 0.2159 | 39/57 | 71 / 4 |

Arm 0 与归档值 777 / 785 完全一致，说明对照基准在本机可复现。hit@K 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。

### 4.1 Arm A：11 条 definition 对概念题规则的真实影响

相对 Arm 0：

| recall | 新增 | 回归 | 净 |
| --- | ---: | ---: | ---: |
| 8 | 1 | 1 | 0 |
| 12 | 1 | 2 | −1 |

- 新增 `doc-750249f487def28b-002`「什么是自动分析器室？」：gold 是 HG/T 20516 的术语叶子，映射后 `leaf_type=definition`，概念题专属池不再为空回退，gold 直接进入引用。
- 回归 `doc-82ff7190009d2c3e-005`「缩略语 CTMS 的中文全称是什么？」（recall 8、12）与 `doc-e9389c7270f09673-007`「文件中的缩略语 EAG 指的是什么？」（recall 12）：gold 是 `clause` 的缩略语块，候选里出现了别的 `definition` 叶子后，现行 `select_citations` 把概念题池收成只剩 definition，空池回退不再触发，gold 被丢掉。
- 概念题 `exclusive_clause` 回退次数从 44 降到 38（recall 8）/ 37（recall 12）。概念题命中 41/44 → 41/44（recall 8）、41/44 → 40/44（recall 12）。

这正是 `LNG-019_design.md` §5.2 的风险提示：11 条 definition 覆盖不了 44 道概念题，映射后 exclusive 过滤会放掉 gold 不是 definition 的题。**数据映射是对的，现行 exclusive 规则与新数据不匹配**。修法属于检索逻辑，本步不动，留给 `LNG-035`（例如概念题不再把池收成只剩 definition，而是 definition 优先、clause 保留）。

### 4.2 Arm B：上下文向量的净回退

相对 Arm 0：recall 8 为 +2 / −7（净 −5），recall 12 为 +3 / −7（净 −4）。hit@1 从 683 降到 670，MRR 从 0.8413 降到 0.8307。

回归集中在 `syt6934` 与 `qggw02062` 的条款规定类题：gold 的向量名次从 1～6 掉出前 K（例：`doc-e9389c7270f09673-071` 向量名次 1 → 无）。问句只编码问题本身，叶子向量加上文档名、标题和 locator 后，同文档叶子之间的相似度被公共前缀拉近，gold 的相对名次下降。

结论：在检索逻辑不变的前提下，`doc_name + title_name + locator + text` 的向量输入在 858 题上是净回退。**不采用**。

## 5. 库状态与恢复

- 当前 `lng_kb_eval`：903 条，892 `clause` + 11 `definition`，`valid` 全为 `现行`，约束 `uq_kb_leaf_doc_id_locator`。
- 当前 `clause_chunks_eval`：903 条，纯 `text` 向量（Arm B 已回滚）。抽样 11 条重新编码比对，最大绝对差 2.9e-7。
- 当前档位 = **Arm A**（`leaf_type` 修复 + 原纯 `text` 向量），Kingbase 与 Milvus 的 `leaf_id` 集合一致。
- 回滚 Arm B 的命令：`python C:\Users\10650\AppData\Local\Temp\lng034_eval\tools\restore_milvus_eval.py`（环境 `OPENGAUSS_DB=lng_kb_eval`、`MILVUS_COLLECTION=clause_chunks_eval`，需写口令）。已实际执行一次，903/903 匹配。
- 备份验证：回滚后重跑 `--fresh --l2-mode off --recall-limits 8`，结果 hit@1/3/5 = 683 / 763 / 777、MRR 0.8413、各文档命中数与 Arm A recall 8 逐项相同。
- 回到重载前原始库（903 条全 `clause`）：`python C:\Users\10650\AppData\Local\Temp\lng034_eval\tools\restore_kingbase_eval.py`，再执行上一条恢复向量。`kb_ingest_batch.loaded_at` 会变成恢复时刻，其余列按备份还原。

## 6. 验收

```text
python -m pytest tests/test_convert_team_chunks.py tests/test_load_eval_documents.py tests/test_load_milvus_vectors.py tests/test_load_kb_sql.py tests/test_loader_guards.py -q
python -m pytest -q --deselect tests/test_a2a_postgres_integration.py
git diff --check
```

`tests/test_g1_data_contract.py` 的 2 项失败是既有问题：它读被 `.gitignore` 排除的 `处理文件lng_kb/泄漏细则测试用例.jsonl`，该目录不在本工作树里，与本步改动无关。

## 7. 已知限制

- 没有跑 L2 开启对照，也没有跑 recall 15；结论只对 `--l2-mode off`、recall 8/12 成立。
- Arm B 只测了「四字段换行拼接」这一种输入格式，没有扫其他拼接方式或权重。
- `question_types` 仍是转换时写死的 `条款规定类`，不是人工 gold。
- 回答正确率未测。
