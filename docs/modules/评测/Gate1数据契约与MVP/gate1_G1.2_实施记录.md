# Gate 1 G1.2 评测环境与烟测链路

对应方案：`docs/modules/评测/Gate1数据契约与MVP/gate1_精简隔离与检索评测方案.md` §2.2、§6.1（I1–I7）、Gate G1.2 / G1.3（评测脚本骨架）。

## 阶段目标

| 项 | 状态 |
| --- | --- |
| 评测库 `lng_kb_eval`、Collection `clause_chunks_eval` | **代码路径就绪**；`load_kb_leaves` 可 `CREATE DATABASE` |
| 最小烟测数据（5 叶 + 2 题） | **已提交** `artifacts/gate1_eval_smoke/` |
| 导入 + 向量 + 检索链路 | **已完成本机真实实跑**，报告见 `artifacts/eval/smoke_pipeline_actual_v3/` |
| 评测脚本 `run_retrieval_eval_mvp.py` | **已实现**（G1.0 输入契约 + dry-run / 实跑） |
| 团队正式 JSONL + Excel 导入全量 | **待办**（见下文） |

## 交付物

| 路径 | 说明 |
| --- | --- |
| `artifacts/gate1_eval_smoke/smoke_*.jsonl/json` | 从 baseline 截取 5 条叶 + 2 道可映射题 |
| `scripts/g1_eval_env.py` | 评测进程禁止连生产；I7 `.env` 检查 |
| `scripts/verify_g1_2_isolation.py` | I1–I5、I7（I6 见 G1.1 单测） |
| `scripts/run_g1_2_smoke_pipeline.py` | 一键烟测：导入 → 隔离验收 → 评测 |
| `scripts/run_retrieval_eval_mvp.py` | 正式评测入口（读 JSONL/Excel，`answer_question`） |

## 环境变量（仅当前 shell，勿写入 `.env`）

Gate **导入 / 隔离验收**只认 `OPENGAUSS_PASSWORD`（金仓 **`system` 写权限**）。`.env` 里的 `OPENGAUSS_READONLY_PASSWORD` 是 **`kb_reader` 只读**，不能用于 `load_kb_leaves`、`verify_g1_2_isolation`。

Milvus：无鉴权时 `MILVUS_TOKEN` 留空即可（默认 `http://127.0.0.1:19530`，与 `deploy/milvus-standalone.yml` 一致）。**勿**把 `OPENGAUSS_DB` / `MILVUS_COLLECTION` 写进 `.env`。

```powershell
# 必须把 docker 输出赋进变量（不要写成 $env:OPENGAUSS_PASSWORD = docker exec ... 字面命令）
$env:OPENGAUSS_PASSWORD = (docker exec kingbase bash -lc 'printf %s "$DB_PASSWORD"').Trim()
$env:OPENGAUSS_HOST = "127.0.0.1"
$env:OPENGAUSS_PORT = "54321"
$env:OPENGAUSS_USER = "system"
$env:OPENGAUSS_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
# MILVUS_URI 未设时用 config 默认 127.0.0.1:19530；token 可不设
```

若 `docker exec` 失败：确认容器名 `kingbase` 在运行；或向当时起库的同事要 **system** 密码，**仅**放进当前 PowerShell，不要写进仓库。

`app/retrieval.py` 在未设 `OPENGAUSS_PASSWORD` 时会自己 `docker exec` 取密码——**Gate 脚本没有这条回退**，必须显式设置上面的 `$env:OPENGAUSS_PASSWORD`。

## 烟测命令（不碰生产写入路径）

```powershell
Set-Location <仓库根目录>

# 仅映射与报告（不连检索，适合 CI）
$env:OPENGAUSS_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
uv run python scripts/run_retrieval_eval_mvp.py `
  --jsonl artifacts/gate1_eval_smoke/smoke_leaves.jsonl `
  --manifest artifacts/gate1_eval_smoke/smoke_manifest.json `
  --questions artifacts/gate1_eval_smoke/smoke_questions.jsonl `
  --dataset-id gate1_smoke_v1 `
  --dry-run

# 完整烟测（需 Kingbase + Milvus + 模型）
$env:OPENGAUSS_PASSWORD = (docker exec kingbase bash -lc 'printf %s "$DB_PASSWORD"').Trim()
uv run python scripts/run_g1_2_smoke_pipeline.py `
  --dataset-id gate1_smoke_v1 `
  --out artifacts/eval/gate1_smoke_v1

# 当前 shell 没有生产库只读权限时，跳过 I1 快照。隔离报告会是 incomplete，评测仍会继续。
uv run python scripts/run_g1_2_smoke_pipeline.py `
  --skip-load `
  --skip-production-snapshot `
  --dataset-id gate1_smoke_without_production_snapshot `
  --out artifacts/eval/gate1_smoke_without_production_snapshot
```

隔离报告默认写入 `artifacts/eval/g1_2_isolation_report.json`；评测报告目录 `artifacts/eval/<run_id>/`（`summary.json`、`details.csv`、`report.md`）。

## 本机烟测实跑结果

本机已用 `lng_kb_eval` 与 `clause_chunks_eval` 完成导入、隔离验收和真实 `answer_question` 检索。完整隔离报告为 `artifacts/eval/smoke_pipeline_isolation_v3.json`，I1、I2、I3、I4、I5、I7 全部通过，生产快照为 105 条前后保持一致，评测库与 Milvus 各有 5 条烟测叶子。

真实检索报告为 `artifacts/eval/smoke_pipeline_actual_v3/`。2 道有效题中命中 1 道，问题准确率为 `0.5`，实际返回 3 条切片，其中 1 条命中标准答案，检索准确率为 `1/3`。未命中题为 `SMOKE-002`，详情已写入 `report.md` 与 `details.csv`，该结果用于验证链路，不能代表团队正式批次准确率。

## 待办：团队正式数据（阻塞正式开评）

> **当前未收到团队审核 JSONL 与问题 Excel**，下列步骤在文档中标记为待办，**不得**用 baseline `artifacts/phase2/leaves.jsonl` 冒充正式批次准确率。

- [ ] **待办 T1**：同事交付**唯一 `doc_id`** 的审核切片 JSONL + manifest
- [ ] **待办 T2**：在**独立 shell** 设置 `OPENGAUSS_DB` / `MILVUS_COLLECTION` 后执行
  `load_kb_leaves.py --jsonl <团队.jsonl> --manifest <团队.jsonl>`  
  `load_milvus_vectors.py --jsonl <团队.jsonl>`
- [ ] **待办 T3**：跑 `verify_g1_2_isolation.py`（含 I1 生产 105 条指纹前后一致）
- [ ] **待办 T4**：将问题文件路径替换为团队 Excel（或 JSONL），`--dataset-id team_batch_v1`（勿用 `baseline_v1`）
- [ ] **待办 T5**：`run_retrieval_eval_mvp.py` 全量跑题 → G1.4 报告评审

正式数据到位后**只替换** `--jsonl` / `--manifest` / `--questions`，并为每批使用新的 `--dataset-id` 与 `--out`，无需改脚本。

### 正式评测示例（占位命令）

```powershell
$env:OPENGAUSS_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
$env:OPENGAUSS_PASSWORD = "<密码>"

uv run python scripts/confirm_g1_data_contract.py `
  --jsonl <团队/leaves.jsonl> `
  --manifest <团队/manifest.json> `
  --questions <团队/questions.xlsx>

uv run python scripts/run_g1_2_smoke_pipeline.py `
  --jsonl <团队/leaves.jsonl> `
  --manifest <团队/manifest.json> `
  --questions <团队/questions.xlsx> `
  --dataset-id team_batch_v1 `
  --out artifacts/eval/latest
```

## 验收自检（无团队数据时可做部分）

| 编号 | 方法 | 无 DB 时 |
| --- | --- | --- |
| I6 | `unittest tests.test_loader_guards` | 可跑 |
| I7 | `g1_eval_env.dotenv_lacks_eval_variables` / 烟测脚本 | 可跑 |
| E* 映射 | `run_retrieval_eval_mvp.py --dry-run` + 烟测题 | 可跑 |
| I2–I4 | `verify_g1_2_isolation.py --jsonl <本批次.jsonl>` | 需评测库已导入且与 JSONL **条数/ID 集合一致** |
| I1 | 烟测 pipeline 不加 `--skip-production-snapshot` | 需生产库只读权限；加该参数时报告为 `gate_status=incomplete`，评测流程仍继续 |

**说明**：`verify_g1_2_isolation.py` 对 I2/I3 做空库或 0=0 假通过已移除；I4 用 `artifacts/phase2/leaves.jsonl` 中评测库没有的 id；I5 子进程清除评测变量后断言默认 `lng_kb`/`clause_chunks`。

## 与 G1.3 边界

`run_retrieval_eval_mvp.py` 按方案放在 G1.3，为配合 G1.2「最小链路验证」已合入本阶段；全量正式报告与人工抽查仍属 G1.4 / G1.5。

## 回归

```powershell
uv run python -m unittest tests.test_g1_eval_env tests.test_retrieval_eval_mvp tests.test_loader_guards -v
uv run python -m unittest discover -s tests -p "test_*.py" -q
```

---

*G1.2 实施记录；本机烟测已实跑，团队数据待办 T1–T5 完成后更新正式批次报告。*
