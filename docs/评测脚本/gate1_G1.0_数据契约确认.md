# Gate 1 G1.0 数据契约确认

生成时间（UTC）：2026-12-03 09:34:22Z

## G1.0 占位阶段声明

当前默认路径三份文件均为**示例数据**：

- **不计入正式检索准确率**；
- 不写入 Kingbase / Milvus；
- 同事交付正式切片与问题 Excel 后，仅替换 `--jsonl` / `--manifest` / `--questions`（或正式 Excel）路径，**不重写**评测脚本。

G1.0 本阶段完成标准：**三种输入格式已定**、与后续评测 Excel 契约一致、示例已标记。下表 locator 对账为**示例演练**，退出码 1 仅表示示例引用未与 baseline `locator` 对齐，**不表示正式 Gate 开评已通过**。


## 三种输入文件格式（与评测脚本契约）

### 1. 叶子 JSONL（团队切片 / 当前示例 baseline）

每行一个 JSON 对象，字段集合与 `app.leaf_schema.LEAF_FIELDS` **完全一致**（不能多、不能少），并通过 `validate_leaf_record()`：

`leaf_id`, `doc_id`, `doc_name`, `title_name`, `locator`, `leaf_type`, `question_types`, `text`, `keywords`, `obligation`, `limit_name`, `limit_value`, `limit_unit`, `limit_condition`, `work_type`, `post`, `equipment_type`, `area`, `hazard`, `safety_topic`, `level`, `valid`, `ontology_refs`

额外：同一批次仅允许一个 `doc_id`，且须与 manifest 中 `source_pdf.doc_id` 一致。

### 2. Manifest JSON

`manifest["source_pdf"]` 必须包含以下 6 个键：

| 键 | 说明 |
| --- | --- |
| `doc_id` | 文档 ID |
| `doc_name` | 文档名称 |
| `level` | 如集团级 |
| `valid` | 如现行 |
| `sha256` | 源 PDF 摘要 |
| `pages` | 页数 |

### 3. 问题 JSONL（可选中间格式；正式交付可为 Excel）

每行**必填**字段：``case_id`, `question`, `question_type`, `doc_name``

标准答案字段（与评测 Excel 对齐，**至少一种**）：

| 字段 | 何时使用 |
| --- | --- |
| `correct_leaf_ids` / `correct_locators` | **正式交付**；至少填一列，可多值 `;` 或 `,` |
| `expected_citations` | **仅占位旧 JSONL**；仅当该行**不含** `correct_leaf_ids`、`correct_locators` 键时才读取，并映射到 `correct_locators` |

正式数据若已含 `correct_leaf_ids` 或 `correct_locators`，**不再**合并 `expected_citations`，避免新旧字段冲突导致误 unmapped。

## 正式评测 Excel 列契约（`run_retrieval_eval_mvp` 输入）

列（顺序建议如下）：`question_id, question, correct_leaf_ids, correct_locators, doc_name, question_type, notes`

| 规则 | 说明 |
| --- | --- |
| 标准答案列 | `correct_leaf_ids` 与 `correct_locators` **至少填一列**，可同时填写 |
| 多值分隔 | 两列均支持 `;` 或 `,` 分隔多个 token |
| 映射裁决 | 合并 token 后按 Gate §3.4 映射；任一失败则整题 `unmapped_ground_truth`（无单独 `unmapped` 列） |
| `correct_leaf_ids` | 交付时由团队填写；占位泄漏细则 JSONL 无此字段，演练行留空 |

### 占位问题 JSONL → Excel 列（仅示例）

| 问题 JSONL 字段 | 评测 Excel 列 |
| --- | --- |
| `case_id` | `question_id` |
| `question` | `question` |
| `expected_citations` | `correct_locators` |
| `doc_name` | `doc_name` |
| `question_type` | `question_type` |
| `note` | `notes` |

`expected_citations` 在示例中填入 `correct_locators`；`correct_leaf_ids` 留空。

### 示例 Excel 首行样例

```json
{
  "question_id": "LEAK-001",
  "question": "泄漏风险等级分为几级？分别叫什么？",
  "correct_leaf_ids": "",
  "correct_locators": "第十五条",
  "doc_name": "国家管网集团站场设备设施泄漏管理细则",
  "question_type": "条款规定类",
  "notes": "与第十四条位置级别四级是本题集中最高频的混淆点。"
}
```

## 当前文件路径与角色

| 输入 | 路径 | 角色 |
| --- | --- | --- |
| 叶子 JSONL | `artifacts\phase2\leaves.jsonl` | **示例：baseline 105 条结构样例** |
| Manifest | `artifacts\phase2\leaf_manifest.json` | 与示例 baseline 配套 |
| 问题 | `处理文件\泄漏细则测试用例.jsonl` | **示例：泄漏细则 76 题（不计正式准确率）** |

| 项 | 值 |
| --- | --- |
| `doc_id` | `doc-4fdceda99907d368` |
| 叶子条数 | 105 |
| 问题条数 | 76 |

## 示例 locator 对账（相对 baseline `locator`）

**仅示例演练；不计入正式准确率。**

| 口径 | 题数 |
| --- | --- |
| 整题映射成功 | 38 |
| 无标准答案 token → 整题 unmapped | 15 |
| 引用与 `locator` 不一致 → 整题 unmapped | 23 |
| 合计 | 76 |

### 空引用示例题（15 道）

整题记 `unmapped_ground_truth`，不进入正式评测有效题分母；**不**按「系统正确 not_found」计分。交付时可用 `correct_leaf_ids` 或留空两列，由脚本按 §3.4 整题裁决。

`question_id`：`LEAK-046`, `LEAK-047`, `LEAK-048`, `LEAK-049`, `LEAK-050`, `LEAK-055`, `LEAK-056`, `LEAK-061`, `LEAK-062`, `LEAK-063`, `LEAK-064`, `LEAK-065`, `LEAK-066`, `LEAK-067`, `LEAK-070`

### 标准答案非 `现行`（0 道）

整题记 `ground_truth_not_current`，不进入有效题分母。

### locator 未对齐示例题（23 道）

典型原因：叶子 `locator` 已切到条、款（如 `第十九条（一）`），示例仍写 `第十九条`、`附件 1` 等。

- `LEAK-006`：引用 ['第十九条']，无法映射 token ['第十九条']
- `LEAK-009`：引用 ['第十四条']，无法映射 token ['第十四条']
- `LEAK-010`：引用 ['第十三条']，无法映射 token ['第十三条']
- `LEAK-016`：引用 ['第十九条']，无法映射 token ['第十九条']
- `LEAK-018`：引用 ['第六条']，无法映射 token ['第六条']
- `LEAK-023`：引用 ['附件 2 第 2 条']，无法映射 token ['附件 2 第 2 条']
- `LEAK-025`：引用 ['第十五条', '附件 1']，无法映射 token ['附件 1']
- `LEAK-026`：引用 ['第十五条', '附件 1']，无法映射 token ['附件 1']
- `LEAK-035`：引用 ['第十三条', '第十四条', '附件 1']，无法映射 token ['第十三条', '第十四条', '附件 1']
- `LEAK-036`：引用 ['第十四条', '第十五条']，无法映射 token ['第十四条']
- `LEAK-038`：引用 ['第二十七条', '第二十八条']，无法映射 token ['第二十七条', '第二十八条']
- `LEAK-039`：引用 ['第十五条', '附件 1']，无法映射 token ['附件 1']
- `LEAK-040`：引用 ['第十六条', '附件 2']，无法映射 token ['附件 2']
- `LEAK-041`：引用 ['第三章第四节', '第二十二条—第二十六条']，无法映射 token ['第三章第四节', '第二十二条—第二十六条']
- `LEAK-042`：引用 ['第二十七条', '第二十八条', '第二十九条']，无法映射 token ['第二十七条', '第二十八条', '第二十九条']
- `LEAK-053`：引用 ['第十五条', '第十四条']，无法映射 token ['第十四条']
- `LEAK-054`：引用 ['第十九条']，无法映射 token ['第十九条']
- `LEAK-058`：引用 ['第十九条', '第十七条（一）']，无法映射 token ['第十九条']
- `LEAK-072`：引用 ['第十九条']，无法映射 token ['第十九条']
- `LEAK-M01`：引用 ['（国标）受限空间作业氧含量条款', '（公司规程）受限空间作业氧含量条款']，无法映射 token ['（国标）受限空间作业氧含量条款', '（公司规程）受限空间作业氧含量条款']
- `LEAK-M02`：引用 ['（两份现行文件的风力上限条款）']，无法映射 token ['（两份现行文件的风力上限条款）']
- `LEAK-M03`：引用 ['（国标）雷雨禁止吊装条款', '（公司规程）风力条件条款']，无法映射 token ['（国标）雷雨禁止吊装条款', '（公司规程）风力条件条款']
- `LEAK-M04`：引用 ['（集团级）动火审批职责条款', '（站场级）动火审批职责条款']，无法映射 token ['（集团级）动火审批职责条款', '（站场级）动火审批职责条款']


**退出码**：示例默认路径且存在 unmapped/not_current → **1**；正式批次格式合法 → **0**（unmapped 写入报告）。正式开评前须替换示例文件；正式批次对账报告中的 unmapped 与 not_current 仅作分母排除清单。

### 与 G1.4 开评关系

- **不要求** `ground_truth_mapping_ok == question_count` 才能跑检索评测或生成 G1.4 报告。
- 对账阶段的 unmapped / not_current 题在 `run_retrieval_eval_mvp.py` 中同样逐题移出有效分母；**其余题照常计准确率**。
- 仅当叶子 JSONL、manifest、问题文件**结构不合法**（缺字段、多 `doc_id` 等）时，契约脚本才应以非 0 退出。

本文件由 `scripts/confirm_g1_data_contract.py --write-doc` 生成。
