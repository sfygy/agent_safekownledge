# LNG-039 独立只读交叉审查报告：LNG-034 / LNG-035（retrieval-foundation-engine @ 376fe97）

- 归属：LNG-012 / 事项 14
- 审查员：Claude Code（独立只读交叉审查，Orca worker `task_706fe1a73e84`）
- 审查对象：`ygysf/retrieval-foundation-engine` 分支，`bd5821d..376fe97` 完整增量（含 `LNG-034 @ acb283b` 与 `LNG-035 @ 376fe97`）
- 审查日期：2026-12-11
- 报告路径：`C:\Users\10650\AppData\Local\Temp\lng039_review\LNG-039_review.md`
- 本报告为**只读审查结论**，未改动任何仓库、工作树、数据库或 Milvus。

---

## 0. 结论摘要

| 项 | 结论 |
| --- | --- |
| 高危（High） | **0** |
| 中危（Medium） | **2**（均为运维 / 部署边界，非评测口径下的事实缺陷） |
| 低危（Low） | **6** |
| 定向单测（8 文件） | 151 passed + 28 subtests，退出码 0 |
| 入库脚本单测（5 文件） | 41 passed，退出码 0 |
| 全量脱机 | 492 passed / 12 skipped / 3 deselected / 106 subtests，**2 failed**（与报告一致，仅来自缺失的 `处理文件lng_kb/泄漏细则测试用例.jsonl`），退出码 1 |
| 评测数据对账 | 仓库 `comparison.json` 与 `lng035_eval` 原始产物 **0 处不一致**；报告表格 28 行指标逐项复核一致 |
| 轻量只读端到端探针 | 5 题全部符合预期：`plan_source=l1_graph`（库外题为 `out_of_scope`）、`unquoted_residue==""`、引文 quote 与 KingbaseES `valid='现行'` 原文逐字一致 |
| 验收结论 | **满足「无高危阻断即可验收 LNG-035」**；合回 `main` 前必须满足第 8 节列出的 4 条前置条件 |

---

## 1. 基线、工作树与提交区间核对

### 1.1 审查前

| 工作树 | 分支 | HEAD | `git status -sb` |
| --- | --- | --- | --- |
| `G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine` | `ygysf/retrieval-foundation-engine` | `376fe97ea38d6dd045082642a3234a38a8656f4f` | 干净 |
| 同上（父） | — | `acb283b6f5886ffd910b254cb0c58a205cff4171` | — |
| 同上（祖父） | — | `bd5821dcf679bd79d2739623c1eadbbeddcdd72e` | — |
| `G:/实习工作/lng_fastapi` | `main` | `bd5821dcf679bd79d2739623c1eadbbeddcdd72e` | 仅 1 个既有未跟踪 `.md`（非本次产生） |
| `G:/orca/workspaces/lng_fastapi/retrieval-accuracy-step2` | `ygysf/retrieval-accuracy-step2` | `01a54b1eb1ca6971db5272f112e5788053953a74` | 干净 |

### 1.2 审查后（复查）

三处 HEAD 与分支全部不变；`retrieval-foundation-engine` 与 `retrieval-accuracy-step2` 的 `git status -sb` 仍干净；主工作树仍为 `main@bd5821d`、未跟踪文件数量与内容未变。

> 说明：`G:/orca/workspaces/lng_fastapi/refactor-structure` 存在既有未提交改动（`app/a2a/*` 重构，HEAD=`bd5821d`）。本次审查**未对该工作树执行任何写操作**，其脏状态来自其它会话。

### 1.3 提交区间与空白检查

- `git diff --check bd5821d 376fe97` → 无输出，退出码 **0**（无空白错误）。
- `git log --oneline bd5821d..376fe97` → 恰好 2 个提交：`acb283b`（LNG-034）、`376fe97`（LNG-035）。
- `git diff --name-status bd5821d 376fe97` → 31 个文件，**不含** `.env`、`funnel.jsonl`、`details.csv`、`*.npy`、日志或草稿文件；`sql/` 目录**未出现在增量中**（`sql/kb_leaf.sql` 23 字段表结构未被触碰）。
- 对整段 diff 做凭据扫描（`password|secret|token|postgresql://|api_key|Authorization`）：仅命中测试里的占位值 `"x"` 与文档中「不把明文口令写进仓库」的说明，**无真实凭据**。

---

## 2. 红线与架构克制核查

| 红线项 | 结论 | 证据 |
| --- | --- | --- |
| `sql/kb_leaf.sql` 23 字段表结构未被破坏 | ✅ | 文件不在增量中；实测 `lng_kb_eval.kb.kb_leaf` 列数 23，列序与 DDL 一致 |
| `DEFAULT_L2_PLANNER_ENABLED=False` / `DEFAULT_L2_EXECUTOR_ENABLED=False` | ✅ | `app/config.py:14-15` 未改动；全量单测与探针均以 L2 关闭运行 |
| L2 Validator / L1 回退 / `valid='现行'` 原文回查 / `unquoted_residue` 接地自检保留 | ✅ | `app/query.py:908-914`（冲突、组装、接地自检）、`app/retrieval.py:101-111,276-294`（`valid='现行'` 回查）均完好；探针 5 题 `unquoted_residue` 全为空 |
| 无独立 Reranker、无复杂新 Planner / Agent 节点 | ✅ | 增量仅新增 `app/fusion.py`（纯函数 RRF）、`app/citations.py`（纯函数引文组装）、`app/keyword_modes/*` 的分发与索引脚本；无新图节点、无模型调用 |
| **过拟合严查**（`app/query.py` / `retrieval.py` / `fusion.py` / `citations.py` 是否含针对 10 份评测资料的特例词表 / 专有同义词 / 硬编码正则） | ✅ 未发现 | 逐行通读四个文件：`app/query.py` 的 LNG-035 增量只新增环境开关函数与融合调用，**未新增任何词表、同义词或正则**；既有 `_KNOWLEDGE_CUES` / `_EQUIPMENT_HINTS` / `_CONTROL_PATTERNS` / `_QUESTION_TYPE_RULES` 全部来自 LNG-035 之前。`app/keyword_modes/tokenize.py` 的 `STOPWORDS` 是通用疑问词表，与具体文档无关 |
| 13 个引文符号向后兼容 | ✅ | `app/query.py:31-45` 从 `app.citations` 导入同名符号；`tests/test_query.py::CitationModuleSplitTest` 断言 13 个符号 `is` 同一对象，且 `app/citations.py` 不 import `app.query`（无循环导入）。`app/agent_graph.py` / `app/l2/executor.py` / `app/l2/observer.py` 均从 `app.query` 导入 `answer_from_hits` / `filter_vector_hits`，全部通过 |
| 写库守卫 | ✅ | `scripts/build_keyword_mode_index.py:52` 先调 `guard_kingbase_load`（未设 `OPENGAUSS_PASSWORD` 退出；目标库为 `lng_kb` 时拒绝，须同时 `--allow-baseline` 与显式 `OPENGAUSS_DB=lng_kb`），再开 `connect_kingbase(readonly=False)` 写连接，`connection.commit()` 显式提交后才读回快照 |

---

## 3. 分级缺陷清单

> 严格区分：**事实缺陷**（当前评测口径下可复现的错误行为）与**运维 / 边界提示**（当前配置下不触发，但合回 `main` 或换库时会暴露）。

### 3.1 高危（High）：0 项

未发现高危缺陷。未发现评测数据篡改、未发现红线破坏、未发现新默认下的契约破坏。

### 3.2 中危（Medium）：2 项（均为运维 / 部署边界）

#### M-1【运维边界】侧索引「陈旧」与「不可读」都不会退化，会被静音误读

- **位置**：`app/retrieval.py:226-257`（`_layered_keyword_hits`）、`app/keyword_modes/pipeline.py:210-224`（`ensure_index`）、`app/keyword_modes/bm25_mode.py:33-51`
- **事实**：
  1. `ensure_index()` 只用 `to_regclass()` 判断三张侧表**是否存在**，不校验行数、不校验与 `kb.kb_leaf` 的 `leaf_id` 集合是否一致、也不校验版本。
  2. `_layered_keyword_hits()` 只捕获 `KeywordModeIndexMissing` 一种异常并返回 `None`（退化为 legacy）；其它异常原样抛出。
  3. 侧表与 `kb.kb_leaf` **无外键**（`sql/keyword_modes.sql` 注释明确说明是为了让 `TRUNCATE kb.kb_leaf` 不受影响），所以叶子重载后旧 `leaf_id` 会留在索引里。
- **后果（按严重度排序）**：
  - **叶子 `leaf_id` 变更 / 整表重载后未重建索引**：`BM25_POSTING_SQL` 与 `kb.kb_leaf` 做 JOIN，命中不到任何行 → `score_bm25` 返回 `[]` → `LayeredKeywordSearch` 返回**空列表**。而 `_layered_keyword_hits` 把空列表当作「真实答案」原样返回（`app/retrieval.py:257`），**不会退化为 legacy**。此时路径 2 完全无候选，答案只靠路径 3，且**没有任何日志或告警**。
  - **叶子正文变更但 `leaf_id` 不变**：BM25 仍按旧 token 排序（`kb_leaf_bm25_stat` 的 `head_tokens/text_tokens` 也是旧值），但引文正文在 `_hydrate` 阶段重新回查 `kb.kb_leaf`（`pipeline.py:242-246,317-337`），**不会引错原文**——只是排序陈旧、召回可能丢失。
  - **应用账号对三张侧表无 SELECT 权限**：`to_regclass` 仍返回非空，随后查询抛 `InsufficientPrivilege` → 不被捕获 → `app/agent_graph.py:184-190` 置 `keyword_error=True` → `compose` 返回 `_store_failed`，整题变成「知识库暂时不可用」（**可用性故障，而非退化**）。`sql/kb_readonly.sql:9` 的 `ALTER DEFAULT PRIVILEGES` 只对**执行该语句的角色**新建的表生效，换人建索引就会漏授权。
- **与报告的关系**：`LNG-035_report.md` §11 已写明「叶子重载后必须重建索引，否则模式仍读旧 token」，但代码层面**没有任何运行时检测或日志**，属于「文档已知、代码未防」。
- **复现方式（只读、无副作用）**：`ensure_index` 的行为可直接读代码确认；空索引→空列表路径已由 `tests/test_retrieval_keyword_mode.py::test_bm25_mode_picks_the_bm25_strategy`（`StubSearch` 返回 `[]`）间接覆盖。
- **建议（不阻塞验收）**：在 `_layered_keyword_hits` 中对「侧表存在但 `kb_leaf_bm25_stat` 与 `kb.kb_leaf` 的 `valid='现行'` 行数不一致 / JOIN 后为空」增加一次性 `logger.warning` 并返回 `None` 退化；对非 `KeywordModeIndexMissing` 的数据库异常区分「权限 / 连接」与「索引缺失」，权限类至少打日志。

#### M-2【运维边界】默认 `bm25` 上线后，侧索引缺失的退化是**静音**的

- **位置**：`app/retrieval.py:237-256`
- **事实**：问题无可索引 token（`app/retrieval.py:237-238`）或侧表缺失（`248-256`）时返回 `None`，`search_keywords` 静默回落到 legacy 打分器（`app/retrieval.py:267-273`），**全程无日志**。
- **后果**：合回 `main` 后若某套环境忘记跑 `scripts/build_keyword_mode_index.py`，系统行为与 LNG-034 完全一致（安全、不会崩），但运维**无法从任何信号得知 BM25 没有生效**，也无法解释为什么指标没有提升。
- **建议（不阻塞验收）**：退化时打一条 `logger.warning`（含 `LNG_KEYWORD_MODE` 与缺失表名），或在 `answer_question` 的 `selection_diagnostics` 中记录实际生效的关键词模式。

### 3.3 低危（Low）：6 项

#### L-1【事实缺陷·配置健壮性】`LNG_FUSION_RRF_K` 非正数会导致未捕获的 `ValueError`

- **位置**：`app/query.py:846`（`k=int(_env_float("LNG_FUSION_RRF_K", DEFAULT_FUSION_RRF_K))`）+ `app/fusion.py:56-57`（`if k < 1: raise ValueError`）
- **复现（已实测）**：
  ```
  LNG_FUSION_MODE=rrf LNG_FUSION_RRF_K=0    -> ValueError: k must be >= 1
  LNG_FUSION_MODE=rrf LNG_FUSION_RRF_K=-5   -> ValueError: k must be >= 1
  LNG_FUSION_MODE=rrf LNG_FUSION_RRF_K=abc  -> 正常（_env_float 回落 60）
  LNG_FUSION_MODE=rrf LNG_FUSION_RRF_K=60.7 -> 正常（int() 截断为 60）
  ```
- **影响**：`select_citations` → `answer_from_hits` → `agent_graph.compose` 全链路无 try/except，异常会一路冒到调用方（生产为 500）。属于运维误配，但 `_env_float` 的设计意图就是容忍误配，这里只对「非数字」容忍、对「越界」不容忍，行为不一致。
- **建议**：在 `_fused_scores` 里 `max(1, int(...))`，或在 `_env_float` 之上加范围校验。

#### L-2【事实缺陷·与设计说明不符】向量门控过滤会改写 `vector_rank`

- **位置**：`app/agent_graph.py:231-238`（先 `filter_vector_hits` 再 `answer_from_hits`）、`app/query.py:600-632`（`merge_hits` 用**过滤后**的列表算 `vector_rank`）、`app/l2/executor.py:1193-1204`、`app/l2/observer.py:85-95`
- **事实**：`merge_hits` 的注释与 `app/fusion.py` 模块文档都声明「位置是各路径自身的属性，不受后续池过滤影响」。该说法对 `select_citations` 内部的池过滤成立，但**对 `filter_vector_hits` 的门控过滤不成立**——门控发生在 `merge_hits` 之前，被丢弃的向量命中不会占位。
- **复现（已实测）**：关键词命中 `kw-1`；向量命中 `[vec-drop(0.40), vec-keep(0.80)]`；`LNG_VECTOR_GATE_MODE=threshold`、`LNG_VECTOR_MIN_SCORE=0.75`、题型 `数值参数类`：
  ```
  eligible ids:            ['vec-keep']
  ranks after gate:        {'kw-1': (1, None), 'vec-keep': (None, 1)}
  ranks without gate:      {'kw-1': (1, None), 'vec-drop': (None, 1), 'vec-keep': (None, 2)}
  ```
  即 `vec-keep` 的 `vector_rank` 由 2 变成 1，融合分由 `1/62` 变成 `1/61`。
- **影响**：量级极小（`≈0.0003`），对排序几乎无影响，评测数字不受影响。定性为「实现与文档意图不一致」，不是数值错误。
- **建议**：要么在 `filter_vector_hits` 之前就把 `vector_rank` 写进命中（再由 `merge_hits` 沿用），要么修正注释说明门控后的名次是「准入后名次」。

#### L-3【事实缺陷·死代码/卫生】`app/query.py` 残留未使用的 `Decimal` / `InvalidOperation` 导入

- **位置**：`app/query.py:17`
- **事实（已用 AST 核实）**：`_as_decimal` 迁到 `app/citations.py` 后，`app/query.py` 中 `Decimal` 与 `InvalidOperation` 的引用计数为 0（`re` / `inspect` / `os` 仍在使用）。
- **影响**：无功能影响，lint 噪声。

#### L-4【测试卫生 / 覆盖缺口】旧契约测试被整体钉住，新默认路径的端到端覆盖偏薄

- **位置**：`tests/test_query.py:28-34`（`LEGACY_SWITCHES`）、`:57-62`（`AnswerAssemblyTest.setUp` 全类钉住 legacy 四开关）、`:817-818`（`RetrievalEngineSwitchTest` 的类文档写「The three engine switches keep their legacy behaviour by default」，与新默认**相反**）、`tests/test_l2_executor.py:166,179`、`tests/test_l2_gate_e.py:445`
- **对「是否掩盖真实契约破坏」的判断**：
  - `test_l2_gate_e.py:445` 钉 `exclusive`：**合理**。该用例验证的是 `exclusive_clause` 回退分支本身；在 `prefer` 默认下 `fallback_fired` 不会再出现 `exclusive_clause`，钉住才能继续覆盖该分支。引用结果 `["clause-only"]` 在两种模式下都成立，不构成掩盖。
  - `test_l2_executor.py:179` 钉 `strict`：**合理但有覆盖缺口**。该用例的向量叶子 `score=0.9`，在默认 `threshold`（0.75）下**会**被引用，因此必须钉住才能保持原断言；但**没有任何用例在 `PlanExecutor` / `observer` 层验证默认 threshold 门控**（默认门控只在 `filter_vector_hits` 单元层由 `test_threshold_gate_admits_only_a_confident_vector_leaf` 覆盖）。`app/l2/executor.py:1193` 与 `app/l2/observer.py:85` 都直接调用 `filter_vector_hits`，行为与 L1 一致（已代码核实），但未来回归不会被 executor 层测试捕获。
  - `AnswerAssemblyTest` 全类钉 legacy：使 `answer_from_hits` 在**新默认组合**（rrf + prefer + threshold）下只剩 `RetrievalEngineSwitchTest` 的 12 个用例覆盖，冲突检测 / 引文组装 / `unquoted_residue` / `not_found` 等在新默认下的组合行为未被该大类覆盖。
- **结论**：三处 `patch.dict` **没有掩盖真实契约破坏**——默认行为的变更是有意且已文档化的，并且本次独立探针与全量评测都在新默认下验证通过。但它确实把「新默认」与「旧机制」的覆盖隔离开，属于测试债。
- **建议**：补 1–2 个 `PlanExecutor` 默认门控用例；修正 `RetrievalEngineSwitchTest` 的类文档；给 `AnswerAssemblyTest` 增加一个不钉开关的「默认路径冒烟」用例。

#### L-5【事实缺陷·报告口径】`index_matches_current_leaves` 在含废止叶子的库上会误报 `false`

- **位置**：`scripts/build_keyword_mode_index.py:80-81`、`app/keyword_modes/index_store.py:157-169`
- **事实**：`build_keyword_mode_index()` 的取数 SQL **没有 `valid` 过滤**（索引全部叶子），而 `index_matches_current_leaves` 拿 `kb_leaf_zh_doc` / `kb_leaf_bm25_stat` 的行数去比 `kb_leaf_current`（`valid='现行'` 计数）。只要库里存在 `valid<>'现行'` 的叶子，即使索引完全正确，该标志也会是 `false`。
- **影响**：`lng_kb_eval` 903 条全为 `现行`，实测为 `true`，本次评测口径下无影响；生产库若有废止叶子会误报。

#### L-6【运维提示】`bm25` + `legacy 融合` 组合下 15 分硬切换失去意义；BM25 取数无上限

- **位置**：`app/query.py:52-55`（`_STRONG_KEYWORD_SCORE = 15`，注释明确是「整句出现在正文 +15 / 标题或定位 +20」）、`app/query.py:732-735`（legacy 分支）、`app/keyword_modes/bm25_mode.py:33-51`
- **事实**：
  1. `LNG_KEYWORD_MODE=bm25` + `LNG_FUSION_MODE=legacy` 是合法组合（消融里跑过 `zh` + legacy，但没跑 `bm25` + legacy）。此时 `keyword_score` 是 BM25 分数（量纲完全不同），`>= 15` 的「strong」判定不再对应任何语义。
  2. `BM25_POSTING_SQL` 没有 `LIMIT`，会把所有命中 token 的 posting 行全部取回再在 Python 里打分。903 条叶子下整题延迟约 45–50 ms；若生产语料显著更大，行数无上限，且只读连接默认 `statement_timeout=5000ms`（`app/config.py:18`）。`kb_leaf_bm25_posting` 上有 `token` 索引（`sql/keyword_modes.sql:34-35`），但结果集大小不受控。
- **影响**：均为配置 / 规模层面的提示，评测口径下无影响。

### 3.4 已核实但**不构成缺陷**的项（供验收留痕）

| 项 | 核实结论 |
| --- | --- |
| `prefer` 下 `focus` 精确过滤分支成为死代码 | **符合设计**。`_exclusive_leaf_types()` 在 `prefer` 下对「概念原理类」返回 `None`（`app/query.py:270-275`），`select_citations` 跳过 `exclusive` 分支，`_focus_text` 仅在 `LNG_CONCEPT_EXCLUSIVE_MODE=exclusive` 时生效。`exclusive` 分支仍可通过环境变量到达，无死代码冲突、无回归。 |
| 概念题 `prefer` 是否会丢 clause | 不会。`_priority_leaf_types()` 只加排序前导位 / RRF 第三列表（`app/query.py:278-283`、`app/fusion.py:113-122`），不排除任何候选；`test_concept_prefer_keeps_the_clause_gold_behind_the_definition` 已覆盖。 |
| `hits` vs `pool`：池过滤后用 `_fused_scores(hits, ...)` 排序 | **正确**。分数来自完整 `hits`（`app/query.py:727`），池过滤不改名次；`pool` 先按 `_locator_key` 稳定排序再按 `-score` 稳定排序，同分按 locator 决胜，结果确定。空池、仅 vector、未走 `merge_hits`、重复 `leaf_id`、`k` 边界均已实测（见第 5.3 节）。 |
| `filter_vector_hits` 与 `preflight_query` / `PlanExecutor` / `answer_question` / 库外拒答的兼容性 | 兼容。`preflight_query` 的 `vector_is_recall_only` 只描述题型，`filter_vector_hits` 在 `app/agent_graph.py:231`、`app/l2/executor.py:1193`、`app/l2/observer.py:85` 三处一致调用；库外拒答在检索之前由 `classify_query` 拦截（探针第 5 题已验证）。 |
| Milvus 分数是否即余弦 | 是。`clause_chunks_eval` 索引 `metric_type=COSINE`（实测），`search_vectors` 直接把 `distance` 写入 `score`（`app/retrieval.py:329,336`），`threshold=0.75` 语义成立。 |
| `zh` 模式保留为开关 | 报告已如实披露其 `hit@5` 560/621 远差于 bm25，且未设为默认；保留开关不构成缺陷，但属于「已知劣质开关」，建议在运维文档中标注。 |
| 评测脚本的 `drop_reasons` 仍写死 `recall_only` | `scripts/run_lng_kb_eval_fresh.py:300-307` 的诊断标签未随门控更新，**只影响 funnel 诊断字段**，不影响任何指标（`hit@K` / `MRR` / `recall@K` / `admission` 均由引用与候选计算）。 |

---

## 4. 数据库与侧索引只读核对（`lng_kb_eval`）

连接方式：`G:/实习工作/lng_fastapi/.env` 只读环境 + `PGOPTIONS=-c default_transaction_read_only=on` + `OPENGAUSS_DB=lng_kb_eval` + `MILVUS_COLLECTION=clause_chunks_eval`；实际连接身份 `kb_reader`，`show default_transaction_read_only` = `on`。**未连接生产库 `lng_kb`，未连接生产集合 `clause_chunks`，未运行 `build_keyword_mode_index.py` / `import_lng_kb_eval.ps1`。**

| 项 | 实测值 | 与报告一致 |
| --- | --- | --- |
| `current_database()` | `lng_kb_eval` | ✅ |
| `kb.kb_leaf` 总行数 | 903 | ✅ |
| `valid='现行'` 行数 | 903（`valid` 分布只有 `现行`） | ✅ |
| `leaf_type` 分布 | `clause` 892 + `definition` 11 | ✅ |
| 唯一 / 主键 / 外键约束 | `kb_leaf_doc_id_fkey`、`kb_leaf_pkey`、`uq_kb_leaf_doc_id_locator` | ✅ |
| 列数 | 23（列序与 `sql/kb_leaf.sql` 一致） | ✅ |
| `kb.kb_leaf_zh_doc` | 903 | ✅ |
| `kb.kb_leaf_bm25_stat` | 903 | ✅ |
| `kb.kb_leaf_bm25_posting` | 85488 行，`DISTINCT leaf_id` = 903 | ✅ |
| 侧表孤儿行（索引有、叶子无） | `stat` 0 / `posting` 0 | ✅ |
| 缺索引的现行叶子 | 0 | ✅ |
| `kb.kb_document` | 10 份文档，叶子数 39/119/54/102/92/29/119/220/40/89 | ✅ |
| Milvus `clause_chunks_eval` | `row_count` 903，schema 仅 `leaf_id` + `vector`，索引 `AUTOINDEX` / `COSINE` | ✅ |
| Milvus `leaf_id` 集合 vs Kingbase | 903 = 903，差集双向为空 | ✅ |

---

## 5. 独立单测复跑（实际输出）

运行环境：`G:/实习工作/lng_fastapi/.venv/Scripts/python.exe`，`PYTHONDONTWRITEBYTECODE=1`，`PYTHONPATH` 指向被审工作树，工作目录为被审工作树；额外加 `-p no:cacheprovider` 以避免在工作树内写 `.pytest_cache`（不改变测试语义）。

### 5.1 定向单测（任务指定的 8 个文件）

```
python -m pytest tests/test_fusion.py tests/test_retrieval_keyword_mode.py
  tests/test_keyword_modes.py tests/test_query.py tests/test_l2_executor.py
  tests/test_l2_gate_e.py tests/test_question_pipeline.py tests/test_agent_graph.py -q
........................................................................ [ 47%]
............................................ [ 76%]
...................................                                      [100%]
151 passed, 28 subtests passed in 8.04s
EXIT=0
```

### 5.2 入库脚本单测（LNG-034 未被破坏）

```
python -m pytest tests/test_convert_team_chunks.py tests/test_load_eval_documents.py
  tests/test_load_milvus_vectors.py tests/test_load_kb_sql.py tests/test_loader_guards.py -q
.........................................                                [100%]
41 passed in 4.55s
EXIT=0
```

### 5.3 全量脱机

```
python -m pytest -q --deselect tests/test_a2a_postgres_integration.py
2 failed, 492 passed, 12 skipped, 3 deselected, 106 subtests passed in 25.09s
EXIT=1
```

两项失败均为 `tests/test_g1_data_contract.py`：

- `G1DataContractPlaceholderTests::test_placeholder_mapping_buckets`
- `G1FormalExitTests::test_formal_batch_exit_zero_with_unmapped`

失败原因完全一致：

```
FileNotFoundError: [Errno 2] No such file or directory:
'G:\orca\workspaces\lng_fastapi\retrieval-foundation-engine\处理文件lng_kb\泄漏细则测试用例.jsonl'
```

`tests/test_g1_data_contract.py` 与 `scripts/confirm_g1_data_contract.py` **均不在 `bd5821d..376fe97` 增量中**，属既有环境/数据缺失，与 LNG-034/035 无关。数字（492 passed / 12 skipped / 3 deselected / 106 subtests / 2 failed）与 `LNG-035_report.md` §10 完全一致。

### 5.4 融合边界实测（补充，进程内纯函数）

| 场景 | 结果 |
| --- | --- |
| `LNG_FUSION_RRF_K=0` / `-5` | `ValueError: k must be >= 1`（见 L-1） |
| `LNG_FUSION_RRF_K=abc` / `60.7` | 正常（回落 60 / 截断 60） |
| `LNG_FUSION_KEYWORD_WEIGHT=0` | 正常，全部按 vector / locator 排序 |
| `LNG_FUSION_KEYWORD_WEIGHT=-1` | 正常，顺序反转（负权重未被拒绝，但无异常） |
| 未走 `merge_hits` 的原始行（无 `*_rank`） | 正常，全部按 keyword 列表处理（`app/query.py:834-836` 兜底） |
| keyword 列表含重复 `leaf_id` | 首次出现占位（`a`=1、`b`=3），排序与选择正常 |
| 空池 | 返回 `[]`（走 `not_found`） |

---

## 6. 评测数据对账（仓库 `comparison.json` vs `lng035_eval` 原始产物）

方法：用独立脚本从 `C:\Users\10650\AppData\Local\Temp\lng035_eval\<arm>\recall_{8,12}\{summary.json,details.csv}` 重算全部指标与逐题增益/回归，再与仓库内 `docs/modules/评测脚本/知识检索评测/lng-035/comparison.json` 逐字段比对。

### 6.1 比对结果

- 14 个 arm × 2 个 recall，共 28 行；比对字段：`hit_at_1/3/5`、`mrr`、`recall_at_k`、`admission_survival`、`citation_precision`、`qggw02062_hits/total`、`avg_latency_ms`、`vs_baseline_gained_count`、`vs_baseline_lost_count`、`leaf_id_sets_match`、`kingbase_current_count`、`milvus_count`、`fallback_fired_counts`，以及 `vs_baseline_gained` / `vs_baseline_lost` 逐题清单。
- **不一致数：0**。

### 6.2 报告表格复核（节选关键行，全部与原始 `summary.json` 一致）

| arm | recall | hit@1 | hit@3 | hit@5 | MRR | recall@K | admission | 引用精确率 | qggw02062 | 相对 Arm A |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| arm_a | 8 | 683 | 763 | **777** | 0.8413 | 848 | 810 | 0.2149 | 40/57 | — |
| arm_a | 12 | 689 | 770 | **784** | 0.8491 | 851 | 823 | 0.2168 | 40/57 | — |
| step_2b_bm25 | 8 | 781 | 830 | 836 | 0.9397 | 851 | 842 | 0.1974 | 44/57 | +64 / −5 |
| step_2c_t75 | 8 | 783 | 835 | **844** | 0.9441 | 851 | 842 | 0.1992 | **52/57** | +70 / −3 |
| step_2c_t75 | 12 | 783 | 833 | **843** | 0.9436 | 854 | 844 | 0.1984 | **50/57** | +64 / −5 |
| final_default | 8 | 783 | 835 | **844** | 0.9441 | 851 | 842 | 0.1992 | **52/57** | +70 / −3 |
| final_default | 12 | 783 | 833 | **843** | 0.9436 | 854 | 844 | 0.1984 | **50/57** | +64 / −5 |

- `777/784 → 844/843`：✅ 与原始产物一致。
- `qggw02062` `52/57`（r8）/ `50/57`（r12）：✅ 一致。
- 失分题：r8 为 `doc-750249f487def28b-002`、`doc-82ff7190009d2c3e-041`、`doc-82ff7190009d2c3e-044`（3 题）；r12 另加 `doc-82ff7190009d2c3e-003`、`doc-82ff7190009d2c3e-045`（5 题）：✅ 与报告 §9 逐字一致。
- 分文档 `hit@5`（r8）Arm A vs Final Default：fire 37→39、it 33→38、qggw02062 40→52、qggw040083 200→217、training 27→28、szlng_asset 110→115、syt6934 77→85、hg20516 46→53、hazchem2013 93→99、safety_law 114→118：✅ 与报告 §9 表格逐行一致。
- `citation_total` 3615→4236（r8）、3617→4249（r12）：✅ 与报告 §8 一致。
- `final_default` 与 `step_2c_t75` 的**逐题命中集合在 r8 / r12 下完全相同**（858 题）：✅ 支撑报告「Final Default 逐项相同、默认值等于选定组合」的说法（延迟 49.55 vs 131.24 ms 不同，报告 §11 已声明延迟不可跨臂比较）。
- `final_default` 的 `env` 为 `{}`（不带任何环境变量）：✅ 支撑「只改代码默认值」的说法。
- `arm_a` 的 `env` 为 `legacy / legacy / exclusive / strict`：✅ 复现 LNG-034 基线；`fallback_fired_counts` 为 `exclusive_clause: 38`（r8），与报告 §2.2 的「38 / 37 次降到 0」一致。

---

## 7. 轻量只读端到端探针

方式：进程内直接调用 `answer_question`（`limit=5`、`recall_limit=8`、`l2_settings` 强制 `l2_planner_enabled=False, l2_executor_enabled=False`、`l1=None`），`OPENGAUSS_DB=lng_kb_eval`、`MILVUS_COLLECTION=clause_chunks_eval`、`PGOPTIONS=-c default_transaction_read_only=on`。每题再把 `citations[].quote` 与 KingbaseES `valid='现行'` 原文逐字比对，并计算 `unquoted_residue(speech, quotes)`。

| # | 题 | 题型 | `plan_source` | `answer_status` | gold 是否被引用 | `unquoted_residue` | quote 与 KingbaseES 一致 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 缩略语CTMS的中文全称是什么？ | 概念原理类 | `l1_graph` | answered | ✅ 第 1 位 | `""` | ✅ |
| 2 | 计算卸载LNG质量发热量的公式中，分子是对什么求和？ | 条款规定类 | `l1_graph` | answered | ✅ 第 1 位 | `""` | ✅ |
| 3 | 分子质量为18.0的物质在温度-162℃时的体积校正系数K1是多少？ | 数值参数类 | `l1_graph` | answered | ✅ 第 1 位（**向量门控准入**：原始 `gold_keyword_rank` 为空） | `""` | ✅ |
| 4 | 什么是自动分析器室？ | 概念原理类 | `l1_graph` | answered | ❌（**复现已披露回归**） | `""` | ✅ |
| 5 | 数据库需要设置实时在线备份功能吗？ | —（`realtime_query`） | `out_of_scope` | out_of_scope | —（0 引用，0 检索） | `""` | — |

补充观察：

- 5 题的 `selection_diagnostics` 均为 `fusion_mode=rrf`、`concept_exclusive_mode=prefer`、`strong_hit_truncated=false`，与默认配置一致；关键词命中全部带 `keyword_mode=bm25`。
- 第 1、2、3 题的 `citation_ids` 与 `lng035_eval/final_default/recall_8/details.csv` 中同题的 `returned_leaf_ids` **完全相同**（独立复现了评测结果）。
- 第 4 题（`doc-750249f487def28b-002`）在 Arm A 中 gold 位于关键词第 8 位并被引用，在默认配置下 gold 既不在关键词前 8 也不在向量前 8 —— **回归来自 BM25 排序，不是 `prefer` 改动**，与报告 §9 的披露一致。
- 第 3 题证明 `threshold=0.75` 门控确实在默认配置下生效（gold 只由向量路径召回，仍被引用）。
- 第 5 题证明库外拒答路径不受影响（`paths_used=[]`，未触发任何检索）。

---

## 8. 验收结论与合回 `main` 前置条件

### 8.1 验收结论

**满足「无高危阻断即可验收 LNG-035」。**

依据：

1. 红线与架构克制逐项通过（23 字段表结构、L2 默认关闭、Validator / L1 回退 / `valid='现行'` 回查 / `unquoted_residue` 全部保留；无 Reranker、无新 Planner/Agent 节点；**未发现任何针对 10 份评测资料的过拟合词表、同义词或硬编码正则**）。
2. 独立复跑：定向 151 passed、入库脚本 41 passed、全量 492 passed + 2 项既有数据缺失失败（与报告一致）。
3. 评测数据对账 0 处不一致；报告表格、逐题增益/回归、分文档数字、引用量全部与原始产物一致，**无篡改、无误抄**。
4. 轻量只读端到端探针 5 题全部符合预期，`unquoted_residue` 全空、引文与 KingbaseES 现行原文逐字一致。
5. 缺陷分级：High 0、Medium 2（均为运维/部署边界，评测口径下不触发）、Low 6。

### 8.2 合回 `main` 前必知前提

1. **侧索引必须按库构建**：默认 `LNG_KEYWORD_MODE=bm25` 依赖 `kb.kb_leaf_zh_doc` / `kb.kb_leaf_bm25_stat` / `kb.kb_leaf_bm25_posting`。合回 `main` 后，**任何**目标库（尤其生产 `lng_kb`）都必须先跑 `scripts/build_keyword_mode_index.py`；不跑会**静音**退化为 legacy（安全但无收益，见 M-2）。
2. **叶子重载后必须重建索引**：侧表与 `kb.kb_leaf` 无外键，重载后不会自动失效。若 `leaf_id` 整体变更而索引未重建，路径 2 会返回**空列表且不退化**（见 M-1），这是合回后最需要防的静默故障。建议把「重建侧索引」写进叶子重载的运行手册，并在 `_layered_keyword_hits` 增加一次性告警。
3. **只读账号授权**：`sql/kb_readonly.sql:9` 的 `ALTER DEFAULT PRIVILEGES` 只对执行它的角色生效。若建索引的账号与跑 `scripts/grant_kb_reader.py` 的账号不同，`kb_reader` 将没有三张侧表的 SELECT 权限；此时路径 2 抛异常 → `keyword_error=True` → 整题返回「知识库暂时不可用」（**不是退化**）。上线前需在同一库上用应用账号验证 `SELECT count(*) FROM kb.kb_leaf_bm25_stat` 可用。
4. **分词器与评测一致**：评测使用内置 `bigram`（`.venv` 无 jieba）。若生产环境装了 jieba，`active_cutter()` 会自动切到 jieba，**查询与索引必须用同一分词器**，否则必须用 `--cut bigram` 重建索引；换分词器后评测数字不再适用。
5. **默认门控变更的业务确认**：`LNG_VECTOR_GATE_MODE` 默认由 `strict` 改为 `threshold`（余弦 ≥ 0.75）。这意味着「条款规定类 / 数值参数类 / 物料设备属性类」三类题现在可以引用**只被向量召回**的叶子。引文仍逐字回查 KingbaseES `valid='现行'`，`unquoted_residue` 仍会把关，但**引用精确率从 0.2149 降到 0.1992**（每题引用从 4.23 条升到 4.95 条）。业务侧需确认可以接受；如需保守，置 `LNG_VECTOR_GATE_MODE=strict` 即可回到 LNG-034 行为。
6. **消融结论的适用范围**：全部数字只代表 `--l2-mode off`（`plan_source=l1_graph`）下的 `hit@K`，不是回答正确率，也未覆盖 L2 开启、recall 15、未见文档盲测与拒答题实跑。

### 8.3 建议但**不阻塞**验收的后续项

- 修 L-1（`LNG_FUSION_RRF_K` 越界）、L-3（死导入）、L-5（`index_matches_current_leaves` 口径）。
- 修 L-2 的注释 / 实现不一致（向量门控后名次）。
- 补 L-4 的默认路径覆盖（`PlanExecutor` 默认门控用例、默认路径冒烟用例），并修正 `RetrievalEngineSwitchTest` 的类文档。
- 为 M-1 / M-2 增加退化日志。

---

## 9. 只读与零修改确认

- 未编辑、创建、删除、暂存或提交 `G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine`、`G:/实习工作/lng_fastapi`、`G:/orca/workspaces/lng_fastapi/retrieval-accuracy-step2`、`G:/orca/workspaces/lng_fastapi/refactor-structure` 内的任何文件；对这些路径只执行了 `git status / diff / show / log / rev-parse` 等只读命令。
- 全程 `PYTHONDONTWRITEBYTECODE=1`，pytest 追加 `-p no:cacheprovider`，未在工作树内产生 `__pycache__` 或 `.pytest_cache` 写入；审查前后 `git status -sb` 均为干净。
- 数据库：仅以 `kb_reader` + `default_transaction_read_only=on` 连接 `lng_kb_eval`；未连接生产库 `lng_kb`，未连接生产集合 `clause_chunks`，未运行 `scripts/build_keyword_mode_index.py`、`scripts/import_lng_kb_eval.ps1`。
- 本报告与全部中间脚本均未写入任何仓库；除本报告外，未向 `C:\Users\10650\AppData\Local\Temp\lng039_review\` 写入其它文件。
- 报告与本次命令输出中**未包含任何明文口令、Token 或 DSN**。
