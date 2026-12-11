# 评测脚本接手说明

后续 Agent 只读本文件和本层文档即可接手，不必依赖聊天记录。当前状态：阶段 A 第一刀已验收并合入 `main`；阶段 B 阶段 1（`LNG-034`）已完成本地提交，**未推送**；第 2 步 `LNG-035` 尚未开派。

## 分支基线

- 工作树：`G:/orca/workspaces/lng_fastapi/retrieval-foundation-engine`
- 分支：`ygysf/retrieval-foundation-engine`
- 基线：`bd5821dcf679bd79d2739623c1eadbbeddcdd72e`（`main`）
- 归属：LNG-012 / 事项 14
- 主工作树 `G:\实习工作\lng_fastapi` 保持 `main` @ `bd5821d`，不要改它，也不要 `git push`

## 已验收范围与归档

阶段 A 第一刀（`LNG-019`～`LNG-022`）已验收：空池回退、中文数值表达式、禁缓存评测脚本，以及对应文档。归档入口：

- [README.md](README.md)
- [知识检索评测/lng-019-021/README.md](知识检索评测/lng-019-021/README.md)

## 阶段 B 阶段 1（LNG-034）

报告与轻量汇总在 [知识检索评测/lng-034/](知识检索评测/lng-034/README.md)。改动只有数据侧脚本和测试，没有动 `app/query.py`、`app/retrieval.py`：

- `convert_team_chunks_to_leaves.py` 按 `block_type` 如实映射 `leaf_type`；未知类型、残留 `skeleton_section`、未支持 status 直接失败；`source_status` / `citable_as_source` / 原始 `block_type` 记入 manifest 旁路清单；`--eval-override` 才会写 `valid=现行` 并接受 `citable_as_source=false`。
- `load_kb_leaves.py` / `load_eval_documents.py` 写入前核对 `UNIQUE (doc_id, locator)`；旧单列 `UNIQUE (locator)` 默认拒绝，`--apply-composite-unique-migration` 才迁移。
- `load_milvus_vectors.py` 增加 `--embedding-text {text,context}`。

## 已实证基线（只代表 L2 关闭时的检索命中）

`--l2-mode off`（`plan_source=l1_graph`）下，858 题禁缓存实跑，对齐库为 Kingbase `lng_kb_eval` 与 Milvus `clause_chunks_eval` 各 903 条现行叶子且 ID 集合一致。`recall=8/12` 的 `hit@5`：

| 档位 | recall 8 | recall 12 | qggw02062 |
| --- | ---: | ---: | --- |
| `main@bd5821d` 归档值（903 条全 `clause`） | 777 | 785 | 41/57 |
| Arm A：`leaf_type` 修复（当前实库） | 777 | 784 | 40/57 |
| Arm B：再加 `doc_name + title_name + locator + text` 向量 | 772 | 781 | 39/57 |

这组数字**只代表 `--l2-mode off` 的检索命中**。它不是回答正确率，也不能外推成生产默认 L2 开启已经验证。

## 当前实库状态

- `lng_kb_eval`：903 条，892 `clause` + 11 `definition`，`valid` 全为 `现行`，约束 `uq_kb_leaf_doc_id_locator`。
- `clause_chunks_eval`：903 条，纯 `text` 向量（Arm B 已回滚）。
- 重载前备份：`C:\Users\10650\AppData\Local\Temp\lng034_eval\backup_before\`。恢复脚本在同目录的 `tools\`。

## 必须守住的红线

- 保留 L2 Validator。
- 保留 L1 回退。
- 引用正文必须经 KingbaseES `valid='现行'` 原文回查。Milvus 只召回 ID，不直接当作正文引用。
- 不写生产库 `lng_kb`，不写生产集合。评测进程使用只读事务（`PGOPTIONS=-c default_transaction_read_only=on`），并拒绝库名 `lng_kb`。
- 不把明文密码、Token、API Key 或数据库连接串写入仓库。凭据只留在主工作树本机 `.env`，由脚本在进程内读取。
- 不执行 `scripts/import_lng_kb_eval.ps1`，它会把评测库覆盖成 105 条基线。

## 已知保留项

来自 `LNG-021_r2_review.md`，不否定第一刀验收：

- **Low-3**：全量 `858×3` 的 L2+LLM 尚未执行。
- 单问 `output["selection_diagnostics"]` 会随结果进入 A2A Artifact。现有校验不因此失败；合入说明需要备注这个附加键。
- 真复合问 `_merge_compound_parts` 未透传 `selection_diagnostics`。当前数据集 `split_demands=0`，不影响已记录的回退计数。
- `"重点日常"` 会命中 `"点日"`。903 条现行叶子里没有因此单独命中的正文（零独中）。

来自 `LNG-034`：

- 11 条 definition 使现行概念题 exclusive 过滤不再空池回退，gold 不是 definition 的概念题会被丢掉（recall 12 净 −1）。这是检索规则问题，留给 `LNG-035`。
- `question_types` 仍是转换时写死的 `条款规定类`。
- `tests/test_g1_data_contract.py` 的 2 项失败是既有问题：它读被 gitignore 的 `处理文件lng_kb/`，该目录不在工作树里。

## 后续待排期（暂停）

等负责人后续指令后再开派，现在不要自行开工：

1. `LNG-035`：换检索引擎；修概念题 exclusive 过滤；`question_type` 守卫、`classify_v2` 分流例外、分词与长度归一化、`scope=v2`、复合问诊断透传。
2. 补跑默认 L2 开启对照。
3. 回答正确率人工抽测。

## 验收命令

工作目录固定为 `G:\orca\workspaces\lng_fastapi\retrieval-foundation-engine`。设置 `PYTHONPATH` 指向该工作树，并设置 `PYTHONDONTWRITEBYTECODE=1`。解释器使用 `G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`。

脱机定向单测（不连库）：

```text
python -m pytest tests/test_convert_team_chunks.py tests/test_load_eval_documents.py tests/test_load_milvus_vectors.py tests/test_load_kb_sql.py tests/test_loader_guards.py -q
```

全量脱机单测：

```text
python -m pytest -q --deselect tests/test_a2a_postgres_integration.py
```

只读禁缓存评测命令参考（会连评测库；命令本身不含凭据。`--out` 必须是新的本地目录）：

```text
python scripts/run_lng_kb_eval_fresh.py --fresh --l2-mode off --recall-limits 8 12 --out <本地新目录>
```

提交前另跑 `git diff --check`，确认没有空白错误。
