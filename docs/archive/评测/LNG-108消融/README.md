效力：历史留痕（未合并实验分支结论），禁止作为现行口径引用

# LNG-108 四臂只读消融评测

- 来源分支：`sfygy/exp-query-expand-post-clarify-2`
- 来源 commit：`420c0d4`（未合入 `main`）
- 评测日期：2026-12-24
- 数据集版本：口语 100 / 原题 100 / 干净单轮 432 / 澄清 46，每臂 678 题
- 结论概要：单开增广引用命中率最高，代价是 P95 由 0.54 秒升至 8.22 秒；两种检索后澄清配置拦截率远低于 75% 目标。两开关维持默认关闭。

## 文件

- [ablation_report.md](ablation_report.md) — 自 `420c0d4` 只读拷回，字节一致

现行口径见 [docs/architecture/评测/](../../../architecture/评测/README.md)。
