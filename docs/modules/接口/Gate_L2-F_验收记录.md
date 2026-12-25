> 路径注记：artifacts 下为原批次本地证据，未随文档入库，缺件需从对应批次归档取得。

# Gate L2-F 验收记录

2026-12-07 在 `review/L2-2` 的 Gate E 基线 `f127b19` 上完成 L2 小批量发布评审。两组配对评测均达到方案的检索基线、计划合法性、路径权限和现行引用要求。

## 全量测试与 A2A

- 全量 `pytest` 通过 330 项及 13 个子测试，覆盖现有 A2A、L1 回归和 L2 Gate A 至 F。
- 本地 HTTP 模拟大脑实测了 `/message:stream` 和 `/message:send`。SSE 从 `TASK_STATE_WORKING` 开始，按计划、检索进度、最终结果的顺序发送 Artifact，终态为 `TASK_STATE_COMPLETED`。最终 3 条引用均与现行 KingbaseES 叶子原文一致。
- `/message:send` 返回 `TASK_STATE_COMPLETED`，同一报文重试返回同一任务。取消、断流和重启回收由现有 A2A 测试覆盖。
- Gate F 回归测试验证了非法候选回退、有界再规划、Executor 异常后 L1 回退的计数口径，以及引用缺失或原文不一致时的回查结果。

## 同题集检索对比

每批的 L1、L2 使用相同的问题、ground truth、KingbaseES 数据库和 Milvus 集合。L1 关闭 Planner 和 Executor，L2 开启两者。向量检索使用本地 `bge-m3`，本体统一使用 `EmptyOntologyClient`。两批样本各自使用新建的评测数据库和集合。

| 批次 | 模式 | `valid_questions` | `question_accuracy` | `retrieval_accuracy` | 通过原文回查的引用 |
| --- | --- | ---: | ---: | ---: | ---: |
| 既有烟测，5 个叶子 | L1 | 2 | 50.00% | 33.33% | 3/3 |
| 既有烟测，5 个叶子 | L2 | 2 | 50.00% | 33.33% | 3/3 |
| 扩展抽检，9 个叶子 | L1 | 4 | 75.00% | 45.45% | 11/11 |
| 扩展抽检，9 个叶子 | L2 | 4 | 75.00% | 45.45% | 11/11 |

既有烟测复现了 Gate 1 的 1/2 题目命中率和 1/3 检索准确率。扩展抽检在原两题上加入 `LEAK-017` 和 `LEAK-057`，复用测试题中的预期条款定位。两题均执行了空本体、关键词和向量步骤，最终引用来自关系库的现行叶子。`LEAK-057` 的三个 Demand 完成了各自的必跑路径。 [Gate 1 基线](../../../artifacts/eval/smoke_pipeline_actual_v3/summary.json) · [烟测对比](../../../artifacts/eval/l2_gate_f_smoke/comparison.json) · [抽检对比](../../../artifacts/eval/l2_gate_f_sample/comparison.json) · [抽检逐题证据](../../../artifacts/eval/l2_gate_f_sample/l2/details.csv)

## L2 计划指标

| 指标 | 既有烟测 | 扩展抽检 | 计数口径 |
| --- | ---: | ---: | --- |
| `plan_valid_rate` | 100%（2/2） | 100%（4/4） | 已映射 ground truth 且进入 `knowledge` 的题中，发布初始计划且各发布计划通过 Validator 的比例 |
| `required_path_recall` | 100%（4/4） | 100%（14/14） | 对每个 Demand，按执行观察结果统计完成的必跑路径 |
| `unauthorized_path_rate` | 0%（0/2） | 0%（0/4） | 已发布计划中违反路径白名单、Demand 路径授权或动作路径映射的比例 |
| `execution_success_rate` | 100%（2/2） | 100%（4/4） | 已生成计划的题中，L2 Executor 返回 `completed` 的比例 |
| `replan_rate` | 0%（0/2） | 0%（0/4） | 进入评测的知识题中，实际触发补充规划的比例 |

两批最终实跑的 6 次初始计划均来自真实 Planner，`plan_source=llm`。初跑发现模型会遗漏 `schema` 或生成契约之外的字段，已在 `lng.local.l2_planner_prompt/v2` 中提供现有 `TaskPlan` JSON Schema、动作路径映射和复合问题类型规则。逐题 `plan_evaluation` 记录实际计划来源、校验代码、Demand 路径和再规划次数。`citation_audit` 逐条记录现行原文回查结论。 [烟测 L2 汇总](../../../artifacts/eval/l2_gate_f_smoke/l2/summary.json) · [抽检 L2 汇总](../../../artifacts/eval/l2_gate_f_sample/l2/summary.json)

## 已知限制

- `SMOKE-002` 在 L1 和 L2 中均返回 `not_found`。该题的标准叶子是第二条，仍计入 `valid_questions`。
- 本轮使用两组小批量样本，`question_accuracy` 沿用 Top-5 命中任一正确叶子的口径。
- 本体证据覆盖空适配器降级。补充规划由故障注入测试触发，正常实库样本均在初始计划中完成。
- 真实智能大脑联调、正式契约确认和上线准备在 L2 版本验收后另行安排。

## 复跑

在项目根目录运行，连接已装载烟测数据的专用数据库和集合。本次复用了主工作区的 Planner 配置。复跑时可通过环境或当前项目 `.env` 提供 `LLM_BASE_URL`、`LLM_MODEL` 和 `LLM_API_KEY`，用 `L2_PLANNER_MODEL` 单独指定 Planner 模型。

```powershell
$env:OPENGAUSS_DB = 'lng_kb_l2_gate_f'
$env:MILVUS_COLLECTION = 'clause_chunks_l2_gate_f'
$env:L2_PLANNER_PROVIDER = 'openai_compatible'
.\.venv\Scripts\python.exe -m scripts.run_retrieval_eval_mvp `
  --jsonl artifacts/gate1_eval_smoke/smoke_leaves.jsonl `
  --manifest artifacts/gate1_eval_smoke/smoke_manifest.json `
  --questions artifacts/gate1_eval_smoke/smoke_questions.jsonl `
  --dataset-id gate_l2_f_smoke --compare-l2
```

扩展抽检使用 `lng_kb_l2_gate_f_sample`、`clause_chunks_l2_gate_f_sample` 和 [已保存的输入样本](../../../artifacts/eval/l2_gate_f_sample/input/questions.jsonl)。叶子与 manifest 位于同一目录。`--compare-l2` 在输出目录生成 `comparison.json` 和两模式各自的 `summary.json`、`details.csv`、`report.md`，实跑检查失败时返回退出码 `1`。
