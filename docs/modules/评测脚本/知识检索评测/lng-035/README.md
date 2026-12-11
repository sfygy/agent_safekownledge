# LNG-035 阶段 2：通用检索引擎与融合优化

归属 LNG-012 / 事项 14。基于 `LNG-034 @ acb283b`，把关键词检索从字符重叠打分换成可推广的通用引擎，并用纯函数 RRF 替换 15 分硬切换。

## 关联

- 分支：`ygysf/retrieval-foundation-engine`
- 基线：`acb283b6f5886ffd910b254cb0c58a205cff4171`（`LNG-034`）
- 评测库 / 集合：`lng_kb_eval` / `clause_chunks_eval`，各 903 条

## 文档

- [LNG-035_report.md](LNG-035_report.md)
- [未见文档盲测与拒答题验证方案.md](未见文档盲测与拒答题验证方案.md)

## 轻量汇总

- [comparison.json](comparison.json)：消融矩阵与相对 Arm A 的逐题增益 / 回归

大体积产物（`funnel.jsonl`、`details.csv`、原始日志）在 `C:\Users\10650\AppData\Local\Temp\lng035_eval\`，不进仓库。
