# 评测脚本接手说明

后续 Agent 只读本文件和本层文档即可接手，不必依赖聊天记录。当前状态：阶段 A 第一刀已验收，负责人已批示先做本地提交并保留成果，**暂停开派**，等后续指令再继续。

## 分支基线

- 工作树：`G:/orca/workspaces/lng_fastapi/retrieval-accuracy-90`
- 分支：`sfygy/retrieval-accuracy-90`
- 基线：`180677add6d7aac3f69a8fcee073a3a29eec4e50`（`180677a`）
- 归属：LNG-012 / 事项 14
- 主工作树 `G:\实习工作\lng_fastapi` 保持 `main` @ `180677a`，不要改它，也不要 `git push`

## 已验收范围与归档

阶段 A 第一刀（`LNG-019`～`LNG-022`）已验收：空池回退、中文数值表达式、禁缓存评测脚本，以及对应文档。

归档入口：

- [README.md](README.md)
- [知识检索评测/lng-019-021/README.md](知识检索评测/lng-019-021/README.md)

该目录收存 LNG-019 设计与复审、LNG-020 交付与修复、LNG-021 两轮复审，以及 `eval-r2-summary/` 轻量汇总。观察备忘来自 [LNG-021_r2_review.md](知识检索评测/lng-019-021/LNG-021_r2_review.md)。

## 已实证基线（只代表 L2 关闭时的检索命中）

`--l2-mode off`（`plan_source=l1_graph`）下，858 题禁缓存实跑，对齐库为 Kingbase `lng_kb_eval` 与 Milvus `clause_chunks_eval` 各 903 条现行叶子且 ID 集合一致。`recall=8/12/15` 的 `hit@5` 为 **777 / 785 / 788**，回归 **0**，`qggw02062=41/57`。

这组数字**只代表 `--l2-mode off` 的检索命中**。它不是回答正确率，也不能外推成生产默认 L2 开启已经验证。

## 必须守住的红线

- 保留 L2 Validator。
- 保留 L1 回退。
- 引用正文必须经 KingbaseES `valid='现行'` 原文回查。Milvus 只召回 ID，不直接当作正文引用。
- 不写生产库 `lng_kb`，不写生产集合。评测进程使用只读事务（`PGOPTIONS=-c default_transaction_read_only=on`），并拒绝库名 `lng_kb`。
- 不把明文密码、Token、API Key 或数据库连接串写入仓库。凭据只留在主工作树本机 `.env`，由脚本在进程内读取。

## 已知保留项

来自 `LNG-021_r2_review.md`，不否定本刀验收：

- **Low-3**：全量 `858×3` 的 L2+LLM 尚未执行。
- 单问 `output["selection_diagnostics"]` 会随结果进入 A2A Artifact。现有校验不因此失败；合入说明需要备注这个附加键。
- 真复合问 `_merge_compound_parts` 未透传 `selection_diagnostics`。当前数据集 `split_demands=0`，不影响已记录的回退计数。
- `"重点日常"` 会命中 `"点日"`。903 条现行叶子里没有因此单独命中的正文（零独中）。

## 后续待排期（暂停）

等负责人后续指令后再开派，现在不要自行开工：

1. 补跑默认 L2 开启对照。
2. 阶段 A 第二小步：`question_type` 守卫、`classify_v2` 分流例外、分词与长度归一化、`scope=v2`、复合问诊断透传。
3. 阶段 B：源 JSONL 字段重建（`block_type -> leaf_type`、`status=待核实`、`citable_as_source=false`），以及回答正确率人工抽测。

## 验收命令

工作目录固定为 `G:\orca\workspaces\lng_fastapi\retrieval-accuracy-90`。设置 `PYTHONPATH` 指向该工作树，并设置 `PYTHONDONTWRITEBYTECODE=1`。解释器使用 `G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`。

脱机定向单测（74 项，不连库）：

```text
python -m unittest tests.test_query tests.test_l2_gate_e tests.test_question_pipeline tests.test_l2_validator -v
```

只读禁缓存评测命令参考（会连评测库；命令本身不含凭据。`--out` 必须是新的本地目录，不要覆盖已归档的 `lng020_eval` 或 `lng020_eval_r2`）：

```text
python scripts/run_lng_kb_eval_fresh.py --fresh --l2-mode off --recall-limits 8 12 15 --out <本地新目录>
```

提交前另跑 `git diff --check`，确认没有空白错误。
