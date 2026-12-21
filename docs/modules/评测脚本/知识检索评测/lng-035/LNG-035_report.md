# LNG-035 阶段 2 报告：通用检索引擎与融合优化

归属 LNG-012 / 事项 14。基于 `LNG-034 @ acb283b`，把路径 2 的关键词检索从字符重叠打分换成可推广的通用引擎（bigram + Okapi BM25），用纯函数 RRF 替换 15 分硬切换，把概念题的 exclusive 过滤改成 definition 优先但不丢 clause，并把向量门控从「必须被关键词命中」放宽为「被关键词命中或余弦 ≥ 0.75」。本步不加独立 Reranker、不加新 Planner、不加任何只针对当前 10 份资料的特例词表或正则；L2 Planner / Executor 默认保持关闭，L2 Validator、L1 回退、KingbaseES `valid = '现行'` 原文回查与 `unquoted_residue` 接地自检全部保留。

## 1. 基线与边界

| 项 | 值 |
| --- | --- |
| 工作树 | `G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine` |
| 分支 | `ygysf/retrieval-foundation-engine` |
| 基线 | `acb283b6f5886ffd910b254cb0c58a205cff4171`（`LNG-034`） |
| 主工作树 | `G:\实习工作\lng_fastapi` 仍为 `main@bd5821d`，全程未改动；`LNG-032` 工作树未触碰 |
| 评测库 / 集合 | KingbaseES `lng_kb_eval`、Milvus `clause_chunks_eval`，各 903 条，ID 集合一致 |
| 评测口径 | `scripts/run_lng_kb_eval_fresh.py --fresh --l2-mode off --recall-limits 8 12`，858 题禁缓存 |
| 未执行 | `scripts/import_lng_kb_eval.ps1`、`git push`、L2 开启对照、recall 15、回答正确率人工抽测 |
| 结论 | `hit@5`（recall 8 / 12）从 Arm A 的 `777 / 784` 提到 `844 / 843`，净 `+67 / +59` |

## 2. 代码改动

| 文件 | 改动 |
| --- | --- |
| `app/config.py` | 新增检索开关默认值，全部在调用时读环境 |
| `app/retrieval.py` | 关键词引擎按模式分发；新增 `KEYWORD_MODES` / `keyword_mode()` / `keyword_structured()` / `_layered_keyword_hits()` |
| `app/fusion.py`（新） | 纯函数 RRF：`rank_positions`、`rows_by_rank`、`reciprocal_rank_fusion`、`fusion_scores` |
| `app/query.py` | 概念题 `prefer`、RRF 排序、向量门控 `threshold`、`_rank_key` 增加 priority 前导位、`_competitive` 相对截断；13 个引文符号改为从 `app.citations` 导入并保持同名可见 |
| `app/citations.py`（新） | 176 行，冲突检测 / 引文组装 / 接地自检；不读库、不读环境、不 import `app.query` |
| `app/keyword_modes/index_store.py` | 新增 `leaf_snapshot` / `index_snapshot`（缺表记 0） |
| `app/keyword_modes/tokenize.py` | 新增 `active_cutter` / `active_cutter_name` |
| `scripts/build_keyword_mode_index.py` | 重写为 `build(allow_baseline, cut, connection)` + `main(argv)`，接入写连接、守卫与显式提交 |
| `tests/test_fusion.py`（新） | 16 项 |
| `tests/test_retrieval_keyword_mode.py`（新） | 9 项 |
| `tests/test_keyword_modes.py` | 扩到 25 项 |
| `tests/test_query.py` | 扩到 41 项（+28 subtests） |
| `tests/test_l2_executor.py` / `tests/test_l2_gate_e.py` | 依赖旧默认的用例用 `patch.dict` 局部钉住 |

### 2.1 关键词引擎（路径 2）

- `KEYWORD_MODES = ("legacy", "zh", "bm25")`；`keyword_mode()` 读 `LNG_KEYWORD_MODE`，非法值回落默认值。
- `keyword_structured()` 读 `LNG_KEYWORD_STRUCTURED`，默认关：层 1 仍只用 `valid = '现行'`，条款号 / 数值 / 层级的结构化过滤不参与。
- `_layered_keyword_hits()` 在「问题没有可索引 token」或「侧索引未建（`KeywordModeIndexMissing`）」时返回 `None`，调用方退化为 legacy 打分；空列表是真实答案，原样返回。命中带 `keyword_mode` 与 `score`。

### 2.2 概念题

- `LNG_CONCEPT_EXCLUSIVE_MODE=exclusive|prefer`。`prefer` 下 `_exclusive_leaf_types()` 对「概念原理类」返回 `None`（不再把候选池收窄到 definition），`_priority_leaf_types()` 返回 `{definition}`：definition 排前，但不丢 clause。
- 效果：`exclusive_clause` 回退从 `38 / 37` 次降到 `0`，`hit@5` `+1 / +2`，零回归。

### 2.3 融合

- `app/fusion.py` 是纯函数模块：无数据库、无模型、无环境、无时钟。`reciprocal_rank_fusion` 用 `score = Σ w_i / (k + rank_i)`（`k = 60`），同分按首次出现顺序，结果确定；`fusion_scores` 可加第三条 priority 列表，它按前两条融合后的顺序排名、权重 `0.5`，只把 preferred leaf type 往前推，不排除任何候选。
- `merge_hits` 给每条记录写 `keyword_rank` / `vector_rank`。位置是各路径自身的属性，不受后续池过滤影响。
- `select_citations` 在 `LNG_FUSION_MODE=rrf` 下按融合分排序，不再做「关键词分 ≥ 15 分才留」的 strong 截断（`strong_hit_truncated` 固定 `False`）；`_rank_key` 增加 priority 前导位，legacy 模式的排序与之前完全一致。
- `LNG_FUSION_KEEP_RATIO`（`_competitive`）只保留融合分 ≥ 最高分 × ratio 的候选，默认 `0` 不截断。

### 2.4 向量门控

- `filter_vector_hits`：`strict` 保持原行为（向量叶子必须也被关键词命中）；`threshold` 改为「被关键词命中**或**余弦 ≥ `LNG_VECTOR_MIN_SCORE`」。Milvus metric 是 COSINE，分数即余弦。

### 2.5 拆分

- 13 个符号（`_BOILERPLATE`、`_PREMISE_SENTENCE`、`_LOWER_BOUND`、`_UPPER_BOUND`、`_as_decimal`、`_bound_kind`、`_stricter`、`find_conflicts`、`_quote_block`、`_order_for_speech`、`compose_speech`、`unquoted_residue`、`_citation`）原样移入 `app/citations.py`，`app/query.py` 改为导入并保持同名可见。`git diff --numstat` 为 `+161 / −167`，逻辑未改。

### 2.6 默认值

| 开关 | 默认 |
| --- | --- |
| `DEFAULT_KEYWORD_MODE` | `bm25` |
| `DEFAULT_KEYWORD_STRUCTURED` | `False` |
| `DEFAULT_FUSION_MODE` | `rrf` |
| `DEFAULT_FUSION_RRF_K` | `60` |
| `DEFAULT_FUSION_KEYWORD_WEIGHT` / `DEFAULT_FUSION_VECTOR_WEIGHT` | `1.0` / `1.0` |
| `DEFAULT_FUSION_PRIORITY_WEIGHT` | `0.5` |
| `DEFAULT_FUSION_KEEP_RATIO` | `0.0` |
| `DEFAULT_CONCEPT_EXCLUSIVE_MODE` | `prefer` |
| `DEFAULT_VECTOR_GATE_MODE` | `threshold` |
| `DEFAULT_VECTOR_MIN_SCORE` | `0.75` |

`DEFAULT_L2_PLANNER_ENABLED` / `DEFAULT_L2_EXECUTOR_ENABLED` 仍为 `False`。

### 2.7 索引脚本与生产安全

- `scripts/build_keyword_mode_index.py`：
  - 用 `connect_kingbase(readonly=False)` 打开写连接；
  - 接入 `scripts/load_guards.guard_kingbase_load`：未设 `OPENGAUSS_PASSWORD` 直接退出；目标库是 `lng_kb` 时拒绝，必须同时显式 `--allow-baseline` 与 `OPENGAUSS_DB=lng_kb`；
  - `--cut {auto,bigram}`：`auto` 有 jieba 用 jieba，否则内置 bigram；
  - 建完显式 `connection.commit()`。psycopg3 关闭连接会回滚，未提交会让三张表随连接消失，并被退化逻辑伪装成「索引缺失」；
  - 输出真实 `current_database()`、建前建后的 `leaf_snapshot` / `index_snapshot`、`kb_leaf_unchanged`、`index_matches_current_leaves`。
- 只创建 / 重建 `kb.kb_leaf_zh_doc`、`kb.kb_leaf_bm25_stat`、`kb.kb_leaf_bm25_posting` 三张解耦表，从不改 `kb.kb_leaf`。

## 3. 索引构建结果（`lng_kb_eval`）

| 项 | 值 |
| --- | --- |
| 库 | `lng_kb_eval`（`current_database()` 实测） |
| 分词器 | `bigram`（`.venv` 没有 jieba） |
| `kb.kb_leaf` | 903 条，892 `clause` + 11 `definition`，`valid` 全 `现行`；约束 `kb_leaf_doc_id_fkey` / `kb_leaf_pkey` / `uq_kb_leaf_doc_id_locator` 建前建后一致 |
| `kb.kb_leaf_zh_doc` | 903 |
| `kb.kb_leaf_bm25_stat` | 903 |
| `kb.kb_leaf_bm25_posting` | 85488 行，覆盖 903 个 `leaf_id` |
| `kb_leaf_unchanged` | `true` |
| Milvus `clause_chunks_eval` | 903 → 903 |

## 4. 消融矩阵

858 题、`--fresh --l2-mode off`。`hit@K` 是 gold 叶子是否出现在最多 K 条引用中，不是回答正确率。「相对 Arm A」是逐题 `question_hit` 的增益 / 回归题数。

| arm | recall | hit@1 | hit@3 | hit@5 | MRR | recall@K | admission | 引用精确率 | qggw02062 | 相对 Arm A | 延迟 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: |
| arm_a | 8 | 683 | 763 | 777 | 0.8413 | 848 | 810 | 0.2149 | 40/57 | — | 116.32 |
| arm_a | 12 | 689 | 770 | 784 | 0.8491 | 851 | 823 | 0.2168 | 40/57 | — | 109.45 |
| step_2a | 8 | 683 | 764 | 778 | 0.8419 | 848 | 810 | 0.2142 | 41/57 | +1 / 0 | 113.15 |
| step_2a | 12 | 689 | 772 | 786 | 0.8502 | 851 | 823 | 0.2162 | 41/57 | +2 / 0 | 105.61 |
| iso_legacy_kw_rrf | 8 | 740 | 795 | 802 | 0.8945 | 848 | 810 | 0.1878 | 42/57 | +26 / −1 | 145.30 |
| iso_legacy_kw_rrf | 12 | 746 | 805 | 812 | 0.9034 | 851 | 823 | 0.1899 | 41/57 | +31 / −3 | 124.20 |
| step_2b_zh | 8 | 431 | 549 | 560 | 0.5678 | 843 | 565 | 0.1321 | 40/57 | +33 / −250 | 65.55 |
| step_2b_zh | 12 | 456 | 593 | 621 | 0.6114 | 851 | 638 | 0.1460 | 40/57 | +32 / −195 | 51.85 |
| iso_zh_legacy_fusion | 8 | 526 | 554 | 557 | 0.6286 | 843 | 565 | 0.1314 | 40/57 | +33 / −253 | 53.47 |
| iso_zh_legacy_fusion | 12 | 589 | 623 | 627 | 0.7059 | 851 | 638 | 0.1474 | 41/57 | +33 / −190 | 55.26 |
| step_2b_bm25 | 8 | 781 | 830 | 836 | 0.9397 | 851 | 842 | 0.1974 | 44/57 | +64 / −5 | 67.11 |
| step_2b_bm25 | 12 | 784 | 831 | 836 | 0.9417 | 854 | 844 | 0.1968 | 43/57 | +58 / −6 | 45.01 |
| step_2c_t65 | 8 | 783 | 835 | 844 | 0.9441 | 851 | 842 | 0.1984 | 52/57 | +70 / −3 | 56.10 |
| step_2c_t65 | 12 | 781 | 833 | 843 | 0.9422 | 854 | 844 | 0.1979 | 50/57 | +64 / −5 | 48.87 |
| step_2c_t70 | 8 | 783 | 835 | 844 | 0.9441 | 851 | 842 | 0.1988 | 52/57 | +70 / −3 | 141.12 |
| step_2c_t70 | 12 | 783 | 833 | 843 | 0.9435 | 854 | 844 | 0.1981 | 50/57 | +64 / −5 | 118.10 |
| step_2c_t75 | 8 | 783 | 835 | 844 | 0.9441 | 851 | 842 | 0.1992 | 52/57 | +70 / −3 | 131.24 |
| step_2c_t75 | 12 | 783 | 833 | 843 | 0.9436 | 854 | 844 | 0.1984 | 50/57 | +64 / −5 | 99.38 |
| step_2c_t80 | 8 | 782 | 831 | 838 | 0.9411 | 851 | 842 | 0.1979 | 46/57 | +66 / −5 | 54.82 |
| step_2c_t80 | 12 | 784 | 832 | 838 | 0.9425 | 854 | 844 | 0.1973 | 45/57 | +60 / −6 | 46.96 |
| keep_50 | 8 | 783 | 835 | 840 | 0.9431 | 851 | 842 | 0.2908 | 49/57 | +67 / −4 | 52.06 |
| keep_50 | 12 | 783 | 833 | 840 | 0.9429 | 854 | 844 | 0.2354 | 48/57 | +61 / −5 | 43.46 |
| keep_70 | 8 | 783 | 828 | 829 | 0.9385 | 851 | 842 | 0.2966 | 45/57 | +61 / −9 | 51.28 |
| keep_70 | 12 | 783 | 832 | 834 | 0.9409 | 854 | 844 | 0.2378 | 44/57 | +55 / −5 | 45.01 |
| structured_on | 8 | 783 | 836 | 842 | 0.9439 | 848 | 833 | 0.1996 | 50/57 | +68 / −3 | 52.99 |
| structured_on | 12 | 785 | 837 | 842 | 0.9454 | 851 | 834 | 0.1990 | 49/57 | +62 / −4 | 63.49 |
| final_default | 8 | 783 | 835 | 844 | 0.9441 | 851 | 842 | 0.1992 | 52/57 | +70 / −3 | 49.55 |
| final_default | 12 | 783 | 833 | 843 | 0.9436 | 854 | 844 | 0.1984 | 50/57 | +64 / −5 | 43.21 |

### 4.1 各臂环境

| arm | 说明 | 环境变量 |
| --- | --- | --- |
| arm_a | LNG-034 基线复现 | `LNG_KEYWORD_MODE=legacy`、`LNG_FUSION_MODE=legacy`、`LNG_CONCEPT_EXCLUSIVE_MODE=exclusive`、`LNG_VECTOR_GATE_MODE=strict` |
| step_2a | 概念题 prefer | `LNG_CONCEPT_EXCLUSIVE_MODE=prefer` |
| iso_legacy_kw_rrf | 隔离：legacy 关键词 + RRF | `prefer` + `LNG_KEYWORD_MODE=legacy` + `LNG_FUSION_MODE=rrf` |
| step_2b_zh | bigram + tsvector/GIN + `ts_rank_cd` + RRF | `prefer` + `LNG_KEYWORD_MODE=zh` + `rrf` |
| step_2b_bm25 | bigram + Okapi BM25 + RRF | `prefer` + `LNG_KEYWORD_MODE=bm25` + `rrf` |
| iso_zh_legacy_fusion | 隔离：zh 关键词 + legacy 融合 | `prefer` + `zh` + `LNG_FUSION_MODE=legacy` |
| step_2c_t65 / t70 / t75 / t80 | 向量门控 threshold，门槛 0.65 / 0.70 / 0.75 / 0.80 | bm25 臂 + `LNG_VECTOR_GATE_MODE=threshold`、`LNG_VECTOR_MIN_SCORE=…` |
| keep_50 / keep_70 | RRF 相对截断 | t75 + `LNG_FUSION_KEEP_RATIO=0.5 / 0.7` |
| structured_on | 层 1 结构化过滤 | t75 + `LNG_KEYWORD_STRUCTURED=1` |
| final_default | 只改代码默认值、不带任何环境变量 | （无） |

## 5. 逐步归因

| 步骤 | hit@5 (r8) | hit@5 (r12) | 增量 (8 / 12) |
| --- | ---: | ---: | --- |
| Arm A 基线 | 777 | 784 | — |
| + 概念题 prefer（step_2a） | 778 | 786 | +1 / +2 |
| + RRF（iso_legacy_kw_rrf，关键词仍 legacy） | 802 | 812 | +24 / +26 |
| + BM25 关键词（step_2b_bm25） | 836 | 836 | +34 / +24 |
| + 向量门控 threshold 0.75（step_2c_t75） | 844 | 843 | +8 / +7 |
| Final Default（不带环境变量复跑） | 844 | 843 | 0 / 0 |

- Final Default 与 `step_2c_t75` 逐项相同，说明默认值确实等于选定组合。
- Arm A 复现与 `LNG-034` 报告的 `777 / 784` 完全一致，本次改动对基线零回归。
- recall 12 相对 recall 8：`recall@K` `851 → 854`、`admission_survival` `842 → 844`，但 `hit@5` `844 → 843`。候选变多不等于前 5 条更准。

## 6. zh 模式为什么不用

- `step_2b_zh` 的 `hit@5` 是 `560 / 621`，相对 Arm A 净 `−217 / −163`；隔离臂 `iso_zh_legacy_fusion`（zh + legacy 融合）是 `557 / 627`。两者都差，说明失败来自关键词引擎本身，不是融合。
- 离线诊断（`funnel.jsonl`，recall 8）：zh 相对 bm25 丢 277 题，其中 276 题的 gold 不在 zh 关键词前 8（`gold_keyword_rank` 为 `None`），而同一批题里有 250 题的 `gold_vector_rank` 是 1；bm25 侧这 277 题有 250 题 gold 关键词排名第 1。
- 只读深排探针（`search_keywords(limit=300)`，zh 模式）：3 道样本题的 gold 在 300 个候选里排 `18 / 19 / 15`，全部不在前 8；top5 分数 `0.9306–0.9627`，gold 分数 `0.9091 / 0.9375 / 0.9444`。
- 结论：这是排序问题，不是召回问题。bigram 让几乎每条叶子都命中，`ts_rank_cd` 的分数极度扁平，gold 被同文档相邻条款挤到 15–19 名，掉出 8 条候选窗口；BM25 的 idf 天然区分常见与稀有 bigram，同样候选里 gold 排第 1。
- 处置：按任务要求只做客观对比择优。zh 保留为可切换模式（`LNG_KEYWORD_MODE=zh`），不设为默认，也不做针对性修补。

## 7. 试过但没采纳的探针

| 探针 | 结果 | 处置 |
| --- | --- | --- |
| `LNG_FUSION_KEEP_RATIO=0.5` | 引用精确率 `0.1992 → 0.2908`（r8），但 `hit@5` `844 → 840`、`qggw02062` `52 → 49` | 不设为主默认，保留开关 |
| `LNG_FUSION_KEEP_RATIO=0.7` | `hit@5` `829 / 834`，`qggw02062` `45 / 44` | 更差，保留开关 |
| `LNG_KEYWORD_STRUCTURED=1` | `hit@5` `842 / 842`，`admission` `842 → 833` / `844 → 834`，`qggw02062` `50 / 49` | 保持关闭，证实层 1 只用 `valid = '现行'` |
| 向量门槛 `0.80` | `hit@5` `838 / 838`，`qggw02062` `46 / 45` | 不采用 |
| 向量门槛 `0.65` / `0.70` | `hit@5` 与 `0.75` 同为 `844 / 843` | `0.75` 的引用精确率与 recall 12 的 MRR 略优，选 `0.75` |

## 8. 引用量与引用精确率

- 引用精确率从 Arm A 的 `0.2149 / 0.2168` 降到 `0.1992 / 0.1984`。
- 原因是机械性的：RRF 去掉了 strong 截断，每题引用从 `4.228 / 4.230` 条升到 `4.954 / 4.970` 条（`citation_total` `3615 → 4236`、`3617 → 4249`），分母变大而命中数基本不变。
- `keep_ratio=0.5` 能把每题引用压回 `3.379` 条、精确率回到 `0.2908`，代价是 `hit@5 −4`、`qggw02062 −3`。按「有回退的子开关不设为主默认」，保留为开关。

## 9. 逐题增益与回归

- 相对 Arm A，recall 8：增益 70 题、回归 3 题（`doc-750249f487def28b-002`、`doc-82ff7190009d2c3e-041`、`doc-82ff7190009d2c3e-044`）。
- 相对 Arm A，recall 12：增益 64 题、回归 5 题（多出 `doc-82ff7190009d2c3e-003`、`doc-82ff7190009d2c3e-045`）。
- 相对 `LNG-020` 归档 714 题，Final Default 新增 132 题、回归 2 题（r8）/ 3 题（r12）。
- 逐题清单在 [comparison.json](comparison.json) 的 `vs_baseline_gained` / `vs_baseline_lost`（`arm_a`、`step_2a`、`step_2b_zh`、`step_2b_bm25`、`step_2c_t75`、`final_default` 带清单）。
- 分文档 `hit@5`（recall 8）：

| 文档 | Arm A | Final Default |
| --- | --- | --- |
| qggw02062 | 40/57 | 52/57 |
| qggw040083 | 200/220 | 217/220 |
| syt6934 | 77/86 | 85/86 |
| hazchem2013 | 93/100 | 99/100 |
| hg20516 | 46/54 | 53/54 |
| it | 33/38 | 38/38 |
| fire | 37/39 | 39/39 |
| szlng_asset | 110/116 | 115/116 |
| safety_law | 114/119 | 118/119 |
| training | 27/29 | 28/29 |

## 10. 测试

- 定向（6 个文件）：`test_fusion.py` 16、`test_retrieval_keyword_mode.py` 9、`test_keyword_modes.py` 25、`test_query.py` 41（+28 subtests）、`test_l2_executor.py` 18、`test_l2_gate_e.py` 12，合计 **121 passed**。
- 全量 `python -m pytest -q --deselect tests/test_a2a_postgres_integration.py`：**492 passed、12 skipped、3 deselected、106 subtests passed**；另有 2 项失败是既有 `tests/test_g1_data_contract.py`，它读被 gitignore 的 `处理文件lng_kb/`，该目录不在工作树里。
- `git diff --check` 干净。

## 11. 已知边界与未验证项

- 这组数字**只代表 `--l2-mode off`**（`plan_source=l1_graph`）下的检索命中，不是回答正确率，也不能外推成生产默认 L2 开启已经验证。
- bm25 默认依赖侧索引：任何目标库必须先跑 `scripts/build_keyword_mode_index.py`。索引缺失时 `_layered_keyword_hits()` 返回 `None`，自动退化为 legacy 打分，不会崩，但也没有 BM25 的收益。
- 索引与叶子表解耦：叶子重载后必须重建索引，否则模式仍读旧 token。
- 本次评测用内置 bigram（`.venv` 没有 jieba）。换分词器要重建索引，数字会变。
- 延迟不能跨臂比较：`t65 / t70 / t75` 命中完全相同，延迟却是 `56 / 141 / 131 ms`；机器 20 逻辑核但可用内存约 2.5 GB。
- `numeric_all` 回退在 bm25 / zh 臂出现 2–3 次（r8 3 次、r12 2 次），语义是「数值过滤没找到带条款号的候选 → 保留全部候选」，不丢候选；Arm A / step_2a / iso_legacy_kw_rrf 为 0 次。
- 未做：L2 开启对照、recall 15、回答正确率人工抽测、未见文档盲测与拒答题实跑（方案见 [未见文档盲测与拒答题验证方案.md](未见文档盲测与拒答题验证方案.md)）。
- 生产库 `lng_kb` 与生产集合 `clause_chunks` 全程未触碰；`kb.kb_leaf` 的 903 条与三个约束建前建后一致。
- 合回 `main` 前仍需 Claude Code 独立交叉审查。本报告与 `comparison.json` 是自测结果，不是验收结论。

## 12. 复现

```text
# 建侧索引（只对 lng_kb_eval；写口令用环境变量 OPENGAUSS_PASSWORD 提供，不进仓库）
python scripts/build_keyword_mode_index.py --cut bigram

# 单臂评测（--out 必须是新的本地目录）
python scripts/run_lng_kb_eval_fresh.py --fresh --l2-mode off --recall-limits 8 12 --out <本地新目录>

# 消融用环境变量覆盖默认值，例如 Arm A
LNG_KEYWORD_MODE=legacy LNG_FUSION_MODE=legacy LNG_CONCEPT_EXCLUSIVE_MODE=exclusive LNG_VECTOR_GATE_MODE=strict
```

大体积产物（`funnel.jsonl`、`details.csv`、原始日志、诊断脚本）在 `C:\Users\10650\AppData\Local\Temp\lng035_eval\`，不进仓库。
