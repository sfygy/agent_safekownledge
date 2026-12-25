效力：历史留痕（未合并实验分支结论），禁止作为现行口径引用

# LNG-105 单会话记忆现场演示与 A/B 对比

- 来源分支：`sfygy/feat-memory-live-demo`
- 来源 commit：`04dad64`（未合入 `main`）
- 评测日期：2026-12-22（取自 commit `04dad64` 提交日期）
- 数据集与环境：本地 Docker openGauss 7.0.0，`safeqa.session_turns` 现场 A/B 用例，5 个场景 × 记忆开关 OFF/ON；报告自述基线 `58fe462`
- 结论概要：默认 1200 字节预算偏小，本批 10 条历史全部落在窗口外；临时 8192 后 ON 正确补全 2/2 明确指代，换题、多设备、新会话 3/3 保持原问。未合主线。

## 文件

- [现场演示与AB对比.md](现场演示与AB对比.md) — 自 `04dad64` 只读拷回，字节一致

现行口径见 [docs/architecture/评测/](../../../architecture/评测/README.md)。
