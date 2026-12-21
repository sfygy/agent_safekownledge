# LNG-021 独立只读审查报告（对照 LNG-020 / LNG-019）

- 审查任务：LNG-021（归属 LNG-012 / 事项 14）
- 审查对象：`G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90` 上 LNG-020 未提交改动与 `C:\Users\10650\AppData\Local\Temp\lng020_eval\` 实跑产物
- 基线约定：`180677add6d7aac3f69a8fcee073a3a29eec4e50`（`180677a`）
- 审查方式：只读；未改任何工作树/库表；未覆盖 LNG-020 产物；仅新增本文件
- 审查工具：Cursor 本机只读核查 + 独立单测复跑；未调用 ZCode / OCR / DeepSeek / Codex

## 1. 总体结论

**可以有条件验收 LNG-020 第一刀（L2-off、禁缓存 8/12/15 实跑口径）。**

依据：

1. 工作树边界与白名单成立：HEAD=`180677a`，暂存区空，脏文件仅白名单 5 项；主树仍为原 6 项脏文件且 HEAD 同基线。
2. `app/query.py` 三处空池回退、否定话术修正、`recall_limit`、现行排序/`_STRONG_KEYWORD_SCORE=15` 与红线（Validator / L1 / Kingbase `valid='现行'` 回查）总体符合 LNG-019 §7.1/§7.2/§8。
3. 实跑数字与 `comparison.json` / 分档 `summary.json` / funnel 对账一致：hit@5 = **777 / 785 / 788**，回归 **0**，`fallback_fired` = 44+2+0，qggw02062 = 41/57。
4. 独立复跑定向单测 **57/57 OK**，`git diff --check` 通过；补充 `tests.test_l2_validator` 16/16 OK。

但存在 **0 个 High、2 个 Medium、3 个 Low** 缺陷/残留。Medium 不否定第一刀 L2-off 数字交付，但**建议在合入主线或进入下一刀前修复**；全量 L2+LLM 仍属未完成验收项，不能把 777 写成「生产默认 L2-on 已验证」。

**验收建议**：按「阶段 A 第一刀 / L2-off 实跑」**有条件通过**；若协调方要求「零 Medium」才合入，则退回修正则与侧写后再审。

## 2. 工作树边界与基线核对

### 2.1 新工作树 `retrieval-accuracy-90`

| 项 | 审查实测 | 是否符合 |
| --- | --- | --- |
| 分支 | `sfygy/retrieval-accuracy-90` | 是 |
| `git rev-parse HEAD` | `180677add6d7aac3f69a8fcee073a3a29eec4e50` | 是 |
| 暂存区 | `git diff --cached` 空 | 是 |
| `git status --porcelain` | `M app/query.py`；`M tests/test_l2_gate_e.py`；`M tests/test_query.py`；`M tests/test_question_pipeline.py`；`?? scripts/run_lng_kb_eval_fresh.py` | 是（恰为白名单） |

相对 HEAD 的 diff 统计（已跟踪文件）：`app/query.py` +118/−若干；三份测试 +230 行量级；脚本为未跟踪新建。

### 2.2 明确未改（抽检）

| 路径 | 结果 |
| --- | --- |
| `app/retrieval.py` | 相对 HEAD 无 diff；仍含 `valid = '现行'` 与 Milvus→`fetch_leaves` 回查 |
| `app/question_pipeline.py` | 无 diff |
| `app/l2/executor.py` | 无 diff |
| `app/leaf_schema.py` | 无 diff |
| 转换脚本 / 归档目录 | 无本刀改动迹象 |

未改符号抽检（diff 未触及定义体逻辑）：`classify_query`、`_VECTOR_RECALL_ONLY`、`_STRONG_KEYWORD_SCORE = 15`、`_rank_key`；未见新增 `equipment_control`。

### 2.3 主工作树 `G:\实习工作\lng_fastapi`

| 项 | 审查实测 |
| --- | --- |
| HEAD | `180677add6d7aac3f69a8fcee073a3a29eec4e50` |
| 脏文件 | 仍为原 6 项：`M .env.example` / `Dockerfile` / `artifacts/l1/gate_d2_sse_capture.json`；`?? README.md` / `docs/architecture/金仓使用说明/` / `docs/modules/评测脚本/知识检索评测/提升准确率检查报告.md` |

### 2.4 附带只读：`lng_fastapi-a2a-v1`

本审查未修改该树。其自身另有未提交改动（与 LNG-020 白名单无关），不纳入本刀验收范围。

## 3. `app/query.py` 逐项审查

### 3.1 三处空池回退（符合 LNG-019 §4.1）

位置：`select_citations` 约 `app/query.py:399-490`。

| 回退 | 机制 | 证据 |
| --- | --- | --- |
| 约束空池 | 约束过滤为空则保留过滤前 `incoming`，记 `constraint` | `:420-425` |
| 否定 | `named shall_not` → 任意 `shall_not` → 主题提及 → 全部；对应 `negation_*` | `:427-442` |
| 专属 definition/case | 优先专属 → `clause`（`exclusive_clause`）→ 全部（`exclusive_all`） | `:444-461` |
| 数值 | 完整限值 → `has_numeric_expression` → 全部（`numeric_all`） | `:462-471` |

排序仍先 `_locator_key` 再 `_rank_key`，强命中截断仍为 `keyword_score >= 15`（`:476-479`），符合「第一刀不改排序」。

### 3.2 否定话术

`answer_from_hits`（`:725-730`）在空引用时**不再**因 `negation_topic` 输出「库中没有该事项的禁止或豁免条款」，统一走 `_not_found_speech`。与 §4.1「禁止在没有 shall_not 时继续说禁止/豁免」一致。单测：`tests/test_question_pipeline.py` `test_negation_keeps_only_the_same_prohibition`。

### 3.3 `has_numeric_expression`（部分符合 §4.2，见 Medium-1）

- 阿拉伯数字：`_ARABIC_DIGIT`（`:100,106-110`）
- 中文频次/比例：`_CN_NUMERIC`（`:91-98`）覆盖「每年 / 百分之 / ×成 / 中文数+单位」等设计点
- 正向例：「每年…」「百分之二十」「19.5%」为 True；无数字普通句为 False（单测覆盖）

**问题**：阈值分支 `(?:至少|不少于|…|最长|最短)[{_CN_NUMERIC_CHARS}]*` 使用 `*`，允许**零个**中文数字，导致「至少应当满足下列要求」「最长停工时间另行规定」等被判为数值表达式（见 §5 Medium-1）。

### 3.4 `answer_question(..., recall_limit=None)`

位置：`:1063-1127`。

- 默认：`recall = max(bounded, _RECALL_FLOOR)`（`_RECALL_FLOOR=8`），与设计「默认仍为 8」一致
- 显式传入：`recall = max(1, int(recall_limit))`
- L1 路径 `_answer_without_l2_plan(..., recall=recall)` 与 L2 路径 `_answer_knowledge_with_l2_attempts(..., recall=recall)` 均传入
- 单测：`test_recall_limit_is_passed_to_searches`（默认 8 / 显式 15）；`test_recall_limit_reaches_l2_executor_searches`（L2 下 12）

### 3.5 `_LAST_SELECT_DIAGNOSTICS` 全局侧写（Medium-2）

位置：`:102-103`、`:481-489`；评测读取：`scripts/run_lng_kb_eval_fresh.py` `answer_one` 约 `:258-259`。

机制：模块级可变 dict，每次 `select_citations` `clear()` + `update()`。

可验证并发证据（本审查构造 40 线程交错调用概念回退 vs 数值回退）：

- 返回的 `chosen` 本身正确
- 但随后读取的 `_LAST_SELECT_DIAGNOSTICS` 出现 **21/40** 串题（`chosen_leaf_ids` / `fallback_fired` 与本次返回不一致）

生产相关路径：`app/l2/executor.py` `:929-936` 对多 knowledge step 使用 `ThreadPoolExecutor`；最终 `answer_from_hits`→`select_citations` 可并行，侧写会竞态。

影响分级：

- **答案正文/引用**：不受该全局变量污染（返回值是局部的）→ 非 High
- **漏斗/`fallback_fired` 观测**：L2 并行或同进程多请求下不可信 → Medium
- **LNG-020 主表**：`--l2-mode off` 且顺序单题，侧写与主数字一致，本轮 44/2 与 funnel 对账通过

### 3.6 红线守住情况

| 红线 | 结论 | 证据 |
| --- | --- | --- |
| 不绕过 L2 Validator | 是（评测只调 `answer_question`） | 脚本 docstring 与 `answer_one` |
| L1 回退仍可用 | 是（未改 executor / validator） | 无 diff；L2 相关单测仍过 |
| 引用正文来自 Kingbase `valid='现行'` | 是 | `retrieval.search_vectors` 只取 id 再 `fetch_leaves`；SQL 含 `valid = '现行'`；抽检见 §4.3 |
| 第一刀不改向量门/题型守卫/SQL LIMIT | 是 | retrieval/pipeline 无 diff；`_VECTOR_RECALL_ONLY` 未改 |

## 4. 评测脚本与实跑证据

### 4.1 `scripts/run_lng_kb_eval_fresh.py`

| 检查项 | 结论 |
| --- | --- |
| 只走 `answer_question` | 是（`:226-234`）；对 `search_*` 仅包装记漏斗，不直接打分 |
| 断言 `OPENGAUSS_DB=lng_kb_eval` / `MILVUS_COLLECTION=clause_chunks_eval` | 是（`:76-85`），并拒绝生产名 |
| `PGOPTIONS=-c default_transaction_read_only=on` | 是（`:67`） |
| 读主树 `.env` 且不落盘密钥 | `setdefault` 载入（`:49-63`）；输出仅为指标/漏斗 |
| 不覆盖 2026-12-07 归档 | 默认写出 `Temp\lng020_eval`；归档只读 `details.csv` 取 714 集合 |
| `--fresh` 强制 | 非 inventory-only 时无 `--fresh` 则退出（`:570-571`） |
| L2 口径 | `--l2-mode off/on/env`；全量对照用 off |

### 4.2 数字对账表（审查重读产物）

| 指标 | LNG-020 报告 | `comparison.json` / summary | 审查结论 |
| --- | ---: | ---: | --- |
| hit@5 @8/12/15 | 777 / 785 / 788 | 777 / 785 / 788 | 一致 |
| MRR | 0.8413 / 0.8502 / 0.8530 | 同左（浮点） | 一致 |
| Recall@K | 848 / 851 / 854 | 同左 | 一致 |
| 准入存活 | 810 / 823 / 829 | 同左 | 一致 |
| 知识题 answered / 分流 | 855 / 3 | 同左；`not_found=0` | 一致 |
| fallback | exclusive 44 + negation 2 + numeric 0 | funnel Counter 同左 | 一致 |
| vs714 新增/回归 | 63/0，71/0，74/0 | 同左；regressed=[] | 一致 |
| qggw02062 | 41/57 | 同左 | 一致 |
| 库存 | 903/903 前后一致 | inventory_before/after + comparison | 一致 |

`run_full.log` 可见 858 题分档进度行，与全量实跑一致。

### 4.3 Kingbase 引用抽检（≥3 条）

只读连接（`PGOPTIONS` + `OPENGAUSS_DB=lng_kb_eval`），核对 funnel 中命中叶子：

| question_id | leaf_id | 路径特征 | DB `valid` | locator 摘要 |
| --- | --- | --- | --- | --- |
| doc-0f5980277309f30f-001 | kb-safety-2026-b6aa56b3bcef | `exclusive_clause` 回退命中 | 现行 | 信息化办法·第一条 |
| doc-82ff7190009d2c3e-002 | kb-safety-2026-f5078e1a4a1b | `exclusive_clause` | 现行 | Q/GGW 02062·3.1 |
| doc-82ff7190009d2c3e-003 | kb-safety-2026-74d60487acbb | 向量有 / 关键词无，仍进最终引用（概念类允许） | 现行 | Q/GGW 02062·3.2 |
| doc-b0faa1bdfd0a8f51-204 | kb-safety-2026-99a375367fe9 | 向量有 / 关键词无 | 现行 | Q/GGW 04008.3·10.1.6 |
| doc-89ae87a7cd8f0c65-003 | kb-safety-2026-01257ed14d69 | 向量有 / 关键词无 + exclusive 回退 | 现行 | 培训程序·4.1 主办方 |

结论：抽检正文均来自 Kingbase 现行行，不是 Milvus 文本直出。

### 4.4 L2 口径诚实性

| 口径 | 证据 | 评价 |
| --- | --- | --- |
| 全量 8/12/15 | `comparison.json`：`l2_mode=off`，funnel `plan_source=l1_graph`×855 | 与 LNG-019「只开回退 + legacy」对照一致；报告已声明 |
| 烟测 | `smoke/`：2 题，`l2_planner/executor=true`，模型 `deepseek-v4.1-flash-1017`，2/2 hit@5 | 存在；**不能**外推 858×3 |
| 风险提示 | LNG-020 报告 §5/§9 已写「未跑全量 L2+LLM」「rewrite 方差」 | 基本诚实充分 |
| 残留 | 无 858×3 L2-on 数字；烟测 funnel 在缺省 `plan_source` 时填 `l2_enabled` 而非具体 llm/rule_fallback | 见 Low-2；属验收缺口而非假数 |

## 5. 缺陷清单

### High

无。

### Medium

#### Medium-1：中文数值正则量词后缀用 `*`，无数字也可命中

- **位置**：`app/query.py` `_CN_NUMERIC` 约 `:91-98`（`至少|不少于|…|最长|最短)[{_CN_NUMERIC_CHARS}]*`）
- **复现**：`has_numeric_expression("至少应当满足下列要求") is True`；`"最长停工时间另行规定" is True`
- **机制**：与 LNG-019 §4.2「加中文数字」不符；会把非数值叶子提前填进 `numbered` 池，使 `numeric_all` 更难触发（实跑 `numeric_all=0`；数值未命中 24 题全部是「池非空无 fallback」路径）
- **建议**：将 `*` 改为 `+`（或要求至少一枚中文数/阿拉伯数），并补 False 单测

#### Medium-2：`_LAST_SELECT_DIAGNOSTICS` 进程内全局可变，并发展串题

- **位置**：`app/query.py:102-103,481-489`；读取方 `scripts/run_lng_kb_eval_fresh.py:258`
- **复现**：40 线程交错 `select_citations` → 21 次 diag 与本次 `chosen` 不一致（本审查实测）
- **机制**：`clear+update` 非原子；L2 `ThreadPoolExecutor` 多 knowledge step 可并行进入 `answer_from_hits`
- **建议**：改为 `contextvars` / 返回值携带 diagnostics / threading.local；评测从返回结构读，不读全局

### Low

#### Low-1：inventory 计数 SQL 未加 `valid='现行'`

- **位置**：`scripts/run_lng_kb_eval_fresh.py` `inventory_leaf_ids` `:98`
- **说明**：当前 903 对齐且抽检现行，风险低；若混入非现行行会虚高
- **建议**：`WHERE valid='现行'`，并与 Milvus 集合语义对齐说明

#### Low-2：烟测 `plan_source` 回落为笼统 `l2_enabled`

- **位置**：脚本 `:265-271`；`smoke/recall_8/funnel.jsonl` 实测 `l2_enabled`×2
- **建议**：优先取 output 内真实 `plan_source`（llm / rule_fallback）

#### Low-3：全量 L2+LLM 858×3 未跑（验收残留）

- **说明**：符合第一刀对照策略，但生产默认常开 L2；777 余量仅 4 题，rewrite 可能吃掉 90% 线
- **建议**：单独任务长跑并分列 `plan_source`，勿与 L2-off 主表混报

## 6. 测试覆盖与独立复跑

### 6.1 新增/改写用例是否真实

| 用例 | 文件 | 覆盖点 | 虚假断言？ |
| --- | --- | --- | --- |
| `test_definition_empty_pool_falls_back_to_clause` | test_query | exclusive→clause | 否 |
| `test_missing_case_falls_back_to_clause` | test_query | 案例空池 | 否 |
| `test_numeric_chinese_frequency_is_recognized` | test_query | 每年/百分之/阿拉伯 | 否（未覆盖 Medium-1 假阳性） |
| `test_numeric_empty_pool_falls_back_to_all` | test_query | numeric_all | 否 |
| `test_strong_keyword_cutoff_still_blocks_weaker_gold` | test_query | 15 截断挡 14 分 gold | 否 |
| `test_recall_limit_is_passed_to_searches` | test_query | 默认 8 / 显式 15 | 否 |
| `test_exclusive_and_numeric_fallbacks_surface_in_diagnostics` | test_l2_gate_e | 侧写 | 否 |
| `test_recall_limit_reaches_l2_executor_searches` | test_l2_gate_e | L2 消费 recall | 否 |
| `test_chinese_numeric_expression_keeps_yearly_leaf` | test_question_pipeline | 中文数值入选 | 否 |
| `test_negation_keeps_only_the_same_prohibition`（更新） | test_question_pipeline | 否定回退话术 | 否 |

保留的 `test_definition_does_not_use_other_leaf_types` 在**有 definition** 时仍只引 definition，与空池回退不冲突。

### 6.2 复跑命令与结果

```text
cd G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90
set PYTHONPATH=G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90
set PYTHONDONTWRITEBYTECODE=1
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -m unittest ^
  tests.test_query tests.test_l2_gate_e tests.test_question_pipeline -v
# Ran 57 tests in 0.891s — OK

G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -m unittest tests.test_l2_validator -v
# Ran 16 tests in 0.012s — OK

git diff --check
# 无输出
```

注意：若 cwd 落在主树 `G:\实习工作\lng_fastapi`，即使设置 `PYTHONPATH`，`python -m` 仍可能优先导入主树 `app`（sys.path[0]=cwd）。本审查以**工作树为 cwd** 复跑为准。

## 7. 收尾前双工作树复核

### 新工作树

```text
HEAD: 180677add6d7aac3f69a8fcee073a3a29eec4e50
branch: sfygy/retrieval-accuracy-90
git diff --cached: (empty)
git status --porcelain:
 M app/query.py
 M tests/test_l2_gate_e.py
 M tests/test_query.py
 M tests/test_question_pipeline.py
?? scripts/run_lng_kb_eval_fresh.py
```

### 主工作树

```text
HEAD: 180677add6d7aac3f69a8fcee073a3a29eec4e50
git diff --cached: .env.example / Dockerfile / gate_d2_sse_capture.json（既有，非本刀）
git status --porcelain: 仍为上述 3 M + 3 ??（原 6 项）
```

本审查过程未对上述任何路径执行写改、暂存或提交；未覆盖 `lng020_eval` 既有 LNG-020 产物。

## 8. 与 LNG-019 §8 验收对照

| 验收项 | 结果 |
| --- | --- |
| 新工作树、main HEAD 与 6 脏项不变、无提交、库零写入 | 通过 |
| `--fresh` 实跑且不覆盖 2026-12-07 归档 | 通过 |
| 报告含 hit@1/3/5、MRR、精确率、855/3、分文档最低、vs714、准入存活 | 通过（LNG-020 报告 + 本审查对账） |
| 8/12/15 分目录且有实跑数字 | 通过 |
| 定向测试 + `git diff --check` | 通过（本审查复跑） |
| 抽查向量引用正文来自 Kingbase 现行 | 通过 |
| 不以 hit@5 冒充回答正确率 | 报告已声明；遵守 |
| 独立 Cursor 审查 | 本文件 |

## 9. 给协调方的一句话

LNG-020 第一刀在白名单、L2-off 实跑数字与单测上**可有条件验收**；请登记并优先修复 **Medium-1（中文数值 `*` 假阳性）** 与 **Medium-2（诊断全局量竞态）**，全量 L2 另开任务，再考虑无保留合入。
