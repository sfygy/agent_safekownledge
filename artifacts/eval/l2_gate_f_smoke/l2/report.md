# 检索评测报告 — gate_l2_f_smoke

- Kingbase: `lng_kb_l2_gate_f`
- Milvus: `clause_chunks_l2_gate_f`
- 运行模式: 真实检索
- 总题数: 2
- 有效题数: 2
- 命中题数: 1
- 实际检索切片数量: 3
- 正确切片数量: 1
- 标准答案切片数量: 2
- 问题准确率: 0.5
- 检索准确率: 0.3333333333333333（分母为实际返回条数 3）
- 平均返回条数 avg_returned: 1.5
- 平均延迟 ms: 9549.58

## 输入文件

- 叶子 JSONL: `artifacts/gate1_eval_smoke/smoke_leaves.jsonl`
- Manifest: `artifacts/gate1_eval_smoke/smoke_manifest.json`
- 问题集: `artifacts/gate1_eval_smoke/smoke_questions.jsonl`

## 最终引用回查

- 现行叶子原文核验通过 3 / 3 条

## L2 计划指标

- `plan_valid_rate` = 1.0
- `required_path_recall` = 1.0
- `unauthorized_path_rate` = 0.0
- `execution_success_rate` = 1.0
- `replan_rate` = 0.0

## 数据说明

- 评测 JSONL 与 baseline 样例 leaf_id 重叠 5 条（方案 §2.7 告警）


## 未命中问题

| question_id | question | answer_status | correct_leaf_ids | returned_leaf_ids |
| --- | --- | --- | --- | --- |
| SMOKE-002 | 本细则适用范围是什么？ | not_found | ['kb-safety-2026-6a64448cd391'] | [] |
