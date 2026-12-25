# Gate 1 G1.1 导入守卫实施记录

对应方案：`docs/modules/评测/Gate1数据契约与MVP/gate1_精简隔离与检索评测方案.md` §2.3、§5（I6 / I6b）、Gate G1.1。

## G1.1 阶段声明

- **目标**：在 `parse_args()` 之后、任何 TRUNCATE / `drop_collection` 之前，对 Kingbase 与 Milvus **分别**判定生产目标并硬拦截；支持 `--allow-baseline` 供人工恢复 baseline，**不是** Gate 1 必跑步骤。
- **禁止**：为验收 I6/I6b 对现网 `lng_kb` / `clause_chunks` 发起真实导入或删除。
- **完成标准**：守卫合入导入脚本；`MILVUS_COLLECTION` 可经环境变量覆盖；`tests/test_loader_guards.py` 覆盖拒绝与放行路径；全量单测通过。

## 交付物清单

| 路径 | 说明 |
| --- | --- |
| `scripts/load_guards.py` | `guard_kingbase_load` / `guard_milvus_load`；`kingbase_database_name()` 库名校验 |
| `scripts/load_kb_leaves.py` | `--allow-baseline`；`parse_args()` 后调用 `guard_kingbase_load` |
| `scripts/load_milvus_vectors.py` | `--allow-baseline`；守卫返回值传入 `_ensure_collection(client, collection)` |
| `app/storage_mapping.py` | `MILVUS_COLLECTION = os.getenv("MILVUS_COLLECTION", "clause_chunks")...` |
| `tests/test_loader_guards.py` | I6 拒绝 + I6b 临时目标放行 + 生产目标 baseline 打印断言（11 例） |

## 守卫行为摘要

### Kingbase（`load_kb_leaves.py`）

| 条件 | 结果 |
| --- | --- |
| 无 `OPENGAUSS_PASSWORD` | `SystemExit`，不连接 |
| `OPENGAUSS_DB=lng_kb`（或默认生产库）且无 `--allow-baseline` | `SystemExit`，不 TRUNCATE |
| `--allow-baseline` 且生产库，但环境未显式 `OPENGAUSS_DB=lng_kb` | `SystemExit` |
| `--allow-baseline` 且显式 `OPENGAUSS_DB=lng_kb` | 打印目标库名后放行 |
| `OPENGAUSS_DB=lng_kb_eval` + 密码 | 静默放行（评测路径） |

### Milvus（`load_milvus_vectors.py`）

| 条件 | 结果 |
| --- | --- |
| 无 `OPENGAUSS_PASSWORD` | `SystemExit` |
| `MILVUS_COLLECTION=clause_chunks` 或未设 env（默认 `clause_chunks`）且无 flag | `SystemExit`，不 `drop_collection` |
| `OPENGAUSS_DB=lng_kb_eval` 但未设 `MILVUS_COLLECTION` | **仍拦截 Milvus 生产集合**（独立守卫） |
| `--allow-baseline` + 显式 `MILVUS_COLLECTION=clause_chunks` | 打印后放行 |
| `MILVUS_COLLECTION=clause_chunks_eval` + 密码 | 静默放行 |

**说明**：`load_kb_leaves.py` 已移除无密码时的 docker 回退路径，避免写死 `lng_kb` 绕过守卫；导入依赖 `OPENGAUSS_PASSWORD` + `psycopg`。

## 验收命令（I6 / I6b）

### I6 — 守卫单测（推荐，不连库）

```powershell
Set-Location <仓库根目录>
uv run python -m unittest tests.test_loader_guards -v
```

预期：11 passed，0 failed。

### I6 — 脚本入口拒绝（可选，仍不应对现网试跑）

以下命令应在**连接 / TRUNCATE / drop 之前**以非零退出（仅验证 stderr 文案即可）：

```powershell
# 无密码
$env:OPENGAUSS_PASSWORD = ""
uv run python scripts/load_kb_leaves.py --jsonl artifacts/phase2/leaves.jsonl --manifest artifacts/phase2/leaf_manifest.json 2>&1

# 生产库无 flag（须设密码才会走到库名判断）
$env:OPENGAUSS_PASSWORD = "dummy"
$env:OPENGAUSS_DB = "lng_kb"
uv run python scripts/load_kb_leaves.py --jsonl artifacts/phase2/leaves.jsonl --manifest artifacts/phase2/leaf_manifest.json 2>&1

# Milvus：仅评测库、未改 Collection → 默认 clause_chunks 应拒绝
$env:OPENGAUSS_PASSWORD = "dummy"
$env:OPENGAUSS_DB = "lng_kb_eval"
Remove-Item Env:MILVUS_COLLECTION -ErrorAction SilentlyContinue
uv run python scripts/load_milvus_vectors.py 2>&1
```

### I6b — 已由单测覆盖

- 临时目标 `lng_kb_eval` / `clause_chunks_eval`：放行且无 `print`。
- Mock 生产目标 + `--allow-baseline`：断言先 `print` 再进入后续逻辑（不建立真实连接）。

### 回归

```powershell
uv run python -m unittest discover -s tests -p "test_*.py" -q
```

记录时点：**229** tests OK（含 skip 1）。

## 与 G1.0 的关系

G1.0（`scripts/confirm_g1_data_contract.py`）只读校验三份输入契约，**不写** Kingbase / Milvus。G1.1 保证 **写入路径** 默认不触碰生产；正式评测数据入库在 **G1.2**（`lng_kb_eval` + `clause_chunks_eval` + I1–I7）。

## 后续 Gate

| Gate | 内容 |
| --- | --- |
| G1.2 | 建评测库/Collection，导入团队切片，跑环境级隔离检查 I1–I7 |
| G1.3 | `run_retrieval_eval_mvp.py`（进程内 `answer_question`） |
| G1.4 / G1.5 | 全量报告与人工抽查 |

## Git 关联提交（节选）

- `8a72d55` — G1.0 + G1.1 首次合入守卫与单测  
- `aa90e3d` — Milvus 守卫返回值与 G1.0 强化  
- `e2cbd20` 及之后 — 契约与正式批次 exit 行为（非 G1.1 范围，但共享分支）

---

*本文档为 G1.1 人工维护的实施记录；守卫逻辑以 `scripts/load_guards.py` 与方案 §2.3 为准。*