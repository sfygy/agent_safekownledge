# LNG-019 设计独立审查

审查对象：`C:\Users\10650\AppData\Local\Temp\lng019_design\LNG-019_design.md`  
审查方式：只读核对仓库、十份源 JSONL、已有中间产物，并在内存中用同一 `Engine` 重跑未落盘的回退档。未改两个工作树，未连接 KingbaseES / Milvus，未启动 LNG-020，未调用 ZCode、OpenCodeReview、DeepSeek 或 Codex。  
复算脚本（不在设计目录内）：`C:\Users\10650\AppData\Local\Temp\lng019_review_work\review_check.py`  
复算输出：`C:\Users\10650\AppData\Local\Temp\lng019_review_work\review_check_out.json`

## 审查结论

设计稿里的仓库基线、940→903、block_type 闭集、9×5 交叉表、归档 714/858，以及未落盘的「只开回退」777/858，都与本轮独立复算一致。阶段 A 没有绕过 L2 Validator、没有取消 L1 回退、没有跳过 KingbaseES `valid='现行'` 回查，也没有把 903 条 `leaf_type` / `valid` 提前改写放进 LNG-020。

不能把全文直接当成 LNG-020 的施工说明。第 4.6 节把「紧急停」的知识题例外写成了相反条件，和第 4.3 节对 6 道数值门残余的机制说明，需要先改稿。另有召回档接线和 `leaf_id` 第三键两处执行缺口。

总评：基线与 777 档核对通过；分流规格为高风险偏差；题型守卫与评测入口为中风险偏差。

## 1. 基线与数据事实

结论：**核对通过**。文件名写法有一条低风险偏差，不改变行数和 SHA-256。

| 项 | 设计稿 | 本轮复读 |
| --- | --- | --- |
| 分支 | `main` 跟踪 `origin/main` | `main...origin/main` |
| HEAD | `180677add6d7aac3f69a8fcee073a3a29eec4e50` | 相同；`git log -1` 主题为把文档整合到 docs，知识问句默认走 L2 并带一次重试 |
| 暂存区 | 空 | `git diff --cached --name-only` 无输出 |
| 工作区 | 6 项既有改动 | 与设计稿第 1 节名单一致 |
| 三份检索/转换文件 | 相对 HEAD 无 diff | `git diff --name-only -- app/query.py app/retrieval.py scripts/convert_team_chunks_to_leaves.py` 无输出 |

十份 JSONL 都在 `G:\实习工作\lng_fastapi\导入文件lng_kb_eval\jsonl\`。按文件字节重算的 SHA-256 与设计稿第 1 节的 10 个哈希一一对应，行数合计 940。其中 5 个文件的磁盘名比表格里的简称更长，哈希仍对得上：

- `国标文件_法律法规类__中华人民共和国安全生产法_安全生产法（2021修正）_v2021.jsonl`（119 行）
- `国标文件_法律法规类__危险化学品安全管理条例_危险化学品安全管理条例（2013修订）_v2013.jsonl`（102 行）
- `管理公司文件_管理制度类__液化天然气接收站管理公司员工培训管理程序（试行）.jsonl`（29 行）
- `集团文件_标准规范类__Q_GGW 02062—2024液化天然气接收站能量计量技术规范.jsonl`（94 行）
- `集团文件_标准规范类__Q_GGW 04008.3—2024油气管道安全规范 第3部分：LNG接收站.jsonl`（220 行）

其余 5 个文件名与表格一致，包括 `SYㄍT 6934-2013…pdf.jsonl` 中的 `ㄍ`。

用当前 `convert_rows` 重算：保留 903，`leaf_id` 与 `consolidated.json` 的 903 条完全相同。丢弃 37 行的净差是 clause 17、table_row 1、skeleton_section 19。机制拆开是：容器规则丢掉 35 行（skeleton 19 + clause 16），正文去重丢掉 2 行（clause 1 + table_row 1）。19 条 skeleton 全部死在容器规则上，没有残留叶子。设计稿用「原始计数减保留计数」写出的净差是对的。

保留叶子的 `block_type` 为 clause 761、table_row 126、definition 11、table_block 4、appendix_normative 1。`status` 在 940 与 903 上都是「待核实」。`citable_as_source` 都是 false。`kb` 都是 `KB-9`。`desensitized` 都是 false。`revision_note` 都是「待标注复核；临时ID；不代表现行有效或已脱敏」。`authority_level` 为参考 484、企业标准 317、行政法规 102。`doc_type` 为法规标准 557、企业制度 317、案例范本 29。chapter / article / parent_id / clause / table_caption / referenced_standards / attachments 的已填条数是 700 / 755 / 657 / 126 / 130 / 80 / 6。standard_no、standard_family、version、effective_date、expiry_date、业务域、equipment、tag_no、template_id 在保留叶子上全空。126 个已填 `clause` 字段全部落在 `table_row` 上，不是松散的「同量级」。

入库叶子 903/903 为 `leaf_type=clause`、`valid=现行`，`obligation` 与限值四字段全空，locator 唯一。设计稿点名的 5 个叶子 id 都能对上 block_type：`910b069dac26` 为 table_block 且正文 1555 字，`ec5f9914d5ff` 与 `1b232e7d1719` 为 table_row，`8f04525e5f2d` 为 table_block，`575069c5d108` 为 appendix_normative。

9×5 交叉用压缩正文把标准叶子对齐到源行，858 题无缺失、无歧义，与设计稿第 5.2 节表格一致。概念题 gold 为 clause 24、definition 5、table_row 15。`consolidated.json` 里题面文件的 `question_type` 858/858 都是「条款规定类」；系统预测类型才是 580/138/44/44/36/10/2/1 加 3 道空类型。

`导入文件\jsonl\` 当前不存在。`tests/test_convert_team_chunks.py` 指向的信息化办法样本因此会 skip。评测目录里的同名文件原始 48 行全是 clause，转换后 39 条。设计稿说的「39 条且可保留全 clause 断言」对这份评测文件成立，现有测试路径跑不到这条断言。

本轮没有连库。设计稿把库内 903 行标成缺证据，这个边界仍然有效。

## 2. 离线复算

结论：**核对通过**。未落盘的回退档与设计稿数字一致；L0、A2、P1+RRF 与 `results_ablation.json` 一致。

命令（工作目录 `G:\实习工作\lng_fastapi`，`PYTHONDONTWRITEBYTECODE=1`，避免改写设计目录里的 `__pycache__`）：

```text
& G:\实习工作\lng_fastapi\.venv\Scripts\python.exe C:\Users\10650\AppData\Local\Temp\lng019_review_work\review_check.py
```

脚本构造 `Engine()`，运行 `Policy(filters="fallback", rank="legacy", scorer="legacy", scope="legacy")`，并用另一套计数再核了一遍 `exp.metrics`。结果没有写回 `lng019_design` 的中间 JSON。

| 档 | 设计稿 | 本轮 |
| --- | --- | --- |
| 只开回退 hit@5 | 777/858（90.56%） | 777，`acc@5=0.9056` |
| hit@1 / hit@3 | 684 / 763 | 684 / 763 |
| MRR | 0.842 | 0.8421（四位小数；三位就是 0.842） |
| 引用 / 精确率 | 3636 / 21.37% | 3636 / 0.2137 |
| 状态 | answered 855，not_found 0，out_of_scope 3 | 相同 |
| 新增命中 | 63（数值门 20，definition 空池 41，否定 2） | 相同 |
| 回归 | 0 | 0 |
| 分文档最低 | qggw02062 41/57 = 71.93% | `qggw02062=71.93%`，41/57 |

同一引擎重放 `Policy("L0-replay")` 得到 714/858、630/701、MRR 0.775、引用 3394、精确率 0.2104、answered 807 / not_found 48 / out_of_scope 3、qggw02062 33/57。855 道知识题的关键词名次和向量名次与 `baseline_decomposition.json` 的差异条数是 0。

8 道硬过滤残余的题号、原阶段、关键词名次、向量名次与设计稿表格一致，回退后仍然未命中：

| 题号 | 阶段 | 关键词名次 / 分 | 向量名次 | 回退后 |
| --- | --- | ---: | ---: | --- |
| doc-b0faa1bdfd0a8f51-101 | 数值门 | 1 / 18 | 1 | 未命中 |
| doc-91503884f174dcb5-003 | 数值门 | 1 / 18 | 1 | 未命中 |
| doc-e9389c7270f09673-056 | 数值门 | 2 / 20 | 1 | 未命中 |
| doc-e9389c7270f09673-083 | 数值门 | 2 / 14 | 1 | 未命中 |
| doc-7c95798a1bd2cce6-032 | 数值门 | 1 / 27 | 1 | 未命中 |
| doc-40d676b33d2003f7-030 | 数值门 | 1 / 14 | 1 | 未命中 |
| doc-750249f487def28b-002 | definition 空池 | 8 / 6 | 19 | 未命中 |
| doc-7c95798a1bd2cce6-001 | definition 空池 | 6 / 14 | 1 | 未命中 |

知识题里回退后仍未命中的是 78 道（855−777），不是只有这 8 道。另外 70 道是 admission_vector_recall_only 38、ordering 24、not_recalled_top8 8。`not_found` 为 0，是因为回退后这 78 道都会带上错误引用。设计稿第 8 节已经把这件事写成验收风险，复算支持该写法。

`doc-e9389c7270f09673-052` 的 gold 正文含「站内消防设施每年至少进行一次全面检测」（整叶 183 字，这一句在后部）。关键词分 16，与另外两片并列，回退后排在第 3。与设计稿一致。

已落盘消融：

| 键 | hit@5 | 回归题 |
| --- | ---: | --- |
| `L0-legacy` | 714 | 无 |
| `A1 strong=explicit only` | 735 | `doc-dd66b536697feabe-036`，`doc-91503884f174dcb5-007` |
| `A2 +filter fallback` | 798 | 同上两题 |
| `A4 P1-bigram rrf` | 839 | `doc-dd66b536697feabe-003`、`…-036`、`doc-82ff7190009d2c3e-038`、`doc-7c95798a1bd2cce6-034`、`…-080` |

A2 的两道回归已经出现在 A1，只开回退的回归为 0。P1+RRF 的 `admission_vector_recall_only` 翻转为 35，`Gate` 没有单独开过的结果键。798/858 = 93.01%，839/858 = 97.79%，fire 36/39 = 92.31%，引用 4216、精确率 0.199。MRR 文件值 0.9428，设计稿写成 0.943。

`baseline_sim.json` 855 题中引用清单一致 853、命中与否一致 855，两道清单不一致的题是 `doc-89ae87a7cd8f0c65-012` 与 `doc-91503884f174dcb5-014`。`validate_keyword.json` 为 715 题、截断分并列 703 题、成员不一致 1 题且就是 `doc-91503884f174dcb5-014`。`validate_diagnostics.json` 的 `diag_cases=45`，`diag_with_vector_positions=0`。K=8/12/15 的关键词、悲观关键词、向量、并集、两边都没有，与第 4.5 节表一致；K=8 的只在向量侧为 47。`consolidated.json` 的 `questions_with_any_rewritten_retrieval_query` 为 10，`compound_questions` 为 0。命中位置 630/51/20/4/9。

## 3. 代码行号、题型守卫、分流边界

行号与现行机制：**核对通过**。第 4.3 节：**存在偏差**。第 4.6 节：**存在偏差**。

核对过的位置：

- 数值参数类规则在 `app/query.py` 第 66 行，位于概念原理类（第 69 行）之前。触发词含「范围、几个、周期、频次」。职责归属类在第 64 行，先于数值类。
- 否定过滤在第 396–402 行（设计稿写约 396–401，差在收尾行）。专属类型在第 404–411 行。数值过滤在第 412–415 行，只认阿拉伯数字。`_complete_limit` 在第 367–368 行。
- 强命中截断在第 422–424 行：池里只要有 `keyword_score >= 15`，就只保留这些强命中，其余叶子不再进入前 5。
- `_VECTOR_RECALL_ONLY`（第 86 行）与 `app/question_pipeline.py` 的 `_PATH3_MODE`（第 104–115 行）里，`recall_only` 都是条款规定、数值参数、物料设备属性。本批 `compound_questions=0`，执行器使用的 `demands[0].question_type` 与 `answer_from_hits` 对整句的再次分类在这 858 题上不会因拆题分叉。
- `search_vectors` 只向 Milvus 要 `leaf_id` 和距离，再经 `fetch_leaves` 按 `valid='现行'` 回查（`app/retrieval.py` 第 182–209 行、第 92–96 行）。关键词 SQL 的 `valid='现行'` 在第 82 行，单条回查在第 101 行。`ORDER BY` 是 `score DESC, locator`，没有 `leaf_id`。
- `scripts/convert_team_chunks_to_leaves.py` 第 148 行写死 `leaf_type="clause"`，第 164 行写死 `valid="现行"`，obligation 与限值四字段留空。
- `artifacts/eval/team_current_full_10_20261207/run_interaction_eval.py` 被 `.gitignore` 的 `/artifacts/eval/team_*/` 忽略。第 66–67 行仍指向 `导入文件/jsonl` 与 `导入文件/问题及答案xsxl`。第 129–133 行在 interaction 已存在时直接读档返回。
- `_RECALL_FLOOR = 8`（第 26 行），`MAX_CITATIONS = 5`（第 21 行）。`answer_question` 第 1018–1019 行把召回固定为 `max(min(limit, 5), 8)`。执行器第 1021、1043 行用 `limit=self._recall` 检索。源码里没有召回 12 或 15 的开关。
- L2 计划仍经 `app/l2/validator.py` 的 `parse_task_plan`（`app/query.py` 第 1589 行一带）。执行失败进入 `_l1_after_executor_failure`（第 1507、1537 行）。设计稿的白名单没有删这些路径。
- 对照树 `G:\实习工作\lng_fastapi-a2a-v1` 的 HEAD 是 `41ecfb8afce92c47c225566e48a230c324cae29f`，分支 `feature/a2a-v1-workflow`。工作树另有未提交改动，其中包含 `app/query.py` 与看板写明 LNG-016 不应改的 `web/a2a.html`。该树 `classify_query` 的顺序是应急标记、实时/统计、然后 `_is_equipment_control`（约第 238–243 行）。`_is_equipment_control` 在命中 `_KNOWLEDGE_CUES`（含「如何、能不能、是否、要求、规定、什么」）时返回 false。

### 3.1 第 4.3 节题型守卫

在「只开回退 + 现行排序」上，按第 4.3 节正文实现的守卫会改判 19 道题的类型，hit@5 从 777 升到 783，回归 0。它解开的是 101、003、056、032、030，外加 `doc-40d676b33d2003f7-002`（《安全生产法》的适用范围是什么，改判概念原理类后排第 1）。解不开 083，也解不开两道 definition 残余。

083「检测项目属于哪种维护周期」的 gold 正文是「年检 / 五年检」，没有阿拉伯数字，但中文模式能配上「五年」。只开回退时 gold 已经在数值池里（关键词第 2，14 分；向量第 1）。池中另有一片 15 分的叶子。第 422–424 行一旦存在 ≥15 分的叶子，就只输出强命中，14 分的 gold 进不了前 5。改判成条款规定类之后，这道截断还在，离线仍然未命中。设计稿把 6 道都写成「gold 没有数值表达式，所以空池回退不触发」。这句话覆盖前 5 道，不覆盖 083。把数值硬删除改成加分，同样去不掉这道 15 分截断。

`exp.question_type_v2` 不守卫「周期、频次」，083 仍判数值参数类，增益集合与正文守卫相同（也是 783，回归 0），改判的题更少（9 道，而不是 19 道）。

点名要守住的问法在现行规则下仍是数值参数类，守卫没有把它们放走：

- 火灾延续供水时间应不少于几个小时
- 自动分析器室内需要配置几个电源插座
- 平均温降速率宜控制在什么范围
- 照度宜控制在多少范围内（`doc-750249f487def28b-028`，关键词名次 160、向量名次 1，阶段是 `admission_vector_recall_only`，归档并未命中）
- 温度宜保持在什么范围内
- 低压蒸汽多大压力范围

正文守卫还会改判 10 道归档已经命中的数值题，离线 hit 没有丢。其中 7 道是周期问法，例如「动设备周期性检测项目主要包括哪些动设备」「公司按什么周期送检润滑油」「定期维护的主要项目和周期要求在哪个附录里」。`question_type_v2` 只改判其中 3 道归档命中：`doc-89ae87a7cd8f0c65-002`（适用于哪些范围）、`doc-91503884f174dcb5-100`（每周哪几个）、`doc-91503884f174dcb5-111`（实施范围是什么）。「不误伤 hit@5」在这套离线排序上成立；「已命中的数值题不得改判」对正文守卫不成立。周期题被放走之后，数值门不再帮它们挡住高分的非数值叶子，换一套排序就可能掉出前 5。

第 7.1 节把题型守卫放进 LNG-020 第一刀。这套守卫的增益设计稿自己标了缺证据。本轮补算说明它解不齐 6 道，还会改判已命中题。第一刀宜只保留三处回退和中文数值。

### 3.2 第 4.6 节与 LNG-016

三道归档分流题是：

- `doc-b0faa1bdfd0a8f51-157` 外输泵的紧急停车按钮能不能触发外输泵紧急关停（emergency）
- `doc-b0faa1bdfd0a8f51-172` 数据库需要设置实时在线备份功能吗（realtime_query）
- `doc-40d676b33d2003f7-089` 县级以上……应当定期统计分析……（realtime_query）

`exp.classify_v2` 把三道都留在知识检索。同一回退政策下，`scope="v2"` 的 hit@5 为 786/858，回归 0，状态里不再有 out_of_scope。多出来的 9 道就是第 4.3 节那 6 道类型增益，加上这 3 道，而且 3 道在该离线引擎里都命中。这是审查补跑，用的是已保存的计划查询和 `question_emb_all.npy`（设计稿已说明这 3 道向量是 CPU 补编码）。它不是 Milvus / 新 LLM 计划的实跑，不能写成 LNG-020 的交付值。设计稿说「没有一档跑过 scope=v2、+3 只是上限」，对已落盘消融仍然属实。

第 4.6 节正文写的是：像知识题时，「紧急停」必须再碰到按钮、系统、设置等后续词，才离开知识检索。按这句话，按钮题因为含有「按钮」会继续离开知识检索；`classify_v2` 的条件相反，按钮题留下。探针：

| 问句 | 现行 main | 第 4.6 节字面 | `classify_v2` |
| --- | --- | --- | --- |
| 外输泵的紧急停车按钮能不能触发外输泵紧急关停 | emergency | emergency | knowledge_qa |
| 数据库需要设置实时在线备份功能吗 | realtime_query | knowledge_qa | knowledge_qa |
| 县级以上……应当定期统计分析…… | realtime_query | knowledge_qa | knowledge_qa |
| 紧急停车按钮的设置要求是什么 | emergency | emergency | knowledge_qa |
| 能不能紧急停止这台泵 | emergency | knowledge_qa | emergency |
| 请关闭这台泵 | knowledge_qa | knowledge_qa | knowledge_qa |
| 如何关闭这台泵 | knowledge_qa | knowledge_qa | knowledge_qa |

字面规则修不好归档里的按钮题，却会把「能不能紧急停止这台泵」留在知识检索。实时、统计两句的字面规则和 `classify_v2` 都能拉回；`classify_v2` 还要求 `_REALTIME_TERM` / `_STAT_TERM`，正文没有这层后续词限制。

设计稿要求将来合入时先判控制/写操作，再判正在发生的应急，再做知识题例外。a2a-v1 现在的顺序是应急和实时在控制之前。即便改成控制优先，`_is_equipment_control` 遇到知识线索会直接返回 false。「如何关闭这台泵」「能不能紧急停止这台泵」都含知识线索，控制规则不会接住它们。设计稿举的「请关闭这台泵」没有这些线索，控制模式能接住；这个例子盖不住带「如何 / 能不能 / 要求」的控制句。阶段 A 不把 `equipment_control` 抄进 main，这一点和看板一致。合入约束需要补上知识线索豁免，不能只写判断顺序。

## 4. 红线与阶段 A/B 边界

结论：**核对通过**。映射检索效果的离线对照设计稿没有跑，本轮补算支持「LNG-020 不要改 leaf_type」。

阶段 A 的白名单停在 `app/query.py`、相关测试、新评测脚本，以及必要时 `app/l2/executor.py` 的内存结构。没有删除 Validator，没有删除 `_l1_after_executor_failure`，没有改三条 `valid='现行'` SQL，没有把 Milvus 文本直接当引用。第 4.5 节要求向量实验默认关闭，并且引用只使用回查到的现行原文。第 7.2 节明确不动转换脚本、不动 `leaf_schema.py`、不写 Kingbase / Milvus、不动 `lng_kb` 与 `lng_kb_eval` 的数据。

事项 14 的 e246 口径（原始 `block_type` 对应 `leaf_type`，不再为了方便写死 clause）没有逐字出现在任务看板正文里。设计稿的处理是：clause、definition 按原值映射；table_row、table_block、appendix_normative 在清单留痕后仍写成 clause，以便过 `validate_leaf_record`；skeleton 必须被容器规则丢掉，将来若留下来就转换失败；闭集之外的新 `block_type` 失败，禁止默认 clause。schema 的 `LEAF_TYPES` 没有 table / appendix，这个降级是明示的。数值 gold 里有 38 条 table_row 和 1 条 appendix，设计稿禁止把它们标成 `limit`，这个约束和交叉表一致。

本轮把 11 条 definition 放回「若 leaf_type 已改写」的前 8 池做了对照，没有改数据。44 道概念题里，6 道的关键词或向量前 8 含有 definition 叶子。其中 `doc-82ff7190009d2c3e-005`（缩略语 CTMS 的中文全称是什么，gold 不是 definition，归档未命中，只开回退能命中）会因为专属过滤不再空池而失去回退。这支持设计稿「阶段 A / LNG-020 不重装 leaf_type」的决定。诚实的「待核实 → 待确认」若写进 `valid`，检索 SQL 只取现行，903 条都会消失。设计稿把该映射留在清单、把 `citable_as_source=false` 不作为本批过滤条件、把非「待核实」的 status 和未识别 `block_type` 定为转换失败，这些规则彼此能接上，也没有要求 LNG-020 落库。

## 5. LNG-020 可执行性

结论：**存在偏差**。高风险 1 项，中风险 2 项，低风险 4 项。缺的是接线说明和两处规格修正，不是基线数字。

### 高风险

1. 第 4.6 节「紧急停」例外的字面条件与按钮题、与 `classify_v2` 相反，也没有覆盖 `_KNOWLEDGE_CUES` 对控制判断的豁免。按正文实现，三道误伤测例里的按钮题不会回来，带「能不能 / 如何」的停止、关闭句也不会被「先判控制」接住。

### 中风险

2. 第 4.3 节把 6 道数值门残余写成同一机制，并把守卫放进第一刀。复算里正文守卫只多命中 5 道残余加适用范围题 002，083 因 ≥15 分截断继续落选；同时改判 10 道已命中题。`question_type_v2` 同样解不开 083，改判面是 3 道已命中题。
3. 8/12/15 和 `leaf_id` 第三键在第一刀的白名单里接不上。`answer_question` 把召回固定为 8；执行器虽然接受 `recall`，公开入口没有把 12/15 传进去。903 条 locator 唯一，在 `ORDER BY score, locator` 之后再加 `leaf_id` 不会改变前 8 的成员（855 道知识题里 840 道在第 8 名分数上有并列，第三键改变的题数是 0）。截断发生在 `app/retrieval.py` 的 SQL `LIMIT`，而第 7.2 节禁止第一刀改这条 SQL。只改 `query.py` 的排序键，稳定不了 Kingbase 已经截断的集合。第 4.8 节要求先加第三键再比 8/12/15，和第 4.4 节「第一刀不改 SQL」叠在一起，第一刀做不到它所写的对照。

评测脚本还需要写明调用链必须经过 `answer_question`（含 Validator，失败后走 L1）。直接调用 `search_keywords` 可以绕过这两条红线。设计稿第 4.5 节要求保持回查，第 8 节要求抽查引用正文来自现行行；脚本小节本身没有把入口钉死。这一条并入第 3 项，不单列。

### 低风险

4. 第 1 节有 5 个 JSONL 用了简称，磁盘文件名带「集团文件_标准规范类__」等前缀。SHA-256 和行数是对的。
5. 已填 `clause` 字段 126 条全部是 `table_row`。设计稿写成「与部分 table 行同量级」。
6. 37 行净差的叙述没有分开「容器 35 + 去重 2」。skeleton 的结论不受影响。
7. 转换单测的样本目录 `导入文件\jsonl\` 不存在，信息化办法那条「39 条全 clause」断言当前会 skip。评测目录中的对应文件转换结果仍是 39 条 clause。

## 对 LNG-020 的前置建议

1. 先改 LNG-019 设计稿的第 4.3 节和第 4.6 节，再按改后的稿开工。777/858 可以保留为离线参照，并继续声明实跑余量只有 4 题（773 为 90% 整数线），不能写成交付承诺。
2. 第一刀只做三处空池回退和中文数值表达式，排序保持现行 `_rank_key`。题型守卫、`scope=v2`、bigram、RRF、向量门都不要放进同一变更。本轮补跑的 783 和 786 同样只是离线参照。
3. 分流例外按 `classify_v2` 的方向写：知识线索、不是正在发生的事故、且「紧急停」后面有按钮/系统/设置等词时，留在知识检索。为三道归档题、`紧急停车按钮的设置要求是什么`、`能不能紧急停止这台泵`、`请关闭这台泵`、`如何关闭这台泵` 写定向测试。main 上仍然不要加入 `equipment_control`。合入 LNG-016 时除了「控制 → 正在发生的应急 → 知识题例外」，还要处理知识线索让控制判断失效的句子。
4. 若要做 8/12/15，给 `answer_question` 增加显式召回参数，并让脚本走完整回答入口。locator 已经唯一，不要把 `leaf_id` 第三键写成并列问题的修复；要改 Kingbase 截断集合，就得改 SQL 或先取出并列组再在进程内排序，这与「第一刀不改 SQL」冲突，应单独决定。
5. 不重装 903 条的 `leaf_type` 和 `valid`。阶段 B 的「待核实 → 待确认」、`citable_as_source=false` 拒绝、未识别 `block_type` 失败，继续只留在清单和转换设计里。本批若重跑转换测试，要先把样本路径指到实际存在的 JSONL，或接受该测试 skip。
6. 验收继续用 hit@5、相对 714 的新增与回归、分文档最低、855 与 3 道分流分开报。不要用 `answered` 或 hit@5 代替回答正确率。禁缓存脚本的输出目录与 2026-12-07 归档分开，启动前断言库名是 `lng_kb_eval`、集合是 `clause_chunks_eval`。

## 复现与边界

- 解释器：`G:\实习工作\lng_fastapi\.venv\Scripts\python.exe`（numpy 2.5.5）。系统 `py -3` 没有 numpy，未用于复算。
- 引擎读取的是既有 `consolidated.json`、`leaf_emb.npy`、`question_emb_all.npy`、`emb_ids_all.json` 和 `baseline_decomposition.json`，全程内存计算。
- 未运行会改写 `validate_keyword.json` 的 `validate_keyword.py`，也未运行会覆写 `results_ablation.json` 的 `run_ablation.py`。
- a2a-v1 只做了 `git rev-parse`、`git status --porcelain` 和 `app/query.py` 的只读对照。

## 复审结论

复审对象是修订后的 `LNG-019_design.md`（SHA-256 `bf1c5894b73ef800473a27ecf7dfd2ea1a7b2a21e621bc36c49c2729dfebec1b`，已不同于首轮审查时的稿）。对照上文首轮意见，只读核对修订段落与 `exp.py` 的 `classify_v2`。25 份中间产物哈希未变。`git rev-parse HEAD` 仍是 `180677add6d7aac3f69a8fcee073a3a29eec4e50`，`git diff --cached` 为空，`git status --porcelain` 仍是原先 6 项。未改两个工作树，未写库，未启动 LNG-020。

**高风险与两项中风险已经清零。可以按此版验收 LNG-019。** 首轮要求先改第 4.3 节和第 4.6 节再开工；这两节和白名单已经按复算改完。下面是闭环对比。

### 高风险（第 4.6 节）：已闭环

| 首轮问题 | 修订后 |
| --- | --- |
| 「碰到按钮等词才离开知识检索」与 `classify_v2` 相反 | 改为：含「紧急停」时，知识线索、不是正在发生的事故、且 `_EMERGENCY_TERM` 匹配，三条同时成立才留在知识检索。与 `classify_v2` 第 232 行的条件一致 |
| 按钮题修不回，「能不能紧急停止这台泵」会被字面规则放进检索 | 写明归档按钮题和「紧急停车按钮的设置要求是什么」留下；「能不能紧急停止这台泵」没有所需后续词，仍走应急 |
| 「实时 / 统计」和 `_TIME_ANCHOR` 不清楚 | 两句都要求知识线索、没有 `_TIME_ANCHOR`、并且后接 `_REALTIME_TERM` 或 `_STAT_TERM`。另列「现在、本月、这个月、今天、多少吨、未关闭」即使旁边有知识线索也仍走实时查询，与 `classify_v2` 的硬标记一致 |
| 合入 LNG-016 只写了判断顺序 | 写明该树当前是应急、实时在控制之前；`_is_equipment_control` 一见 `_KNOWLEDGE_CUES` 就返回 false；「如何关闭这台泵」「能不能紧急停止这台泵」接不住，无线索的「请关闭这台泵」才能接住；合入时必须改这层豁免，且不要把按钮设置要求误判成控制。阶段 A 仍不把 `equipment_control` 抄进 main |
| 786/858 边界 | 写明是 `filters=fallback, scope=v2, rank=legacy, scorer=legacy` 的离线补跑，回归 0，3 道分流都命中；用已保存计划查询和 `question_emb_all.npy`，其中 3 道是 CPU 补编码。786 不是交付承诺，也不进第一刀。第 6 节把 783 与 786 分开 |

用词残留，不重新打开高风险：「未关闭」在第 263 行被和锚点写在一起，它不在 `_TIME_ANCHOR` 正则里，而是硬标记。正文给出的路由结果与代码一致。786 相对 777 的 9 道，是 `question_type_v2` 的 6 道新增命中（783）再加 3 道分流；第 4.3 节的 783 和第 6 节的两行可以对上。

### 中风险 1（第 4.3 节与第 7.1/7.2 节）：已闭环

083 已改成 15 分强命中截断：gold 是「年检 / 五年检」，中文模式配上「五年」，只开回退时已在数值池，关键词第 2、14 分，向量第 1，池中另有 15 分叶子；`app/query.py` 第 422–424 行只保留 `keyword_score >= 15` 的强命中。改判成条款规定类，或把数值硬删除改成加分，都去不掉这道截断。101、003、056、032、030 仍按「没有数值表达式、池非空所以不回退」书写。

正文守卫写明改判 19 题、其中 10 道归档已命中（7 道是周期问法），hit@5 到 783，回归 0，且只在现行 `_rank_key` 上成立。`question_type_v2` 写明不守卫周期、改判 9 题、其中 3 道归档已命中，题号是 `doc-89ae87a7cd8f0c65-002`、`doc-91503884f174dcb5-100`、`doc-91503884f174dcb5-111`，增益同样是 783。点名的真数值问法保持数值类；照度题写明归档并未命中。

第 7.1 节第一刀只保留三处空池回退、中文数值、漏斗日志和禁缓存脚本。`app/query.py` 不改题型规则、不改 `classify_query`、不加 `leaf_id` 第三键。第 7.2 节把题型守卫和 `classify_v2` / `scope=v2` 列为第一刀不动，并要求与回退分开对照。测试也把守卫和三道分流误伤放到第二小步，第一刀只断言回退、中文「每年/百分之」，以及 083 这种 14 分 gold 不会因回退进入前 5。

### 中风险 2（第 4.8 节与第 7.1/7.2 节）：已闭环

`answer_question` 增加 `recall_limit`，默认 8，只有评测脚本传入 8、12、15；不传时与现在的 `max(min(limit, 5), 8)` 相同。引用上限仍是 5。`leaf_id` 第三键不再当作 8/12/15 的前提：locator 已唯一，`ORDER BY score DESC, locator` 下 `LIMIT 8` 是 `LIMIT 12` 和 `LIMIT 15` 的前缀；只在 `query.py` 加第三键改变的题数写为 0，改截断集合要改 SQL，而第 7.2 节仍禁止第一刀改 SQL。`scripts/run_lng_kb_eval_fresh.py` 必须调用 `answer_question`，经过 L2 Validator，失败后走 L1，向量 id 经 KingbaseES `valid='现行'` 回查后才能引用，并禁止直接调用 `search_keywords` 或 `search_vectors`。

### 低风险四项：已写入，未见新的高/中危

1. 第 1 节五个长文件名与磁盘一致，并附简称；SHA-256 与行数仍是首轮核对过的值。
2. 第 5.1 节写明已填 `clause` 的 126 条全部落在 `table_row` 上。
3. 净差 37 拆成容器规则 35（skeleton 19 + clause 16）和正文去重 2（clause 1 + table_row 1）。
4. 第 5.2 节和第 7.3 节写明 `导入文件\jsonl\` 不存在所以转换测试会 skip；评测目录中的信息化办法文件原始 48 行全是 clause，转换后 39 条仍全是 clause。

第 9 节仍写设计任务只新增设计稿。审查报告是另一次只读任务写入的，不改变上述数据结论。全文没有把 777、783 或 786 改成交付承诺，也没有把题型守卫或 `scope=v2` 塞回第一刀。

### 验收判断

高风险 0，中风险 0。LNG-019 可以按修订稿验收。LNG-020 若开工，第一刀范围以第 7.1 节和第 7.2 节为准；题型守卫、分流例外和向量门仍是后续单独对照，不在本次复审中实施。
