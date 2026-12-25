效力：历史留痕（未合并实验分支结论），禁止作为现行口径引用

# LNG-109 检索后澄清模型横评

- 来源分支：`sfygy/exp-query-expand-post-clarify-2`
- 来源 commit：`ff01db1`（未合入 `main`）
- 评测日期：2026-12-24
- 数据集版本：同批 Top-5 检索候选，澄清 46 题 + 从干净单轮 432 题按 doc_id 比例抽样 100 题（seed=109），共 146 题；144 题 5 条候选、2 题 3 条
- 结论概要：四个可用模型均未达拦截率 ≥75% 目标（最好 14/46，30.43%），瓶颈在提示词与检索后策略，维持默认关闭。

## 文件

- [post_clarify_model_bench.md](post_clarify_model_bench.md) — 自 `ff01db1` 只读拷回，字节一致

现行口径见 [docs/architecture/评测/](../../../architecture/评测/README.md)。
