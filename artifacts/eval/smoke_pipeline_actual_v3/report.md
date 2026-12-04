# 检索评测报告 — gate1_smoke_pipeline_actual_v3

- Kingbase: `lng_kb_eval`
- Milvus: `clause_chunks_eval`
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
- 平均延迟 ms: 4411.46

## 输入文件

- 叶子 JSONL: `C:\Users\10650\orca\workspaces\lng_fastapi\智能大脑与子智能体交互\artifacts\gate1_eval_smoke\smoke_leaves.jsonl`
- Manifest: `C:\Users\10650\orca\workspaces\lng_fastapi\智能大脑与子智能体交互\artifacts\gate1_eval_smoke\smoke_manifest.json`
- 问题集: `C:\Users\10650\orca\workspaces\lng_fastapi\智能大脑与子智能体交互\artifacts\gate1_eval_smoke\smoke_questions.jsonl`

## 数据说明

- 评测 JSONL 与 baseline 样例 leaf_id 重叠 5 条（方案 §2.7 告警）


## 未命中问题

| question_id | question | answer_status | correct_leaf_ids | returned_leaf_ids |
| --- | --- | --- | --- | --- |
| SMOKE-002 | 本细则适用范围是什么？ | not_found | ['kb-safety-2026-6a64448cd391'] | [] |
