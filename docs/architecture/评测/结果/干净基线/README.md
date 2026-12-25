效力：唯一权威基线口径（现行官方评测结果）

# 干净基线评测结果（LNG-107）

## 批次与口径

| 项 | 值 |
| --- | --- |
| 批次日期 | 2026-12-22 |
| 代码基线 | `main@58fe462`（批次运行时 main 的 HEAD） |
| 开关 | 记忆关闭、L2 规划与执行关闭、结论 LLM 关闭 |
| 只读核验 | `PGOPTIONS=-c default_transaction_read_only=on`；运行前后 openGauss 与 Milvus 各 903 条，leaf_id 集合一致 |
| 关联基线批次 | `artifacts/eval/fresh_20261218_133840`（历史对照取自其 `recall_8/details.csv`） |
| 检索参数 | `limit=5`、`recall_limit=8` |

## 指标（以 summary.json 为准）

| 指标 | 全部 432 题 |
| --- | --- |
| Hit@1 | 401/432（92.82%） |
| Hit@3 | 425/432（98.38%） |
| Hit@5 | 428/432（99.07%） |
| MRR@5 | 0.957253 |
| Recall@8 | 430/432（99.54%） |
| 首轮澄清拦截 | 0/46（0%） |

`Hit@K` 为检索命中率（最终去重引用前 K 条是否包含唯一 gold），不是端到端回答正确率；`MRR@5` 为首个命中名次倒数的均值，未命中计 0。

## 文件

- [report.md](report.md)
- [summary.json](summary.json)
- [single_turn_details.csv](single_turn_details.csv)
- [clarify_details.csv](clarify_details.csv)
