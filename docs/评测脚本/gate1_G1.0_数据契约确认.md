# Gate 1 G1.0 数据契约确认

生成时间（UTC）：2026-12-03 08:18:13Z

## 切片与 Manifest

| 项 | 路径 / 值 |
| --- | --- |
| 团队 JSONL | `artifacts\phase2\leaves.jsonl` |
| Manifest | `artifacts\phase2\leaf_manifest.json` |
| 唯一 `doc_id` | `doc-4fdceda99907d368` |
| 叶子条数 | 105 |

约束：全部 `record["doc_id"]` 必须等于 `manifest["source_pdf"]["doc_id"]`；`validate_leaf_record()` 已通过。

## 评测问题与 Excel 列映射

问题集 JSONL：`处理文件\泄漏细则测试用例.jsonl`

评测 Excel 建议列：`question_id, question, correct_locators, doc_name, question_type, notes`

| 问题 JSONL 字段 | 评测 Excel 列 |
| --- | --- |
| `case_id` | `question_id` |
| `question` | `question` |
| `expected_citations` | `correct_locators` |
| `doc_name` | `doc_name` |
| `question_type` | `question_type` |
| `note` | `notes` |

`expected_citations`（列表）映射为 `correct_locators`，多条以 `;` 连接。

### 映射样例（首题）

```json
{
  "question_id": "LEAK-001",
  "question": "泄漏风险等级分为几级？分别叫什么？",
  "correct_locators": "第十五条",
  "doc_name": "国家管网集团站场设备设施泄漏管理细则",
  "question_type": "条款规定类",
  "notes": "与第十四条位置级别四级是本题集中最高频的混淆点。"
}
```

## 校验结果

- 问题条数：76
- `question_id` 无重复
- 无 `correct_locators` 映射的题目：15 道（多为 `not_found`，评测时需用 `correct_leaf_ids` 或单列 `unmapped`）

本文件由 `scripts/confirm_g1_data_contract.py --write-doc` 生成，开评前请先运行校验脚本。
