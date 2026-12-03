# Gate 1 G1.3 检索评测 MVP 验收记录

对应方案：`docs/评测脚本/gate1_精简隔离与检索评测方案.md` §3、§6.2（E1–E8）、Gate G1.3。

验收时间（UTC）：2026-12-03（本机自动化 + dry-run；**未**连评测库实跑 `answer_question`）。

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
| G1.3 | 启动前 `KINGBASE_DB` / `MILVUS_COLLECTION` 非生产 | 设 `lng_kb` 运行 → 退出 | **通过** |
| G1.3 | `--dataset-id` 非 baseline 标签 | `baseline_v1` → 退出 | **通过** |
| E1 | 叶子 JSONL + manifest | 烟测路径 `_read_leaves` + `doc_id` 校验 | **通过** |
| E2 | 映射后 `valid` 整题 `not_current` | `test_g1_eval_ground_truth` | **通过** |
| E3 | citations ≤5 | `citation_leaf_ids` 单测 + `TOP_K=5` | **通过** |
| E4 | 问题准确率与抽查一致 | 需 **评测库实跑** | **待办**（见下文） |
| E5 | 检索准确率分母=实际返回条数 | `compute_metrics` 单测；dry-run 时 `returned_total=0` → `N/A` | **通过（逻辑）** |
| E6 | `summary.json` / `details.csv` / `report.md` | dry-run 输出见 `artifacts/eval/g1_3_accept_dry/` | **通过** |
| E7 | 可重复、不改生产 | dry-run 可重复；实跑依赖 G1.2 隔离 | **部分** |
| E8 | 回归 | `unittest discover` **245** OK（skip 1） | **通过** |

## 已执行命令（可复现）

```powershell
Set-Location <仓库根目录>

# 单测
uv run python -m unittest tests.test_retrieval_eval_mvp tests.test_g1_eval_ground_truth tests.test_g1_eval_env -v

# 拒绝生产环境
$env:KINGBASE_DB = "lng_kb"
$env:MILVUS_COLLECTION = "clause_chunks"
uv run python scripts/run_retrieval_eval_mvp.py ...   # 预期：评测拒绝

# dry-run 烟测（不需 DB）
$env:KINGBASE_DB = "lng_kb_eval"
$env:MILVUS_COLLECTION = "clause_chunks_eval"
uv run python scripts/run_retrieval_eval_mvp.py `
  --jsonl artifacts/gate1_eval_smoke/smoke_leaves.jsonl `
  --manifest artifacts/gate1_eval_smoke/smoke_manifest.json `
  --questions artifacts/gate1_eval_smoke/smoke_questions.jsonl `
  --dataset-id gate1_g13_accept `
  --dry-run --out artifacts/eval/g1_3_accept_dry

# 全量回归
Remove-Item Env:KINGBASE_DB, Env:MILVUS_COLLECTION -ErrorAction SilentlyContinue
uv run python -m unittest discover -s tests -p "test_*.py" -q
```

### dry-run 摘要（2 题）

- `valid_questions`: 2  
- `unmapped_ground_truth` / `ground_truth_not_current`: 空  
- `leaf_id_overlap_warning`: 烟测 5 叶与 baseline ID 重叠（§2.7 告警，预期）

## G1.3 结论

| 层级 | 判定 |
| --- | --- |
| **脚本与契约、安全闸、报告结构、单测与 E8** | **通过** |
| **真实检索链路（E4/E5 数值、E7 实跑）** | **未在本机完成**（无 `KINGBASE_PASSWORD`，未导入 `lng_kb_eval`） |

## 实跑闭环待办（G1.3 余量 → G1.4）

- [ ] 设置 `KINGBASE_PASSWORD`，`run_g1_2_smoke_pipeline.py` 或团队 JSONL 导入评测库  
- [ ] 同一 shell 保持 `lng_kb_eval` / `clause_chunks_eval`  
- [ ] **去掉 `--dry-run`** 跑烟测 2 题，检查 `hit_questions` / citations 与人工预期  
- [ ] 团队 Excel 到位后全量跑 → G1.4 报告  

正式命令模板见 [`gate1_G1.2_实施记录.md`](gate1_G1.2_实施记录.md) 待办 T4–T5。

---

*本记录由 Gate G1.3 验收生成；实跑通过后请在本表更新 E4/E7 为「通过」并附 `summary.json` 摘录。*