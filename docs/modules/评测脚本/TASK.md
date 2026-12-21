# 评测脚本接手说明

后续 Agent 只读本文件和本层文档即可接手，不必依赖聊天记录。当前状态：阶段 A 第一刀已验收并合入 `main`；阶段 B 阶段 1（`LNG-034`）与阶段 2（`LNG-035`）都已完成本地提交，**未推送**；`LNG-039` 独立只读交叉审查已通过（0 高危 / 2 中危 / 6 低危）；`LNG-040` 运维兜底微调已完成本地提交，**未推送、未合入 `main`**。

## 分支基线

- 工作树：`G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine`
- 分支：`ygysf/retrieval-foundation-engine`
- 基线：`bd5821dcf679bd79d2739623c1eadbbeddcdd72e`（`main`）；`LNG-035` 的起点是 `LNG-034` 的 `acb283b6f5886ffd910b254cb0c58a205cff4171`；`LNG-040` 的起点是 `LNG-035` 的 `376fe97ea38d6dd045082642a3234a38a8656f4f`
- 归属：LNG-012 / 事项 14
- 主工作树 `G:\实习工作\lng_fastapi` 保持 `main` @ `bd5821d`，不要改它，也不要 `git push`

## 已验收范围与归档

阶段 A 第一刀（`LNG-019`～`LNG-022`）已验收：空池回退、中文数值表达式、禁缓存评测脚本，以及对应文档。归档入口：

- [README.md](README.md)
- [知识检索评测/lng-019-021/README.md](知识检索评测/lng-019-021/README.md)

## 阶段 B 阶段 1（LNG-034）

报告与轻量汇总在 [知识检索评测/lng-034/](知识检索评测/lng-034/README.md)。改动只有数据侧脚本和测试，没有动 `app/query.py`、`app/retrieval.py`：

- `convert_team_chunks_to_leaves.py` 按 `block_type` 如实映射 `leaf_type`；未知类型、残留 `skeleton_section`、未支持 status 直接失败；`source_status` / `citable_as_source` / 原始 `block_type` 记入 manifest 旁路清单；`--eval-override` 才会写 `valid=现行` 并接受 `citable_as_source=false`。
- `load_kb_leaves.py` / `load_eval_documents.py` 写入前核对 `UNIQUE (doc_id, locator)`；旧单列 `UNIQUE (locator)` 默认拒绝，`--apply-composite-unique-migration` 才迁移。
- `load_milvus_vectors.py` 增加 `--embedding-text {text,context}`。

## LNG-039 独立只读交叉审查

报告归档在 [知识检索评测/lng-035/LNG-039_review.md](知识检索评测/lng-035/LNG-039_review.md)，是 `C:\Users\10650\AppData\Local\Temp\lng039_review\LNG-039_review.md` 的逐字节副本（SHA-256 一致）。审查区间 `bd5821d..376fe97`，结论 **0 高危 / 2 中危 / 6 低危**，满足「无高危阻断即可验收 LNG-035」。

- 评测数据对账 0 处不一致；独立复跑定向 151 passed、入库脚本 41 passed、全量 492 passed + 2 项既有数据缺失失败。
- 2 项中危（M-1 侧索引陈旧 / 不可读、M-2 缺索引静音退化）都是运维 / 部署边界，评测口径下不触发。

## LNG-040 运维兜底微调

接续 `LNG-035 @ 376fe97` 的 1 个本地提交，未推送、未合入 `main`。默认开关、23 字段表结构、L2 默认关闭、Validator / L1 回退 / `valid='现行'` 原文回查 / `unquoted_residue` 全部未动。

- **M-1 / M-2**（`app/retrieval.py`）：侧表数据库异常（含权限不足）、侧索引缺失、侧表未覆盖某条现行叶子，都会 `logger.warning` 并退化 legacy；只有侧表完整覆盖现行叶子时，空结果才作为真实空答案返回。问题无可索引 token 时 `logger.debug`。
- **L-1**（`app/query.py`）：`LNG_FUSION_RRF_K` 夹紧到 ≥ 1 并告警，非有限数回落默认值，不再抛未捕获 `ValueError`。
- **L-3**（`app/query.py`）：删除未使用的 `Decimal` / `InvalidOperation` 导入。
- **L-5**（`app/keyword_modes/index_store.py`、`scripts/build_keyword_mode_index.py`）：建侧索引按 `valid = '现行'` 取数，与线上检索口径一致，含废止叶子的库也能对账 `kb_leaf_current`。
- **L-2 / L-4**：`merge_hits` 注释明确 `vector_rank` 是门控准入后的向量名次（排序不变）；修正 `RetrievalEngineSwitchTest` 类文档，补 M-1 / M-2、L-1、L-5 单测与默认四开关下的 `PlanExecutor` / `answer_from_hits` 冒烟用例。

验证：定向 8 文件 159 passed + 32 subtests（退出码 0）、入库脚本 41 passed（退出码 0）、全量 500 passed / 12 skipped / 3 deselected / 110 subtests / 2 failed（退出码 1，2 项仍是既有 `tests/test_g1_data_contract.py` 数据缺失）；858 题 `--fresh --l2-mode off --recall-limits 8` 复跑 `hit@5 = 844`、`qggw02062 = 52/57`，与 `LNG-035` `final_default` r8 逐题一致，产物在 `C:\Users\10650\AppData\Local\Temp\lng040_eval\`。

## 合回 `main` 前运维清单（LNG-039 §8.2）

1. 生产库 `lng_kb` 必须先跑 `scripts/build_keyword_mode_index.py` 建侧索引（不跑会退化 legacy 并告警，安全但无 BM25 收益）。
2. 叶子重载后必须重建索引（侧表与 `kb.kb_leaf` 无外键；`LNG-040` 之后未重建会告警并退化 legacy，仍要写进重载运行手册）。
3. `kb_reader` 授权：`sql/kb_readonly.sql` 的 `ALTER DEFAULT PRIVILEGES` 只对执行它的角色生效，上线前用应用账号验证 `SELECT count(*) FROM kb.kb_leaf_bm25_stat` 可用。
4. 分词器一致：评测用内置 `bigram`；装了 jieba 时查询与索引必须同分词器，否则 `--cut bigram` 重建，评测数字不再适用。
5. 引用精确率业务确认：默认 `LNG_VECTOR_GATE_MODE=threshold`（余弦 ≥ 0.75）让三类题可以引用只被向量召回的叶子，引用精确率 `0.2149 → 0.1992`；保守可置 `strict`。

## 已实证基线（只代表 L2 关闭时的检索命中）

`--l2-mode off`（`plan_source=l1_graph`）下，858 题禁缓存实跑，对齐库为 Kingbase `lng_kb_eval` 与 Milvus `clause_chunks_eval` 各 903 条现行叶子且 ID 集合一致。`recall=8/12` 的 `hit@5`：

| 档位 | recall 8 | recall 12 | qggw02062 |
| --- | ---: | ---: | --- |
| `main@bd5821d` 归档值（903 条全 `clause`） | 777 | 785 | 41/57 |
| Arm A：`leaf_type` 修复（当前实库） | 777 | 784 | 40/57 |
| Arm B：再加 `doc_name + title_name + locator + text` 向量 | 772 | 781 | 39/57 |

这组数字**只代表 `--l2-mode off` 的检索命中**。它不是回答正确率，也不能外推成生产默认 L2 开启已经验证。

`LNG-035` 在同一口径下把 `hit@5` 提到：

| 档位 | recall 8 | recall 12 | qggw02062（r8 / r12） |
| --- | ---: | ---: | --- |
| Arm A 复现（`LNG-034 @ acb283b`） | 777 | 784 | 40/57、40/57 |
| Final Default（BM25 关键词 + RRF + 概念题 prefer + 向量门控 0.75） | 844 | 843 | 52/57、50/57 |

消融矩阵、逐题增益 / 回归与 zh 模式诊断见 [知识检索评测/lng-035/](知识检索评测/lng-035/README.md)。

## 当前实库状态

- `lng_kb_eval`：903 条，892 `clause` + 11 `definition`，`valid` 全为 `现行`，约束 `uq_kb_leaf_doc_id_locator`。
- `clause_chunks_eval`：903 条，纯 `text` 向量（Arm B 已回滚）。
- 侧索引（只在本评测库建）：`kb.kb_leaf_zh_doc` 903、`kb.kb_leaf_bm25_stat` 903、`kb.kb_leaf_bm25_posting` 85488 行（覆盖 903 个 `leaf_id`），分词器为内置 bigram；`kb.kb_leaf` 的 903 条与三个约束建前建后一致。
- 重载前备份：`C:\Users\10650\AppData\Local\Temp\lng034_eval\backup_before\`。恢复脚本在同目录的 `tools\`。

## 必须守住的红线

- 保留 L2 Validator。
- 保留 L1 回退。
- 引用正文必须经 KingbaseES `valid='现行'` 原文回查。Milvus 只召回 ID，不直接当作正文引用。
- 不写生产库 `lng_kb`，不写生产集合。评测进程使用只读事务（`PGOPTIONS=-c default_transaction_read_only=on`），并拒绝库名 `lng_kb`。
- 不把明文密码、Token、API Key 或数据库连接串写入仓库。凭据只留在主工作树本机 `.env`，由脚本在进程内读取。
- 不执行 `scripts/import_lng_kb_eval.ps1`，它会把评测库覆盖成 105 条基线。
- 侧索引只允许建在评测库。`scripts/build_keyword_mode_index.py` 指向 `lng_kb` 会直接退出，除非人工 `--allow-baseline` 且显式 `OPENGAUSS_DB=lng_kb`；本次没有对生产库建索引。

## 已知保留项

来自 `LNG-021_r2_review.md`，不否定第一刀验收：

- **Low-3**：全量 `858×3` 的 L2+LLM 尚未执行。
- 单问 `output["selection_diagnostics"]` 会随结果进入 A2A Artifact。现有校验不因此失败；合入说明需要备注这个附加键。
- 真复合问 `_merge_compound_parts` 未透传 `selection_diagnostics`。当前数据集 `split_demands=0`，不影响已记录的回退计数。
- `"重点日常"` 会命中 `"点日"`。903 条现行叶子里没有因此单独命中的正文（零独中）。

来自 `LNG-034`：

- 11 条 definition 使现行概念题 exclusive 过滤不再空池回退，gold 不是 definition 的概念题会被丢掉（recall 12 净 −1）。这是检索规则问题，留给 `LNG-035`。
- `question_types` 仍是转换时写死的 `条款规定类`。
- `tests/test_g1_data_contract.py` 的 2 项失败是既有问题：它读被 gitignore 的 `处理文件lng_kb/`，该目录不在工作树里。

来自 `LNG-035`：

- 默认关键词引擎是 BM25，依赖侧索引。目标库没有索引时自动退化为 legacy 打分，不会崩，但没有 BM25 收益；叶子重载后必须重建索引。`LNG-040` 之后这两种退化都会留 `logger.warning`。
- 引用精确率从 `0.2149 / 0.2168` 降到 `0.1992 / 0.1984`，原因是 RRF 去掉 strong 截断后每题引用从 `4.23` 条升到 `4.95` 条，属机械性变化。
- `LNG_KEYWORD_MODE=zh` 保留为可切换模式但不默认（`hit@5` `560 / 621`，是排序问题不是召回问题）。`LNG_FUSION_KEEP_RATIO`、`LNG_KEYWORD_STRUCTURED` 默认关闭，打开都有回退。
- 延迟不能跨臂比较：命中完全相同的三个臂延迟相差一倍以上，机器可用内存约 2.5 GB。
- 合回 `main` 前仍需 Claude Code 独立交叉审查 —— 已由 `LNG-039` 完成。

来自 `LNG-039` / `LNG-040`：

- 审查发现的 2 中危 / 6 低危已在 `LNG-040` 处置（M-1、M-2、L-1、L-3、L-5 修复，L-2 / L-4 收口）；L-6（`bm25` + `legacy` 融合组合、BM25 取数无上限）未处置，仍是配置 / 规模层面的提示。
- `LNG-040` 未改动任何默认开关；858 题 `recall=8` 复跑 `hit@5 = 844`、`qggw02062 = 52/57`，与 `LNG-035` `final_default` 逐题一致。

## 后续待排期（暂停）

等负责人后续指令后再开派，现在不要自行开工：

1. `LNG-035` 剩余项（审查后再排）：`question_type` 守卫、`classify_v2` 分流例外、分词与长度归一化、`scope=v2`、复合问诊断透传。
2. 补跑默认 L2 开启对照。
3. 回答正确率人工抽测。
4. 未见文档盲测与拒答题实跑（方案见 [知识检索评测/lng-035/未见文档盲测与拒答题验证方案.md](知识检索评测/lng-035/未见文档盲测与拒答题验证方案.md)，尚未执行）。
5. 生产库 `lng_kb` 是否建侧索引，需要负责人决定，本次未做。

## 验收命令

工作目录固定为 `G:\orca\workspaces\lng_fastapi\retrieval-foundation-engine`。设置 `PYTHONPATH` 指向该工作树，并设置 `PYTHONDONTWRITEBYTECODE=1`。解释器使用 `G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`。

脱机定向单测（不连库）：

```text
python -m pytest tests/test_convert_team_chunks.py tests/test_load_eval_documents.py tests/test_load_milvus_vectors.py tests/test_load_kb_sql.py tests/test_loader_guards.py -q
```

检索引擎定向单测（不连库）：

```text
python -m pytest tests/test_fusion.py tests/test_retrieval_keyword_mode.py tests/test_keyword_modes.py tests/test_query.py -q
```

全量脱机单测：

```text
python -m pytest -q --deselect tests/test_a2a_postgres_integration.py
```

只读禁缓存评测命令参考（会连评测库；命令本身不含凭据。`--out` 必须是新的本地目录）：

```text
python scripts/run_lng_kb_eval_fresh.py --fresh --l2-mode off --recall-limits 8 12 --out <本地新目录>
```

建侧索引（会写 `lng_kb_eval` 的三张解耦表，不改 `kb.kb_leaf`；先设 `OPENGAUSS_DB=lng_kb_eval`，写口令用环境变量 `OPENGAUSS_PASSWORD` 提供，不进仓库）：

```text
python scripts/build_keyword_mode_index.py --cut bigram
```

提交前另跑 `git diff --check`，确认没有空白错误。
