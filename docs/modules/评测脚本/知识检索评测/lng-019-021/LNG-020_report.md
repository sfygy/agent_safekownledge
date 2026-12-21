# LNG-020 交付报告（阶段 A 第一刀：空池回退 + 中文数值 + 8/12/15 禁缓存实跑）

## 1. 工作树与基线


| 项    | 值                                                      |
| ---- | ------------------------------------------------------ |
| 新工作树 | `G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90` |
| 分支   | `sfygy/retrieval-accuracy-90`                          |
| HEAD | `180677add6d7aac3f69a8fcee073a3a29eec4e50`（`180677a`）  |
| 提交状态 | **未提交**（等待 LNG-021 Cursor 审查）                          |


`git status --porcelain`（新工作树）：

```
 M app/query.py
 M tests/test_l2_gate_e.py
 M tests/test_query.py
 M tests/test_question_pipeline.py
?? scripts/run_lng_kb_eval_fresh.py
```

修改文件清单（第一刀白名单内）：

1. `app/query.py` — `has_numeric_expression`；`select_citations` 三处空池回退；否定无 `shall_not` 时不再输出「库中没有禁止或豁免条款」；`answer_question(..., recall_limit=None)`；漏斗侧写 `_LAST_SELECT_DIAGNOSTICS`
2. `scripts/run_lng_kb_eval_fresh.py` — 新建禁缓存实跑脚本（只走 `answer_question`）
3. `tests/test_query.py` / `tests/test_l2_gate_e.py` / `tests/test_question_pipeline.py` — 回退、中文数值、`recall_limit`、≥15 强命中截断定向单测

**明确未改**：`app/retrieval.py`、`app/question_pipeline.py`、`app/l2/executor.py`、`app/leaf_schema.py`、转换脚本、任何库表/数据、归档目录、主工作树。

## 2. 主仓库一致性（零触碰）


| 项    | 跑前                                         | 跑后                                                                                                         |
| ---- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| 路径   | `G:\实习工作\lng_fastapi`                      | 同左                                                                                                         |
| HEAD | `180677add6d7aac3f69a8fcee073a3a29eec4e50` | 同左                                                                                                         |
| 工作区  | 原有 6 项脏文件                                  | **仍为同一 6 项**（`M .env.example` / `Dockerfile` / `gate_d2_sse_capture.json`；`?? README.md` / 金仓说明 / 准确率检查报告） |


未改写、未复制 `.env` 进版本库；评测进程内只读 `setdefault` 加载主树 `.env`，并强制 `OPENGAUSS_DB=lng_kb_eval`、`MILVUS_COLLECTION=clause_chunks_eval`、`PGOPTIONS=-c default_transaction_read_only=on`。

## 3. 库库存只读核对（903 / 903）


| 时点  | Kingbase `lng_kb_eval` | Milvus `clause_chunks_eval` | ID 集合一致                      |
| --- | ----------------------: | ---------------------------: | ---------------------------- |
| 跑前  | 903                    | 903                         | true（`2026-12-10T09:07:20Z`） |
| 跑后  | 903                    | 903                         | true（`2026-12-10T09:17:29Z`） |


证据文件：`inventory_before.json` / `inventory_after.json` / `comparison.json`。

## 4. 测试与静态检查

```text
PYTHONPATH=<新工作树> PYTHONDONTWRITEBYTECODE=1
G:\实习工作\lng_fastapi\.venv\Scripts\python.exe -m unittest \
  tests.test_query tests.test_l2_gate_e tests.test_question_pipeline -v
# Ran 57 tests in ~1.1s — OK

git diff --check   # 无输出
```

## 5. 实跑配置


| 项       | 值                                                                                                                                                   |
| ------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| 脚本      | `scripts/run_lng_kb_eval_fresh.py --fresh`                                                                                                          |
| 输出根     | `C:\Users\10650\AppData\Local\Temp\lng020_eval\`（未覆盖 `2026-12-07` 归档）                                                                               |
| 题源      | `G:\实习工作\lng_fastapi\artifacts\team_eval\*`（858 题）+ 叶子 903                                                                                          |
| 归档对照    | `artifacts/eval/team_current_full_10_20261207/details.csv` 的 714 命中集合                                                                               |
| 入口      | 仅 `answer_question`（注入包装后的检索以记漏斗；不直接打分 `search_*`）                                                                                                  |
| 全量网格 L2 | **`--l2-mode off`**（`l2_planner_enabled=false`，`plan_source=l1_graph`）——与 LNG-019 离线「只开回退 + legacy 排序」对照口径一致，避免 LLM 改写问句抖动                          |
| L2 烟测   | 同脚本 `--l2-mode env --limit 2`：planner/executor 均开，`deepseek-v4.1-flash-1017`，2/2 hit@5，库库存仍 903；**未**把 LLM 全量 858×3 作为本报告主表（约 14h+，且会引入 rewrite 方差） |
| 耗时      | 全量 8+12+15 约 10.3 min；单题均延迟约 230–240 ms（L2 off）                                                                                                     |


**口径声明**：下列 hit@K / MRR 均为「唯一 gold 叶子是否出现在最多 K 条引用里」。**不是回答正确率**（回答正确率本轮未测）。

## 6. 对照总表（858 题）


| recall\_limit | hit@1 | hit@3 | hit@5   | hit@5 率 | MRR    | Recall@K     | 准入存活         | 引用数  | 引用精确率  | vs714 新增 | vs714 回归 |
| -------------: | -----: | -----: | -------: | -------: | ------: | ------------: | ------------: | ----: | ------: | --------: | --------: |
| 8             | 683   | 763   | **777** | 90.56%  | 0.8413 | 848 (98.83%) | 810 (94.41%) | 3632 | 21.39% | **63**   | **0**    |
| 12            | 690   | 771   | **785** | 91.49%  | 0.8502 | 851 (99.18%) | 823 (95.92%) | 3636 | 21.59% | **71**   | **0**    |
| 15            | 692   | 774   | **788** | 91.84%  | 0.8530 | 854 (99.53%) | 829 (96.62%) | 3636 | 21.67% | **74**   | **0**    |


归档 L0：hit@5 = 714/858 = 83.22%。`recall=8` 实跑 777 与 LNG-019 离线「只开回退」参照一致。

### 6.1 855 知识题 / 3 分流题

三档共同：

- 知识题 855：`answer_status=answered` 855；hit@5 分别为 777 / 785 / 788（全落在知识题）
- 分流题 3：`out_of_scope` 3；hit@5 = 0（第一刀未改 `classify_query`）
- `not_found` = 0（回退后空池消失；未命中会伪装成 answered，故必须看 gold∈citations）

### 6.2 `fallback_fired` 统计（三档相同结构）


| 回退类型               | 次数                                  |
| ------------------ | -----------------------------------: |
| `exclusive_clause` | 44                                  |
| `negation_all`     | 2                                   |
| `numeric_all`      | 0（数值题多由中文/阿拉伯表达式优先进池；池非空则不触发「全空回退」） |


### 6.3 分文档 hit@5（最低均为 qggw02062）


| doc\_key      | n      | hit@5@8         | hit@5@12 | hit@5@15 |
| ------------- | ------: | ---------------: | --------: | --------: |
| fire          | 39     | 37 (94.87%)     | 37       | 37       |
| it            | 38     | 33 (86.84%)     | 33       | 34       |
| **qggw02062** | **57** | **41 (71.93%)** | **41**   | **41**   |
| qggw040083    | 220    | 200 (90.91%)    | 202      | 204      |
| training      | 29     | 27 (93.10%)     | 27       | 27       |
| szlng\_asset  | 116    | 110 (94.83%)    | 112      | 112      |
| syt6934       | 86     | 77 (89.53%)     | 79       | 79       |
| hg20516       | 54     | 45 (83.33%)     | 46       | 46       |
| hazchem2013   | 100    | 93 (93.00%)     | 94       | 94       |
| safety\_law   | 119    | 114 (95.80%)    | 114      | 114      |


## 7. 相对归档 714 的新增 / 回归

- **回归**：三档均为 **空列表**（0）
- **新增 @8（63）**：见 `recall_8/summary.json` → `metrics.vs_archive_714.added`
- **新增 @12（71）** / **@15（74）**：在 63 基础上继续抬升的题号见对应 `summary.json`（例如 @12 起出现 `doc-91503884f174dcb5-014`、`doc-750249f487def28b-035` 等）

完整题单已落盘，不在此重复粘贴全部 ID；机器可读路径：

- `C:\Users\10650\AppData\Local\Temp\lng020_eval\recall_{8,12,15}\summary.json`
- `...\details.csv` / `funnel.jsonl` / `report.md`
- `...\comparison.json`

## 8. 产物路径


| 产物      | 路径                                                                |
| ------- | ----------------------------------------------------------------- |
| 本报告     | `C:\Users\10650\AppData\Local\Temp\lng020_eval\LNG-020_report.md` |
| 对照汇总    | `...\comparison.json`                                             |
| 分档输出    | `...\recall_8|12|15\`                                             |
| L2 烟测   | `...\smoke\`（2 题，L2 on）                                           |
| 跑前/跑后库存 | `...\inventory_before.json` / `inventory_after.json`              |


## 9. 残留与下一步（留给 LNG-021 / 后续刀）

- 第一刀不动题型守卫、`scope=v2`、向量门、`_STRONG_KEYWORD_SCORE`、SQL LIMIT。
- `recall=8` 相对 90% 线（773）余量 4 题；实跑已达 777，但换 LLM 计划或排序开关仍可能回落。
- 083 类「14 分 gold vs ≥15 强命中截断」按设计仍被截断（单测覆盖）。
- 全量 L2+LLM 858×3 未跑；若需要与归档 A2A 路径严格同构，应另开长时间实跑并单独对照 `plan_source` / rewrite。
- 工作树保持未提交，供 LNG-021 独立 Cursor 审查。