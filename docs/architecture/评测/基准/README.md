效力：现行权威评测基准问题集（现行口径）

# 评测基准问题集

本目录只放现行权威问题集。唯一权威评测结果见 [../结果/干净基线/](../结果/干净基线/README.md)。

## 干净问题表v1

来源 858 题盲筛（筛选未运行评测、未使用命中结果），保留 432 题单轮回归与 46 题首轮澄清。

- [LNG安全问答_干净问题表_v1.xlsx](干净问题表v1/LNG安全问答_干净问题表_v1.xlsx)
- [clean_single_turn.jsonl](干净问题表v1/clean_single_turn.jsonl) — 432 行
- [clean_clarify.jsonl](干净问题表v1/clean_clarify.jsonl) — 46 行
- [说明与统计报告.md](干净问题表v1/说明与统计报告.md)

> **依赖提示**：`干净问题表v1` 依赖 `artifacts/eval/fresh_20261218_133840` 关联 `gold_id`，清理历史跑批时严禁移动或删除该目录。

## 口语改写100题

LNG-096 口语改写题集，原题 100 与口语 100 配对，保留原编号映射。

- [colloquial_100.jsonl](口语改写100题/colloquial_100.jsonl)
- [details.csv](口语改写100题/details.csv)
- [report.md](口语改写100题/report.md) — LNG-096 抽样对照记录（2026-12-20），不作为现行权威评测结果口径
