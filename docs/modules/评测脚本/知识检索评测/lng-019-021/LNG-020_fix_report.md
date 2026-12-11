# LNG-020 修复复测报告（对照 LNG-021：清零 2 Medium + 脚本 2 Low）

- 工作树：`G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90`
- 分支：`sfygy/retrieval-accuracy-90`
- HEAD：`180677add6d7aac3f69a8fcee073a3a29eec4e50`（未提交）
- 首轮产物未覆盖：仍保留 `C:\Users\10650\AppData\Local\Temp\lng020_eval\` 与 `LNG-021_review.md`
- 本轮输出：`C:\Users\10650\AppData\Local\Temp\lng020_eval_r2\`

## 1. 修复内容

### Medium-1：`_CN_NUMERIC` 假阳性

- 将「至少/不少于/…/最长/最短」后的量词由 `*` 改为至少一枚中文数字或阿拉伯数字：`(?:[{_CN_NUMERIC_CHARS}]|\d)+`
- 反例现为 False：`至少应当满足下列要求`、`最长停工时间另行规定`
- 正例仍为 True：`至少十日`、`不少于百分之五`、`最长两年`、`每年两次`、`百分之二十`、阿拉伯数字句

### Medium-2：诊断侧写并发串题

- 模块级可变 `_LAST_SELECT_DIAGNOSTICS.clear/update` 改为 `contextvars.ContextVar` + `get_last_select_diagnostics()` 只读拷贝
- 每次 `select_citations` 写入**全新** dict 快照
- `answer_from_hits` 额外把快照挂到 `output["selection_diagnostics"]`，避免 LangGraph 工作线程写 ContextVar 后主线程读空
- 评测脚本优先读返回值内诊断，再回落 `get_last_select_diagnostics()`
- 新增 40 线程交错并发单测：零串题

### Low-1 / Low-2（仅脚本）

- inventory：`WHERE valid='现行'`，同时记录 `kingbase_total_rows` 与 `kingbase_current_count`
- L2 开启时用 `_PlanCaptureReporter.bind_l2_plan` 提取真实 `plan_source` / `fallback_reason`（llm / rule_fallback）；仅缺失时才回落标注
- **Low-3 全量 L2+LLM 858×3：本轮未跑**

## 2. 自测

```text
cd G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90
set PYTHONPATH=G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90
set PYTHONDONTWRITEBYTECODE=1
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -m unittest ^
  tests.test_query tests.test_l2_gate_e tests.test_question_pipeline tests.test_l2_validator -v
# Ran 74 tests — OK
git diff --check   # 无输出
```

`git status -sb` 仅白名单 5 项；暂存区空；主树 `G:\实习工作\lng_fastapi` 仍为原 6 项脏文件、HEAD 同基线。

## 3. r2 禁缓存实跑（`--fresh --l2-mode off`，输出 `lng020_eval_r2`）

库存跑前/跑后：Kingbase 总行 903、现行 903，Milvus 903，ID 集合一致。

| recall | hit@1 | hit@3 | hit@5 | MRR | Recall@K | 准入 | fallback | vs714 新增/回归 | qggw02062 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| 8 | 683 | 763 | **777** | 0.8413 | 848 | 810 | exclusive 44 + negation 2 + numeric **0** | 63 / 0 | 41/57 |
| 12 | 690 | 771 | **785** | 0.8502 | 851 | 823 | 同上 | 71 / 0 | 41/57 |
| 15 | 692 | 774 | **788** | 0.8530 | 854 | 829 | 同上 | 74 / 0 | 41/57 |

相对首轮 `lng020_eval`（777/785/788）：**hit@1/3/5、MRR、Recall@K、vs714、qggw02062 完全一致（Δ=0）**。  
`numeric_all` 仍为 0：收紧假阳性后，数值题池仍常因其他候选带真数值表达式而非空，与审查对「池非空不回退」的机制判断一致；主表未回归。

漏斗已恢复可观测（`selection_diagnostics` 回传）；`funnel.jsonl` 中 exclusive/negation 标记合计 46 次/档，与 Counter 44+2 一致。

## 4. 残留

- 全量 L2+LLM 858×3 仍未跑（Low-3，按任务本轮禁止）
- 工作树保持未提交，供后续审查/合入决策
