# LNG-034 阶段 1：入库数据地基

归属 LNG-012 / 事项 14。`block_type -> leaf_type` 映射、`UNIQUE (doc_id, locator)` 对齐、向量输入文本扩展，以及在检索逻辑不变前提下实测「纯数据修对」的净收益。

## 关联

- 分支：`ygysf/retrieval-foundation-engine`
- 基线：`bd5821dcf679bd79d2739623c1eadbbeddcdd72e`（`main`）
- 评测库 / 集合：`lng_kb_eval` / `clause_chunks_eval`，各 903 条

## 文档

- [LNG-034_report.md](LNG-034_report.md)

## 轻量汇总

- [comparison.json](comparison.json)：Arm 0 基线复核、Arm A、Arm B 在 recall 8 / 12 下的指标与逐题差异

大体积产物（`funnel.jsonl`、`details.csv`、向量快照、转换结果）在 `C:\Users\10650\AppData\Local\Temp\lng034_eval\`，不进仓库。

## 结论

- `leaf_type` 修复后 hit@5 为 777 / 784（基线 777 / 785），recall 12 净 −1。
- `doc_name + title_name + locator + text` 向量输入是净回退（772 / 781），已回滚，当前实库停在 Arm A 档位。
- 11 条 definition 让现行概念题 exclusive 过滤不再空池回退，gold 不是 definition 的概念题会被丢掉；修法属于 `LNG-035`。
