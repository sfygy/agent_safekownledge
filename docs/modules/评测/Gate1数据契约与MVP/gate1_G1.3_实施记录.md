# Gate 1 G1.3 检索评测 MVP 验收记录

对应方案：`docs/modules/评测/Gate1数据契约与MVP/gate1_精简隔离与检索评测方案.md` §3、§6.2（E1–E8）、Gate G1.3。

验收时间（Asia/Singapore）：2026-12-03（本机自动化 + dry-run + 评测库真实检索）。

## 交付物

| 路径 | 状态 |
| --- | --- |
| `scripts/run_retrieval_eval_mvp.py` | 已交付 |
| `scripts/g1_eval_ground_truth.py` | 与 G1.0 对账共用 §3.4 |
| `scripts/g1_eval_env.py` | 生产拦截、`--dataset-id` 黑名单 |
| `tests/test_retrieval_eval_mvp.py` | 已交付 |

## 方案符合性（G1.3 / E 项）

| 编号 | 验收项 | 方法 | 结果 |
| --- | --- | --- | --- |
| G1.3 | 仅进程内 `answer_question`，无 HTTP | 源码无 `base-url` / `:8000` | **通过** |
| G1.3 | 固定 `limit=5`，`conclude=None` | `--top-k!=5` 拒绝；调用 `limit=TOP_K` | **通过** |
| G1.3 | 启动前 `OPENGAUSS_DB` / `MILVUS_COLLECTION` 非生产 | 设 `lng_kb` 运行 → 退出 | **通过** |
| G1.3 | `--dataset-id` 非 baseline 标签 | `baseline_v1` → 退出 | **通过** |
| E1 | 叶子 JSONL + manifest | 烟测路径 `_read_leaves` + `doc_id` 校验 | **通过** |
| E2 | 映射后 `valid` 整题 `not_current` | `test_g1_eval_ground_truth` | **通过** |
| E3 | citations ≤5 | `citation_leaf_ids` 单测 + `TOP_K=5` | **通过** |
| E4 | 问题准确率与抽查一致 | `smoke_pipeline_actual_v2` 真实检索，2 题中 1 题命中 | **通过（烟测）** |
| E5 | 检索准确率分母=实际返回条数 | 真实报告 `returned_total=3`、`correct_total=1` | **通过** |
| E6 | `summary.json` / `details.csv` / `report.md` | dry-run 输出见 `artifacts/eval/g1_3_accept_dry/` | **通过** |
| E7 | 可重复、不改生产 | 隔离报告 I1、I2、I3、I4、I5、I7 全部通过 | **通过（烟测）** |
| E8 | 回归 | `unittest discover` **257** OK（skip 1） | **通过** |

## 已执行命令（可复现）

```powershell
Set-Location <仓库根目录>

# 单测
uv run python -m unittest tests.test_retrieval_eval_mvp tests.test_g1_eval_ground_truth tests.test_g1_eval_env -v

# 拒绝生产环境
$env:OPENGAUSS_DB = "lng_kb"
$env:MILVUS_COLLECTION = "clause_chunks"
uv run python scripts/run_retrieval_eval_mvp.py ...   # 预期：评测拒绝

# dry-run 烟测（不需 DB）
$env:OPENGAUSS_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
uv run python scripts/run_retrieval_eval_mvp.py `
  --jsonl artifacts/gate1_eval_smoke/smoke_leaves.jsonl `
  --manifest artifacts/gate1_eval_smoke/smoke_manifest.json `
  --questions artifacts/gate1_eval_smoke/smoke_questions.jsonl `
  --dataset-id gate1_g13_accept `
  --dry-run --out artifacts/eval/g1_3_accept_dry

# 全量回归
Remove-Item Env:OPENGAUSS_DB, Env:MILVUS_COLLECTION -ErrorAction SilentlyContinue
uv run python -m unittest discover -s tests -p "test_*.py" -q
```

### dry-run 摘要（2 题）

- `valid_questions`: 2  
- `unmapped_ground_truth` / `ground_truth_not_current`: 空  
- `leaf_id_overlap_warning`: 烟测 5 叶与 baseline ID 重叠（§2.7 告警，预期）

### 真实检索摘要（2 题）

- 输出目录：`artifacts/eval/smoke_pipeline_actual_v3/`
- `valid_questions`: 2
- `hit_questions`: 1
- `returned_total`: 3
- `correct_total`: 1
- `question_accuracy`: `0.5`
- `retrieval_accuracy`: `0.3333333333333333`
- `answer_status_distribution`: `answered=1`、`not_found=1`
- 隔离报告：`artifacts/eval/smoke_pipeline_isolation_v3.json`，I1、I2、I3、I4、I5、I7 全部通过

## G1.3 结论

| 层级 | 判定 |
| --- | --- |
| **脚本与契约、安全闸、报告结构、单测与 E8** | **通过** |
| **真实检索链路（E4/E5 数值、E7 实跑）** | **烟测通过**，已完成真实 `answer_question` 与隔离验收 |

## 实跑闭环待办（G1.3 余量 → G1.4）

- [x] 设置 `OPENGAUSS_PASSWORD`，完成 smoke JSONL 导入评测库
- [x] 同一 shell 使用 `lng_kb_eval` / `clause_chunks_eval`，完成真实检索
- [x] **去掉 `--dry-run`** 跑烟测 2 题，生成 `summary.json`、`details.csv`、`report.md`
- [ ] 团队 Excel 到位后全量跑 → G1.4 报告

正式命令模板见 [`gate1_G1.2_实施记录.md`](gate1_G1.2_实施记录.md) 待办 T4–T5。

---

*本记录由 Gate G1.3 验收生成；烟测实跑已通过，团队 Excel 到位后按同一入口生成正式批次报告。*
