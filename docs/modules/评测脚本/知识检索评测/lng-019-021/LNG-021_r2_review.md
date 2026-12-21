# LNG-021 第 2 轮独立只读复审（对照 LNG-020 修复 / LNG-019）

- 审查任务：LNG-021 第 2 轮（归属 LNG-012 / 事项 14）
- 审查对象：`G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90` 上未提交修复，以及 `C:\Users\10650\AppData\Local\Temp\lng020_eval_r2\` 实跑产物
- 对照：首轮审查 `C:\Users\10650\AppData\Local\Temp\lng020_eval\LNG-021_review.md`（0 High / 2 Medium / 3 Low）；修复说明 `C:\Users\10650\AppData\Local\Temp\lng020_eval_r2\LNG-020_fix_report.md`；设计 `C:\Users\10650\AppData\Local\Temp\lng019_design\LNG-019_design.md`
- 基线：`180677add6d7aac3f69a8fcee073a3a29eec4e50`（`180677a`）
- 审查方式：只读。未改两个工作树，未暂存、未提交、未推送，未写 Kingbase / Milvus，未跑全量 L2+LLM `858×3`，未调用 ZCode / Codex / OCR / DeepSeek / Claude Code。仅新增本文件。

## 1. 总体结论

**高危 0、中危 0、低危 1。L2-off 第一刀可以正式验收。**

首轮 Medium-1（`_CN_NUMERIC` 的 `*` 假阳性）和 Medium-2（诊断全局量并发串题）已在当前工作树中修复，并经本轮独立复跑确认。Low-1（库存 SQL 未滤现行）和 Low-2（`plan_source` 笼统回落）已在评测脚本中修复，且与 `r2` 产物一致。仍保留 **Low-3**：全量 L2+LLM `858×3` 本轮未跑。`777 / 785 / 788` 只证明 `--l2-mode off` 的禁缓存实跑，不能写成生产默认 L2 开启已验证。

相对首轮 `lng020_eval`，本轮 `r2` 的 hit@1/3/5、MRR、Recall@K、准入存活、回退计数、vs714 新增/回归、qggw02062 均为 **Δ=0**。回归仍为 0。

## 2. 工作树边界

### 2.1 新工作树 `retrieval-accuracy-90`

| 项 | 本轮实测 | 结论 |
| --- | --- | --- |
| 分支 | `sfygy/retrieval-accuracy-90` | 符合 |
| `git rev-parse HEAD` | `180677add6d7aac3f69a8fcee073a3a29eec4e50` | 符合，未提交 |
| 暂存区 | `git diff --cached --name-only` 空 | 符合 |
| `git diff --check` | 无输出 | 符合 |
| 已跟踪 diff | `app/query.py`、`tests/test_l2_gate_e.py`、`tests/test_query.py`、`tests/test_question_pipeline.py`（`git diff --stat`：4 files, +422 / −32） | 白名单内 |
| 未跟踪脚本 | `scripts/run_lng_kb_eval_fresh.py` | 白名单第 5 项 |

`git status --porcelain -uall` 除此以外只有下面 5 份未跟踪文档，没有第 6 份代码或数据文件：

- `LNG-019_design.md`
- `LNG-019_review.md`
- `LNG-020_report.md`
- `LNG-021_review.md`
- `LNG-020_fix_report.md`

这 5 份都未暂存、未提交。按任务说明，它们是恢复工作树时置入的文档副本，不记为代码越界。未跟踪脚本不在 `git diff --check` 范围内；本轮另对白名单 5 个文件做了行尾空格和冲突标记扫描，均为 0。

### 2.2 主工作树 `G:\实习工作\lng_fastapi`

| 项 | 本轮实测 |
| --- | --- |
| 分支 / HEAD | `main` / `180677add6d7aac3f69a8fcee073a3a29eec4e50` |
| 暂存区 | 空 |
| `git status -sb` | 仍是原 6 项：`M .env.example`、`M Dockerfile`、`M artifacts/l1/gate_d2_sse_capture.json`；`?? README.md`、`?? docs/architecture/金仓使用说明/`、`?? docs/modules/评测脚本/知识检索评测/提升准确率检查报告.md` |

本轮没有写入该树。本地时间戳：`.env.example`、`Dockerfile` 为 2026-12-10 11:22，`README.md` 为 2026-12-10 13:48，金仓说明为 2026-12-08，评测检查报告为 2026-12-09，SSE 捕获为 2026-12-07。`r2` 库存时间是 `2026-12-10T09:45:52Z` 至 `09:55:23Z`。这些脏文件的时间早于该次实跑窗口，路径集合与首轮审查记录的 6 项一致。本轮没有修复前的内容哈希，因此不断言这 6 项相对首轮审查时刻逐字节未变；按路径集合、HEAD 和时间戳，它们没有被本次修复实跑或本轮复审改写。

## 3. Medium-1：`_CN_NUMERIC` 假阳性

位置：`app/query.py` 第 95–103 行、`has_numeric_expression` 第 131–135 行。

阈值分支已从「界词 + 零个或多个中文数字」改为「界词 + 至少一枚中文数字或阿拉伯数字」：

```text
(?:至少|不少于|不低于|不超过|不高于|不大于|不小于|不得少于|不得超过|不多于|最少|最多|最长|最短)
(?:[中文数字字符]|\d)+
```

本轮用当前工作树的函数直接调用，指定反例均为 `False`，设计内的合法表达式均为 `True`：

| 文本 | 结果 |
| --- | --- |
| 至少应当满足下列要求 | False |
| 最长停工时间另行规定 | False |
| 主要工艺处理系统包括储罐和泵。 | False |
| 不得少于 / 最多参见附录 / 下一步措施 / 安全第一 / 完成验收 / 百分之 / 最短路径另行规定 | False |
| 每年至少进行一次全面检测、不得低于百分之二十、19.5%、至少十日、不少于百分之五、最长两年、每年两次、百分之二十、三成、每两年、不得少于三次、不超过五日、最短三日、十二天、五年检 | True |
| 至少 10 日（界词与数字之间有空格） | True，靠阿拉伯数字分支，不是靠零宽度界词 |

单测不是空断言：`tests/test_query.py` 的 `test_numeric_chinese_frequency_is_recognized` 同时断言上述正例和两个指定反例；`tests/test_question_pipeline.py` 的 `test_chinese_numeric_expression_keeps_yearly_leaf` 再次断言两个反例为 False，并检查「每年」叶子入选、`fallback_fired == []`。

现行 903 条评测叶子中，去掉含阿拉伯数字的正文后，没有「点」起头的短单位命中，也没有单独靠「成」字命中的叶子。因此下面两条只作残留观察，不升格为缺陷：

- 「重点日常」会被「点日」配上，因为字符类含「点」、单位含「日」。当前评测叶子没有靠这一条单独进数值池的正文。
- 「三立方米」为 False。「米」不在 LNG-019 §4.2 列出的年/月/日/次/级这一组里；带阿拉伯数字的同类正文仍会命中。
- 「一次性」为 True，因为配上了设计里的「一次」，不是界词零宽度回潮。

Medium-1 按指定反例和合法频次/比例表达式，判定为已修复。

## 4. Medium-2：并发串题与 `selection_diagnostics`

### 4.1 实现

- `app/query.py` 第 109–128 行：模块级可变 dict 改为 `ContextVar`。`get_last_select_diagnostics()` 返回浅拷贝，并单独复制 `fallback_fired` 与 `chosen_leaf_ids`。
- `select_citations` 第 506–513 行：每次 `set` 一份新 dict，不再 `clear` 后就地 `update`。
- `answer_from_hits` 第 749–777 行：三个知识问答出口（无引用、话术残留、正常引用）都把快照放进 `output["selection_diagnostics"]`。越界出口在 `select_citations` 之前返回，不带该键。
- 评测脚本 `answer_one` 先读返回值里的诊断，缺省才读 `get_last_select_diagnostics()`。

### 4.2 新增并发单测是否可信

`tests/test_query.py` `test_select_diagnostics_are_isolated_across_threads`（约第 475–539 行）做了这些事，而不是恒真断言：

- 20 个概念线程与 20 个数值线程，`Barrier(40)` 后同时进入 `select_citations`。
- 每个线程检查本次返回的 `leaf_id`，以及本线程立刻读到的 `chosen_leaf_ids`、`fallback_fired` 是否分别等于 `exclusive_clause` / `numeric_all` 那一组。
- 任一不一致都进入 `errors`，最后 `assertEqual(errors, [])`。

这能抓住首轮那种共享 dict 在 `clear/update` 与读取之间被别的线程改写的失败。它没有在 `join` 之后再检查 `is_alive()`；对这个纯内存函数，线程若没跑完会卡在 Barrier 并记入异常。本轮另外独立跑了 40 线程，其中一半在 `select_citations` 和读取之间 `sleep(0.01)`，并同时检查 `answer_from_hits` 返回体里的诊断。结果：**0/40 串题，0 个线程仍存活**。篡改返回拷贝里的 `fallback_fired` 不会写回 ContextVar。

跨线程交接也核对过：工作线程调用 `answer_from_hits` 之后，主线程的 `get_last_select_diagnostics()` 仍是 `{}`，返回体里的快照是 `exclusive_clause` / `clause-only`。这正是把快照放进返回值的原因：ContextVar 不出工作线程，返回值可以。

### 4.3 是否违背 L1/L2 协议、Validator 或 A2A 键集

**不违背，不记缺陷。** 依据：

- L2 Validator 的 `extra="forbid"` 在 `app/l2/models.py` 的计划模型上，约束的是 `TaskPlan`，不校验问答 `output`。
- A2A `Part.data` 的类型是 `dict[str, Any]`。`Artifact` 的 `extra="ignore"` 只忽略 Artifact 自身的未知字段，不会剥掉 `data.output` 里面的键，也不会因此校验失败。`app/a2a/adapter.py` 的 `_adapt_result` 把 `output` 原样放进工人 Artifact。
- 全库测试没有对 `output.keys()` 做全等断言。现有断言读的是 `answer_status`、`citations`、`conflicts`、`paths_used`、`ontology`、`sub_questions` 等具体键。
- `ontology`、`sub_questions`、`conclusion` 本来就是后加到同一份 `output` 上的附加键。`selection_diagnostics` 与它们同类。

副作用需要在合入说明里写一句：单问知识答案的工人结果 `output` 会多这个内部漏斗键。阅读方按已知键取值不会被它改变 `answer_status` 或引用。本轮 `test_l2_executor`、`test_conclude` 以及下面的 74 项定向测试没有因此失败。

复合问有一个未升格的缺口：`_merge_compound_parts`（约第 1050–1058 行）重建 `output` 时不复制 `selection_diagnostics`。本轮用 L2 关闭、注入检索的复合问实测，合并结果没有该键，调用线程上的 ContextVar 也是 `{}`（图节点里的写入不会回到调用方）。评测脚本因此会把这种题的 `fallback_fired` 记成空。用 `split_demands` 扫 `recall_8/details.csv` 的 858 题，**真正拆成多个需求的是 0 题**。本轮 46 条回退标记都落在仍携带该字段的单问结果上，所以 `44+2` 没有被这个缺口改写。以后评测集里出现真复合问时，漏斗会漏记，建议下一刀把各子问快照并进合并结果。这不否定本刀。

## 5. Low-1 / Low-2（评测脚本）

### 5.1 Low-1 已修复

`scripts/run_lng_kb_eval_fresh.py` `inventory_leaf_ids`：

- 现行集合：`SELECT leaf_id FROM kb.kb_leaf WHERE valid = '现行'`
- 总行：`SELECT COUNT(*) AS n FROM kb.kb_leaf`
- 两者都要等于 903，且现行 ID 集合等于 Milvus 集合，否则 `SystemExit`
- 进程仍设置 `PGOPTIONS=-c default_transaction_read_only=on`，并拒绝生产库名

`inventory_before.json`、`inventory_after.json` 以及 `comparison.json` 内嵌的前后库存都是：总行 903、现行 903、Milvus 903、`leaf_id_sets_match=true`。本轮没有再连库，避免任何写入；库存结论来自这些已落盘的只读产物。

### 5.2 Low-2 在 off 与缺省回落上都合理

`_PlanCaptureReporter.bind_l2_plan` 读取 `plan.plan_source`（枚举则取 `.value`）。本轮用 `PlanSource.LLM` / `RULE_FALLBACK` 调用，得到 `llm` 与 `rule_fallback`，`fallback_reason` 为 `planner_unavailable`。`publish_l2_replan` 会转到同一次提取，补充计划会覆盖为后一份来源。

`answer_one` 只在 L2 planner 开启时把这个 reporter 当作 `l1` 传入。`answer_question` 在发布计划时调用 `bind_l2_plan`。脚本取值顺序是：`output.plan_source`，否则 reporter 捕获值，再否则按状态回落：

- `answer_status=out_of_scope` → `out_of_scope`
- L2 开启但两边都没有来源 → `l2_enabled`
- L2 关闭 → `l1_graph`

`r2` 的 `comparison.json` 是 `l2_mode=off`，planner/executor 都是 false。三档 `details.csv` 与 `funnel.jsonl` 都是 `l1_graph` × 855、`out_of_scope` × 3。这与「关闭 L2 时不应再写成笼统的 `l2_enabled`」一致。`l2_enabled` 只留在「L2 开着、但计划没有发布出来」的缺省，不再是烟测的唯一标签。本轮按任务没有重跑 L2 烟测，因此没有新的 `llm` / `rule_fallback` 实跑漏斗文件；捕获函数本身已用枚举核对。

## 6. 独立复跑与 `r2` 对账

### 6.1 单测

工作目录 `G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90`，`PYTHONPATH` 指向该树，`PYTHONDONTWRITEBYTECODE=1`，解释器 `G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`。

```text
python -m unittest tests.test_query tests.test_l2_gate_e tests.test_question_pipeline tests.test_l2_validator
Ran 74 tests in 0.857s
OK
```

日志里的 `ValueError: dictionary update sequence element #0 has length 1` 来自 `tests.test_l2_gate_e` 故意送入的坏 replan 候选，对应用例结果仍是通过，最后是 OK。

另跑与 `answer_from_hits` / `output` 结构相关、且不访问外网的模块：`tests.test_l2_executor`、`tests.test_conclude` 全部通过。`tests.test_agent_graph` 在同一轮里有 1 个失败：`test_three_paths_run_together` 看到 keyword/ontology/vector 各 2 次。工作树没有 `.env`，`app/config.py` 的 `DEFAULT_L2_PLANNER_ENABLED` 与 `DEFAULT_L2_EXECUTOR_ENABLED` 都是已提交的 `True`（不在本刀 diff 里）。默认因此走 L2 executor，首轮检索之后证据不足会再规划并再检索一次。把这两个开关显式设为 false 后，同一用例通过。这不是本轮 `selection_diagnostics` 引入的回归。

### 6.2 产物对账

`comparison.json`、三档 `summary.json`、`details.csv` 的 `question_hit` 求和、`funnel.jsonl` 计数，彼此一致，并与首轮 `lng020_eval/comparison.json` 的对应指标 Δ=0。

| recall | hit@1 | hit@3 | hit@5 | MRR | Recall@K | 准入 | 回退 | vs714 新增/回归 | qggw02062 | 状态 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| 8 | 683 | 763 | **777** | 0.8412975913 | 848 | 810 | exclusive_clause 44 + negation_all 2 | 63 / 0 | 41/57 | answered 855，out_of_scope 3 |
| 12 | 690 | 771 | **785** | 0.8502331002 | 851 | 823 | 同上 | 71 / 0 | 41/57 | 同上 |
| 15 | 692 | 774 | **788** | 0.8529526030 | 854 | 829 | 同上 | 74 / 0 | 41/57 | 同上 |

每档 `funnel.jsonl` 858 行，`plan_source` 为 `l1_graph` 855 + `out_of_scope` 3，没有 `numeric_all`。`regressed` 三档都是空列表。`run_full.log` 是 UTF-16（PowerShell 重定向）。三档都有 `progress: 858, total: 858`，文件以 `runs: ["8","12","15"]` 结束，没有 Python Traceback。开头的 `NativeCommandError` 是 PowerShell 把嵌入模型加载的 stderr 包了一层，运行本身完成了。

`numeric_all` 仍为 0：收紧假阳性之后，数值池仍经常因为其他候选带有真数值表达式而不是空池。这与首轮对「池非空不回退」的判断一致，主表没有回归。

## 7. 缺陷清单

### High

无。

### Medium

无。Medium-1、Medium-2 均已修复并复验。

### Low

#### Low-3：全量 L2+LLM 858×3 仍未跑（验收口径，不是本刀代码回潮）

- 第一刀对照策略就是 L2-off。`r2` 如实写成 `l2_mode=off`。
- 生产默认常开 L2。777 相对 90% 线的余量只有 4 题，rewrite 方差可能吃掉这条线。
- 本任务禁止本轮跑这组。正式验收 L2-off 第一刀时必须保留这句话：这组数字不是默认 L2 开启的验收结果。

### 未计入缺陷的残留

1. 真复合问的合并结果不带 `selection_diagnostics`，调用方 ContextVar 也读不到图内写入。本数据集 `split_demands` 为 0，不影响 44+2。
2. 「重点日常」仍可能被「点日」配成数值表达式。现行 903 条叶子里没有因此单独命中的非阿拉伯数字正文。
3. `selection_diagnostics` 会随单问工人结果进入 A2A Artifact。现有校验和测试不拒绝它。合入说明应写明这个附加键。

## 8. 提交前清理建议

提交白名单时只加入这 5 项：`app/query.py`、`tests/test_query.py`、`tests/test_l2_gate_e.py`、`tests/test_question_pipeline.py`、`scripts/run_lng_kb_eval_fresh.py`。

不要把工作树根目录这 5 份未跟踪副本加进提交：`LNG-019_design.md`、`LNG-019_review.md`、`LNG-020_report.md`、`LNG-021_review.md`、`LNG-020_fix_report.md`。它们应留在 Temp 审查目录，或在提交前从工作树删掉。

不要触碰 `G:\实习工作\lng_fastapi` 上原有的 6 项脏文件，也不要在本刀提交里带上它们。

## 9. 验收结论

| 项 | 结果 |
| --- | --- |
| 高危 | 0 |
| 中危 | 0 |
| 低危 | 1（仅 Low-3：全量 L2+LLM 858×3 未跑） |
| 工作树 | `sfygy/retrieval-accuracy-90` @ `180677a`，暂存区空，代码改动止于白名单 5 文件；另有 5 份未跟踪文档待提交前清理 |
| 主树 | `main` @ `180677a`，仍为原 6 项脏文件 |
| L2-off 第一刀 | **可以正式验收** |
| 不得外推 | 不得把 777/785/788 写成生产默认 L2 开启已验证 |

本轮未修改任何工作树文件，未覆盖 `lng020_eval` 与 `lng020_eval_r2` 的既有报告和数据，只新增本审查报告。
