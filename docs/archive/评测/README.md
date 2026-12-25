效力：仅供追溯。评测数字以[现行基线](../../architecture/评测/README.md)为准。

# 历史评测与未合并实验

[在研评测](../../modules/评测/README.md)承接评测脚本。旧版执行路径与检索效果已由现行基线取代，金仓分支继承与数据隔离核查已失效。

LNG-105、LNG-108、LNG-109 三件报告分别自 `04dad64`、`420c0d4`、`ff01db1` 只读拷回，拷回时与来源文件字节一致。12-25 重排时另加路径注记。

| 记录 | 来源分支与提交 |
| --- | --- |
| [858 精筛](精筛汇总报告.md)及[处置表](858题_质量精筛与处置建议.xlsx) | main @ 0a2bdcc 归档 |
| [LNG-105](现场演示与AB对比.md) | sfygy/feat-memory-live-demo @ 04dad64 |
| [LNG-108](ablation_report.md) | sfygy/exp-query-expand-post-clarify-2 @ 420c0d4 |
| [LNG-109](post_clarify_model_bench.md) | sfygy/exp-query-expand-post-clarify-2 @ ff01db1 |

## LNG-105 单会话记忆现场演示与 A/B 对比

- 来源分支：`sfygy/feat-memory-live-demo`
- 来源 commit：`04dad64`（未合入 `main`）
- 评测日期：2026-12-22（取自 commit `04dad64` 提交日期）
- 数据集与环境：本地 Docker openGauss 7.0.0，`safeqa.session_turns` 现场 A/B 用例，5 个场景 × 记忆开关 OFF/ON；报告自述基线 `58fe462`
- 结论概要：默认 1200 字节预算偏小，本批 10 条历史全部落在窗口外；临时 8192 后 ON 正确补全 2/2 明确指代，换题、多设备、新会话 3/3 保持原问。未合主线。


## LNG-108 四臂只读消融评测

- 来源分支：`sfygy/exp-query-expand-post-clarify-2`
- 来源 commit：`420c0d4`（未合入 `main`）
- 评测日期：2026-12-24
- 数据集版本：口语 100 / 原题 100 / 干净单轮 432 / 澄清 46，每臂 678 题
- 结论概要：单开增广引用命中率最高，代价是 P95 由 0.54 秒升至 8.22 秒；两种检索后澄清配置拦截率远低于 75% 目标。两开关维持默认关闭。


## LNG-109 检索后澄清模型横评

- 来源分支：`sfygy/exp-query-expand-post-clarify-2`
- 来源 commit：`ff01db1`（未合入 `main`）
- 评测日期：2026-12-24
- 数据集版本：同批 Top-5 检索候选，澄清 46 题 + 从干净单轮 432 题按 doc_id 比例抽样 100 题（seed=109），共 146 题；144 题 5 条候选、2 题 3 条
- 结论概要：四个可用模型均未达拦截率 ≥75% 目标（最好 14/46，30.43%），瓶颈在提示词与检索后策略，维持默认关闭。

## 文件索引

- [858题_质量精筛与处置建议.xlsx](<858题_质量精筛与处置建议.xlsx>)
- [ablation_report.md](<ablation_report.md>)
- [post_clarify_model_bench.md](<post_clarify_model_bench.md>)
- [安全知识问答智能体执行路径与检索效果.md](<安全知识问答智能体执行路径与检索效果.md>)
- [安全知识问答智能体检索执行路径及效果.md](<安全知识问答智能体检索执行路径及效果.md>)
- [核查报告_分支继承与数据隔离.md](<核查报告_分支继承与数据隔离.md>)
- [现场演示与AB对比.md](<现场演示与AB对比.md>)
- [精筛汇总报告.md](<精筛汇总报告.md>)
