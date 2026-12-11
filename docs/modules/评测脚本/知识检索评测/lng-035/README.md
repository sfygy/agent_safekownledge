# LNG-035 阶段 2：通用检索引擎与融合优化

归属 LNG-012 / 事项 14。基于 `LNG-034 @ acb283b`，把关键词检索从字符重叠打分换成可推广的通用引擎，并用纯函数 RRF 替换 15 分硬切换。

## 关联

- 分支：`ygysf/retrieval-foundation-engine`
- 基线：`acb283b6f5886ffd910b254cb0c58a205cff4171`（`LNG-034`）
- 后续：`LNG-039` 独立交叉审查（只读）、`LNG-040` 运维兜底微调（接续 `376fe97`，见下）
- 评测库 / 集合：`lng_kb_eval` / `clause_chunks_eval`，各 903 条

## 文档

- [LNG-035_report.md](LNG-035_report.md)
- [LNG-039_review.md](LNG-039_review.md)：独立只读交叉审查报告（归档副本）
- [未见文档盲测与拒答题验证方案.md](未见文档盲测与拒答题验证方案.md)

## 轻量汇总

- [comparison.json](comparison.json)：消融矩阵与相对 Arm A 的逐题增益 / 回归

大体积产物（`funnel.jsonl`、`details.csv`、原始日志）在 `C:\Users\10650\AppData\Local\Temp\lng035_eval\`，不进仓库。

## LNG-039 独立只读交叉审查

已通过：审查区间 `bd5821d..376fe97`（`LNG-034` + `LNG-035`），结论 **0 高危 / 2 中危 / 6 低危**，满足「无高危阻断即可验收 LNG-035」。报告见 [LNG-039_review.md](LNG-039_review.md)。

- 评测数据对账：仓库 `comparison.json` 与原始产物 0 处不一致。
- 独立复跑：定向 151 passed、入库脚本 41 passed、全量 492 passed + 2 项既有数据缺失失败（`tests/test_g1_data_contract.py` 读被 gitignore 的 `处理文件lng_kb/`）。
- 2 项中危（M-1 / M-2）都是运维 / 部署边界，评测口径下不触发；6 项低危见报告 §3.3。

## LNG-040 运维兜底微调

接续 `LNG-035 @ 376fe97`，按 [LNG-039_review.md](LNG-039_review.md) 的建议落实，不改任何默认开关，不改 23 字段表结构：

| 项 | 处置 |
| --- | --- |
| M-1 侧索引陈旧 / 不可读 | `app/retrieval.py`：侧表抛出数据库异常（含权限不足 `InsufficientPrivilege`）时 `logger.warning` 并退化 legacy；分层检索返回空时，用 PK 索引 `LIMIT 1` 只读检查是否存在 `valid='现行'` 但未被侧表覆盖的 `leaf_id`，发现即 `logger.warning` 并退化 legacy；只有侧表完整覆盖现行叶子时，空结果才作为真实空答案返回 |
| M-2 缺索引静音退化 | 侧索引缺失时 `logger.warning`（含当前 `LNG_KEYWORD_MODE` 与 `scripts/build_keyword_mode_index.py` 提示）；问题无可索引 token 时 `logger.debug` |
| L-1 `LNG_FUSION_RRF_K` 越界 | `app/query.py`：夹紧到 ≥ 1 并告警，非有限数回落默认值，不再抛未捕获 `ValueError` |
| L-3 死导入 | 删除 `app/query.py` 未使用的 `Decimal` / `InvalidOperation` |
| L-5 对账口径 | `build_keyword_mode_index()` 按 `valid = '现行'` 取数，与线上检索 `WHERE leaf.valid = '现行'` 一致，含废止叶子的库也能对账 `kb_leaf_current` |
| L-2 注释与实现一致 | `merge_hits` 注释明确：调用方先过 `filter_vector_hits` 再传入时，`vector_rank` 是门控准入后的向量名次；排序不变 |
| L-4 测试卫生 | 修正 `RetrievalEngineSwitchTest` 类文档；补 M-1 / M-2 退化告警单测、L-1 单测、L-5 单测与默认四开关下的 `PlanExecutor` / `answer_from_hits` 冒烟用例 |

### LNG-040 验证

- 脱机单测（`G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`，`PYTHONDONTWRITEBYTECODE=1`）：定向 8 文件 **159 passed + 32 subtests**，退出码 0；入库脚本 5 文件 **41 passed**，退出码 0；全量 `--deselect tests/test_a2a_postgres_integration.py` **500 passed / 12 skipped / 3 deselected / 110 subtests / 2 failed**，退出码 1，2 项失败仍是既有的 `tests/test_g1_data_contract.py`（读被 gitignore 的 `处理文件lng_kb/`）。
- 858 题复跑（`--fresh --l2-mode off --recall-limits 8`，只读事务，产物在 `C:\Users\10650\AppData\Local\Temp\lng040_eval\`）：`hit@5 = 844/858`、`hit@1 = 783`、`hit@3 = 835`、`MRR = 0.9441`、`recall@K = 851`、`qggw02062 = 52/57`、引用精确率 `0.1992`，与 `LNG-035` 的 `final_default` r8 逐项相同；`details.csv` 的 `returned_leaf_ids` 与 `question_hit` 858 行逐题一致，排序未变。评测全程无退化告警，`lng_kb_eval` 表数据未重建、未修改。

## 合回 `main` 前运维清单（LNG-039 §8.2）

1. **生产库 `lng_kb` 建侧索引**：默认 `LNG_KEYWORD_MODE=bm25` 依赖 `kb.kb_leaf_zh_doc` / `kb.kb_leaf_bm25_stat` / `kb.kb_leaf_bm25_posting`，任何目标库都要先跑 `scripts/build_keyword_mode_index.py`。`LNG-040` 之后不跑会退化 legacy 并留下 `logger.warning`，安全但无 BM25 收益。
2. **叶子重载后必须重建索引**：侧表与 `kb.kb_leaf` 无外键。`leaf_id` 整体变更而索引未重建时，`LNG-040` 之后会 `logger.warning` 并退化 legacy，不再静音丢路径 2；仍需把「重建侧索引」写进叶子重载的运行手册。
3. **只读账号授权**：`sql/kb_readonly.sql` 的 `ALTER DEFAULT PRIVILEGES` 只对执行它的角色生效。上线前需在同一库上用应用账号验证 `SELECT count(*) FROM kb.kb_leaf_bm25_stat` 可用；`LNG-040` 之后权限不足会 `logger.warning` 并退化 legacy，不再整题返回「知识库暂时不可用」。
4. **分词器与评测一致**：评测使用内置 `bigram`。生产环境装了 jieba 时查询与索引必须用同一分词器，否则用 `--cut bigram` 重建索引；换分词器后评测数字不再适用。
5. **默认门控变更的业务确认**：`LNG_VECTOR_GATE_MODE` 默认由 `strict` 改为 `threshold`（余弦 ≥ 0.75），「条款规定类 / 数值参数类 / 物料设备属性类」三类题现在可以引用只被向量召回的叶子。引文仍逐字回查 KingbaseES `valid='现行'`，`unquoted_residue` 仍把关，但引用精确率从 `0.2149` 降到 `0.1992`。业务侧需确认；如需保守，置 `LNG_VECTOR_GATE_MODE=strict`。
