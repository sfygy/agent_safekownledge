# LNG-019 设计：十资料检索准确率（阶段 A 智能体侧 / 阶段 B 数据映射）

本文只设计，不改 `G:/实习工作/lng_fastapi`，不写数据库，不提交，不启动 LNG-020。后续实现不是本任务。独立审查已由 Cursor 完成，报告在同目录 `LNG-019_review.md`。本稿按该报告修订。审查不使用 ZCode、OCR、DeepSeek 或 Codex。

事项 14 的元素编号 e246、e248、e250、e252 在任务看板正文里没有逐条落盘。独立审查确认 e246 的口径是：原始 JSONL 的 `block_type` 对应叶子的 `leaf_type`，做全量盘点并按实际类型映射，不再为了方便统一写成 `clause`。e248、e250、e252 的原始措辞仍然没有逐条文本，不臆造。阶段 B 按 e246 设计：`clause` 与 `definition` 按原值映射；`table_row`、`table_block`、`appendix_normative` 因 schema 没有对应类型，在清单留痕后仍写成 `clause`；闭集之外的新值转换失败。

## 1. 基线复核

| 项 | 本轮读到的值 | 证据 |
| --- | --- | --- |
| 分支 | `main`，跟踪 `origin/main` | `git status -sb` |
| HEAD | `180677add6d7aac3f69a8fcee073a3a29eec4e50`（`180677a`） | `git rev-parse HEAD`；与看板目标基线相同，无偏移 |
| 提交说明 | 把文档整合到 docs，知识问句默认走 L2 并带一次重试 | `git log -1` |
| 暂存区 | 空 | `git diff --cached --name-only` 无输出 |
| 工作区 | 6 项既有改动，与看板描述一致，本轮未动 | 见下表 |
| `app/query.py`、`app/retrieval.py`、`scripts/convert_team_chunks_to_leaves.py` | 相对 HEAD 无 diff | `git diff --name-only` |

既有未提交项（保留，不纳入本设计的修改）：

- `M .env.example`
- `M Dockerfile`
- `M artifacts/l1/gate_d2_sse_capture.json`
- `?? README.md`
- `?? docs/architecture/金仓使用说明/`
- `?? docs/modules/评测脚本/知识检索评测/提升准确率检查报告.md`

《提升准确率检查报告》第 6.2 节写过 `app/query.py` 有大量未提交 diff。那是报告成文时的工作树，不是当前 HEAD。当前这三份检索/转换文件与 `180677a` 一致。报告里的 714/858、筛选空池和关键词公式仍然对得上当前源码行号，那些机制结论可以沿用；“工作树相对评测时点有 query.py diff”这一句不能再当成现在的事实。

十份源 JSONL 都在 `导入文件lng_kb_eval/jsonl/`，本轮按文件字节重算 SHA-256，并与 `stage_b_inventory.json` 的行数对照。原始行 940，转换保留 903，与清单一致。

| 文件 | 原始行 | SHA-256 |
| --- | ---: | --- |
| HG_T 20516-2014 自动分析器室设计规范.pdf.jsonl | 54 | `51abd6f56b76bb338c99a65d593d3da80e8dd580ff8f82b4752e522e0676cb4d` |
| SYㄍT 6934-2013 液化天然气(LNG)车辆加注站运行规程.pdf.jsonl | 108 | `2d4c3047e53d2772be790af03662cbdaf34c41e2e36f81c93df5b1254e57f1af` |
| 国家管网集团信息化管理暂行办法.pdf.jsonl | 48 | `f7d161a6a0a11a074f5a955f9d653db9ad4b58dae19df6e024b9860fc4ca8899` |
| 国家管网集团固定消防设施管理细则.pdf.jsonl | 47 | `63517c48bd9cb6dd47e56af622df32576c83f246e8a64dd9aaced967ffef188a` |
| 国标文件_法律法规类__中华人民共和国安全生产法_安全生产法（2021修正）_v2021.jsonl（简称：安全生产法_v2021） | 119 | `a81f7c56afb9ed2e7b25330d1ccaa1e3fdd42efb018d9e35223e3a9acacc2e97` |
| 国标文件_法律法规类__危险化学品安全管理条例_危险化学品安全管理条例（2013修订）_v2013.jsonl（简称：危险化学品条例_v2013） | 102 | `9a0c963264fa7ac10229621daf7fad07aacd8b77999eb6a6ed5963b599419fe0` |
| 深圳LNG接收站资产完整性管理方案-2025年度-V3版-1.jsonl | 119 | `ef1214762d4cbefbe9fed39b7a7f5c6c33427e3c31b8d4e33e2d3d0b9833b607` |
| 管理公司文件_管理制度类__液化天然气接收站管理公司员工培训管理程序（试行）.jsonl（简称：员工培训管理程序） | 29 | `b4ab910847ad8e1166fef12bb73ded03cf4db65ea5968f0b14a5b0609a0403aa` |
| 集团文件_标准规范类__Q_GGW 02062—2024液化天然气接收站能量计量技术规范.jsonl（简称：Q/GGW 02062） | 94 | `26f07346297338a59b9b6e7118adb8e01fd3052cd58b23566716460893b47b2f` |
| 集团文件_标准规范类__Q_GGW 04008.3—2024油气管道安全规范 第3部分：LNG接收站.jsonl（简称：Q/GGW 04008.3） | 220 | `114f4d08860ec8a9e0e2713df4e8dd2c5b8bef0ce4f23c4e7b7c91e89611c4b1` |

本轮没有连接 Kingbase 或 Milvus。看板写 LNG-012 已把 `lng_kb_eval` 与 `clause_chunks_eval` 对齐到 903 条。库内实时行数是缺证据，不能用本设计代替 LNG-020 开跑前的 inventory 断言。

## 2. 三个数字不要混用

### 2.1 归档 hit@5：714/858 = 83.22%（实测）

`consolidated.json` 与消融里的 `L0-legacy` 一致：858 题，命中 714，`answered` 807，`not_found` 48，`out_of_scope` 3，引用 3394，引用精确率 714/3394 = 21.04%。命中位置 630 / 51 / 20 / 4 / 9，对应 hit@1 = 73.43%，hit@3 = 81.70%，hit@5 = 83.22%，MRR = 0.775。

这是“唯一标准叶子出现在最多 5 条引用里”的题数占比。每题只有 1 个标准叶子。它不是回答正确率，也不是召回率。

知识题 855 道进入检索；3 道在检索前被分流。只看知识题是 714/855 = 83.51%。只看 `answered` 是 714/807 = 88.48%。三个分母都要分开报。

`baseline_sim.json` 对 855 道知识题：引用清单与归档完全一致 853 题，命中与否完全一致 855 题，`answer_status` 完全一致。两处清单不一致都是未命中题，不影响 714：

- `doc-89ae87a7cd8f0c65-012`（培训，第 5 条不同）
- `doc-91503884f174dcb5-014`（高压泵压力数据；`validate_keyword.json` 记为截断分数上的并列，乐观前 8 与归档差 1 条）

关键词镜像的对照范围不是 858。`validate_keyword.py` 只取“题型属于 recall_only 且归档为 answered”的题，共 715。其中 703 题在第 8 名分数上并列。并列使前 8 的成员不稳定。这是实测。

### 2.2 回答正确率：未测

`answered` 只表示返回了引用或成文，不表示答对。807 道已答里 93 道引用了别的叶子。生成发生在引用选定之后，这套 hit@5 量不到“引用对了但话术错了”。90% 目标若写成回答正确率，当前没有数据集可以验收。

### 2.3 离线估算：不是实跑

离线引擎读归档叶子、归档计划和本地 BGE-M3 余弦，调用仓库里的筛选函数或同构的 `select_v2`。它不重新调用 LLM，不读 Milvus，不写库。

向量名次来自 `leaf_emb.npy` 与 `question_emb.npy` 的矩阵乘。855 道知识题向量是同一批 GPU 编码。3 道分流题后来用 CPU 补进 `question_emb_all.npy`（`embed_all.py` 写明 GPU 显存不足）。legacy 分流不会用到这 3 条向量。一旦打开 `scope=v2`，这 3 题的向量与其余 855 题不是同一设备，只能当近似。

归档诊断里的向量名次是空的（`validate_diagnostics.json`：45 例里 0 例带有记录在案的向量名次）。因此向量召回是新测算，不是 2026-12-07 Milvus 的回放。

`run_grid.py` 没有产出 `results_grid.json`。b/k1 细网格是缺证据。下面只引用已经落盘的 `results_ablation.json`，以及本轮在内存里用同一 `Engine` 补的一档“只开筛选回退、排序仍是现行规则”。该档没有另存 JSON，避免改动 25 份中间产物。

## 3. 漏题结构（855 道知识题，实测）

`baseline_decomposition.json` 不含 3 道分流题。

| 阶段 | 题数 | 含义 |
| --- | ---: | --- |
| hit | 714 | 归档命中 |
| `filtered:exclusive_definition` | 43 | 概念题要求 `definition`，叶子全是 `clause`，池为空 |
| `filtered:numeric_gate` | 26 | 数值题要求阿拉伯数字或完整限值字段，目标正文没有阿拉伯数字 |
| `admission_vector_recall_only` | 38 | 目标在向量前 8、不在关键词前 8，向量不能单独进入 |
| ordering | 24 | 目标已在池内，但没有排进前 5 |
| `filtered:negation` | 2 | 要求 `obligation=shall_not`，字段全空 |
| `not_recalled_top8` | 8 | 关键词和向量前 8 都没有目标 |
| 合计未命中 | 141 | 855 − 714 |

概念题归档 44 道。43 道死在 definition 空池，1 道（不在上表的 exclusive 行里）是 `not_recalled_top8`。报告里的“44/44 概念题全灭”指的是命中数，和这里的 43+1 是同一件事。

系统预测题型（归档，不是人工 gold）：条款规定 580，数值参数 138，流程步骤 44，概念原理 44，职责归属 36，是否判定 10，比较差异 2，物料设备属性 1，分流空类型 3。

## 4. 阶段 A：智能体侧，不改 903 条数据

LNG-020 的看板范围是未改数据的 `lng_kb_eval`。阶段 A 因此不能依赖 `leaf_type` 被改成 `definition`。下面每一项标明已测到哪一步。

建议的实装顺序也写在这里，供以后的独立工作树使用。本任务不创建该工作树。

### 4.1 三处空池回退

现行 `select_citations`（`app/query.py`）在三处把池子收成空，且不回退：

1. 概念原理类只留 `leaf_type=definition`，案例经验类只留 `case`（约 404–411 行）。十资料转换结果 903/903 都是 `clause`，概念池必空。本批没有案例题型命中记录，案例分支没有本批样本。
2. 数值参数类先要 `limit_value/unit/condition` 齐全，否则正文必须含阿拉伯数字（约 412–415 行）。限值四字段全空，于是只剩数字兜底。
3. 否定题只留 `obligation=shall_not` 且主题出现在正文（约 396–401 行）。`obligation` 全是空字符串，池必空。

回退规则（与 `exp.py` 的 `filters=fallback` 一致，且排序仍用现行 `_rank_key`）：

- 约束过滤后如果一个候选都不剩，回到过滤前的候选。现行叶子的 `limit_condition` 全空，`leaf_matches_constraints` 对空条件直接放行，本批这条几乎不改变结果。
- 否定：有 `shall_not` 且点名主题则优先；否则有 `shall_not` 也优先；再否则保留点名主题的普通叶子；再否则回到全部候选。禁止在没有 `shall_not` 时继续说“库中没有禁止或豁免条款”。
- 专属类型：有 `definition`/`case` 仍优先；一个都没有时，回到 `clause`，再没有才回到全部候选。
- 数值：有完整限值字段仍优先；否则正文要含数值表达式（见 4.2）；这样的叶子一个都没有时，才回到全部候选。

本轮内存复算（`Policy(filters="fallback", rank="legacy", scorer="legacy", scope="legacy")`，未写新文件）：

| 指标 | 归档 L0 | 只开回退 |
| --- | ---: | ---: |
| hit@5 | 714（83.22%） | 777（90.56%） |
| hit@1 / hit@3 | 630 / 701 | 684 / 763 |
| MRR | 0.775 | 0.842 |
| 引用数 / 精确率 | 3394 / 21.04% | 3636 / 21.37% |
| 状态 | answered 807，not_found 48，out_of_scope 3 | answered 855，not_found 0，out_of_scope 3 |
| 相对归档新增命中 | — | 63（数值门 20，definition 空池 41，否定 2） |
| 回归（原命中变未命中） | — | 0 |
| 分文档最低 | qggw02062 33/57 = 57.89% | qggw02062 41/57 = 71.93% |

63 这一档是实测。它已经跨过 773/858 的 90% 整数线，余量只有 4 题。实跑只要少翻 5 题就会掉回 90% 以下。不能把 777 写成 LNG-020 的预期交付值。

回退会把“库中无定义 / 没有禁止条款”变成“引用了某条原文”。命中上升来自 gold 叶子被放回池中；另外 8 道原来死在硬过滤、现在仍未命中的题，会从 `not_found` 变成“答了但引错”。漏斗日志必须记下 `fallback_fired`，否则这两类会混在 `answered` 里。话术继续引用 Kingbase 原文，不要另写“这就是定义”或“这就是限值”，除非 `leaf_type` 和限值字段确实如此。当前数据下它们并不如此。

这 8 道在“只开回退”后仍然未命中（实测）：

| 题号 | 原阶段 | 关键词名次 | 向量名次 | 问句 |
| --- | --- | ---: | ---: | --- |
| doc-b0faa1bdfd0a8f51-101 | 数值门 | 1 | 1 | 受力值是否需要确认在设计范围内 |
| doc-91503884f174dcb5-003 | 数值门 | 1 | 1 | 主要工艺处理系统包括哪几个 |
| doc-e9389c7270f09673-056 | 数值门 | 2 | 1 | 作业环境管理制度应包括哪几个方面 |
| doc-e9389c7270f09673-083 | 数值门 | 2 | 1 | 检测项目属于哪种维护周期 |
| doc-7c95798a1bd2cce6-032 | 数值门 | 1 | 1 | 厂区范围内销售是否需要经营许可证 |
| doc-40d676b33d2003f7-030 | 数值门 | 1 | 1 | 特种作业人员的范围由哪个部门确定 |
| doc-750249f487def28b-002 | definition 空池 | 8 | 19 | 什么是自动分析器室 |
| doc-7c95798a1bd2cce6-001 | definition 空池 | 6 | 1 | 制定危险化学品安全管理条例的目的是什么 |

101、003、056、032、030 这 5 道的 gold 正文没有阿拉伯数字，也配不上中文数值模式，而候选里别的叶子有数字或中文数值，所以“池子全空才回退”不会触发。083 不是这一类：gold 正文含“年检 / 五年检”，只开回退时已经在数值池里，详见第 4.3 节。后 2 道 definition 残余回退后仍未进入前 5。

`doc-e9389c7270f09673-052`（消防设施每年至少全面检测一次）在只开回退时被翻中，关键词分 16，与另外两片并列，最终排在第 3。gold 正文含“每年”。这说明中文频次兜底在现行排序下是生效的。消融里的 A2 使用了 vecfirst，这一题没有翻中。排序改动可以吃掉回退已经找回的题。第一刀因此保持现行排序。

已落盘的 A2（回退 + “整句才算强命中” + vecfirst）是 798/858 = 93.01%，回归 2 题，两题都来自 A1 的排序开关，不是回退本身：

- `doc-dd66b536697feabe-036` 固定消防设施管理细则由哪个部门解释
- `doc-91503884f174dcb5-007` 深圳 LNG 下游管网连接了哪些用户或管道

A2 比“只开回退”高 21 题，但引入回归，并且会打掉部分并列题。第一刀不要带上 A1。

### 4.2 中文数值与频次

数值池在回退模式下用 `exp.py` 的 `has_numeric_expression`：阿拉伯数字，或下列中文模式之一：每（天/日/周/月/季/年/小时/班/次/旬/半年/两年）、百分之、成、至少/不少于/不超过等加中文数字、中文数字加年/月/日/次/级等。

`doc-e9389c7270f09673-052` 的 gold 是“站内消防设施每年至少进行一次全面检测”。模式能配上“每年”，只开回退时命中。这是实测。

不要把“池子非空但不含 gold”当成回退成功。101、003、056、032、030 的 gold 正文没有数值表达式，硬删除会把它们留在池外。083 的 gold 含“年检 / 五年检”，中文模式能配上“五年”，它已经进了数值池，未命中不是因为表达式没配上。中文模式解决的是 gold 自己用中文写了周期或比例、且分数能进前 5 的题。报告里 28 道未命中数值题没有阿拉伯数字；离线回退实际翻中 20 道数值门失误，剩下 6 道见上表。20 与 6 之和是 26，与分解表一致。

限值四字段在源数据和转换结果里都是空的。阶段 A 不发明 `limit_value`。完整限值优先只有在阶段 B 真的填了四字段之后才有数据。在那之前，数值逻辑就是“中文或阿拉伯数值表达式优先，池空再回退”。

### 4.3 题型过触发

规则在 `app/query.py` 第 66 行，数值参数类先于概念原理类。触发词包含“范围、几个、周期、频次”。问句里一旦出现这些字，就不会落到后面的“是什么”。职责归属类在第 64 行，先于数值类。

`doc-e9389c7270f09673-083`（检测项目属于哪种维护周期）不能算进“gold 没有数值表达式、所以空池回退不触发”。独立审查复算：gold 正文是“年检 / 五年检”，没有阿拉伯数字，但中文模式能配上“五年”。只开回退时 gold 已在数值池，关键词第 2、14 分，向量第 1。池里另有一片 15 分的叶子。`app/query.py` 第 422–424 行只要存在 `keyword_score >= 15` 的强命中，就只保留这些强命中，14 分的 gold 进不了前 5。改判成条款规定类之后，这道截断还在，离线仍然未命中。把数值硬删除改成加分，也去不掉这道 15 分截断。

其余 5 道数值门残余（101、003、056、032、030）才是 gold 没有数值表达式、池子非空所以不回退。正文守卫在“只开回退 + 现行排序”上能解开这 5 道，外加 `doc-40d676b33d2003f7-002`（《安全生产法》的适用范围是什么，改判概念原理类后排第 1）。解不开 083，也解不开两道 definition 残余。

独立审查在回退档上复算了守卫，不是已落盘消融：

- 按本节原先写的正文守卫，会改判 19 道题的类型，其中 10 道是归档已经命中的数值题。现行排序下 hit@5 从 777 升到 783，回归 0。这 10 道里有 7 道是周期问法，例如“动设备周期性检测项目主要包括哪些动设备”。离线 hit 没有丢，不表示“已命中的数值题没有被改判”。
- `exp.question_type_v2` 不守卫“周期、频次”，083 仍判数值参数类。它改判 9 道，其中 3 道归档已命中：`doc-89ae87a7cd8f0c65-002`（适用于哪些范围）、`doc-91503884f174dcb5-100`（每周哪几个）、`doc-91503884f174dcb5-111`（实施范围是什么）。增益集合同样是 783，回归 0。
- 周期题被放走之后，数值门不再挡住高分的非数值叶子。换一套排序就可能掉出前 5。783 只在现行 `_rank_key` 上成立。
- 守卫本身没有禁缓存实跑。783 是离线参照，不能写成交付承诺，也不放进第一刀。

点名要守住的问法，在现行规则下仍是数值参数类，上述守卫没有把它们放走：不少于几个小时、几个电源插座、平均温降速率宜控制在什么范围、温度宜保持在什么范围内、低压蒸汽多大压力范围。`doc-750249f487def28b-028`（照度宜控制在多少范围内）含“多少”，gold 有数字，关键词名次 160、向量名次 1，阶段是 `admission_vector_recall_only`。归档并未命中。它是真数值题，不是过触发。修“范围”时不能把带“多少”的句子放走。

若以后单独打开守卫，写在匹配“范围 / 几个 / 周期 / 频次”时，而不是删掉这些词，并与回退档分开对照：

- “范围”仅当同句还有数值语境（多少、多大、数字、不低于、不超过、控制在、保持在）才算数值题。
- “几个”若前面是“哪”，不算数值题。保留“几个小时、几个插座、几个百分点”。
- “周期、频次”仅当同句还有多久、多少、每隔、多长、几次或数字时才算数值题。即使这样改，083 仍过不了 15 分截断。

`questions.jsonl` 的题型字段不能当人工 gold。报告已说明转换时写死了“条款规定类”。验收用系统预测类型和标准叶子，不要用题面文件里的类型列当正确答案。

### 4.4 关键词分词与长度归一化

现行打分在 `app/retrieval.py` 的 `_KEYWORD_SQL`：整句出现在标题或 locator 加 20，出现在正文或 `limit_name` 加 15，`level` 加 8，再加关键词数组的包含分，最后加问句不同字符在叶子里的覆盖数。没有分词，没有 IDF，没有按叶子长度归一。`_STRONG_KEYWORD_SCORE = 15`，达到 15 就按关键词分排序，向量分不再参与。字符覆盖很容易到 15，于是长条文压过短条文。

离线替代是 `exp.py` 的二元组（中文 bigram，英文/数字整词）、IDF、长度归一（`b`，`k1`）。已落盘比较里，P1（`b=0.6`，`k1=1.2`，不用 tf，不加标题短语）加 RRF 最高：hit@5 = 839/858 = 97.79%，MRR = 0.943，回归 5，引用 4216，精确率 19.90%，分文档最低是 fire 36/39 = 92.31%。这 5 道回归是：

- `doc-dd66b536697feabe-003`
- `doc-dd66b536697feabe-036`
- `doc-82ff7190009d2c3e-038`
- `doc-7c95798a1bd2cce6-034`
- `doc-7c95798a1bd2cce6-080`

P2/P3 加上标题、短语、文档名、数字加权后，hit@5 下降、回归上升到 10–14。不要把这些加权一起带上。P0（`b=0.75` 且使用 tf）也不如 P1。

839 这一档同时开了回退、新打分和 RRF。其中 35 道“admission_vector_recall_only”被翻中，是因为新打分把 gold 拉进了关键词前 8，不是因为放开了向量单独入池。`Gate.enabled` 在全部已保存策略里都是 false。不能把 97.79% 解释成“向量门已经验证”。

细网格没有结果文件。P1 的 `b/k1` 只是消融里的一个点，不是扫出来的最优点。

实装约束：

- 第一刀不改 SQL，也不在 `app/query.py` 给已经截断的结果加 `leaf_id` 第三键。903 条 `locator` 已经唯一。审查复算：在现有 `ORDER BY score DESC, locator` 之后再加 `leaf_id`，855 道知识题里改变的题数是 0。截断发生在 `app/retrieval.py` 的 `LIMIT`。要改变 Kingbase 返回的 top-K，必须改这条 SQL，或先取出并列组再在进程内排序。这与第一刀不改 SQL 冲突，留作后续决定。
- 先用 4.1 的回退看实跑是不是还在 773 以上。
- 若要上 bigram，只对 `lng_kb_eval` 的 903 条现行叶子做只读 `SELECT`，在进程内打分。不要 `CREATE FUNCTION`、不要建索引、不要写 `kb.kb_leaf`。903 条放得进内存；生产库 `lng_kb` 更大，这条路径不能原样拿去扫生产库。
- 强命中仍先保持“分数 ≥ 15”，不要在第一刀改成“只有整句命中才算强”。后一种是 A1，单独就会回归 2 题。083 正是被这道截断挡在前 5 之外。

### 4.5 向量候选与 Kingbase 原文回查

现行路径已经满足红线，阶段 A 第一刀保持不动：

- Milvus 只返回 `leaf_id` 和距离（`app/retrieval.py` 的 `search_vectors`）。
- 正文、locator、`valid` 一律再向 Kingbase 按 `leaf_id` 读取，且 `valid = '现行'`。查不到的 id 丢弃。
- 不把向量库里的文本回给引用。
- 条款规定、数值参数、物料设备属性三类，向量叶子还必须出现在关键词结果里（`_VECTOR_RECALL_ONLY`，`filter_vector_hits`）。另外七类允许已回查成功的向量叶子单独进入。

855 道知识题上，本地余弦的召回上限（乐观名次 / 并列时的悲观名次）是：

| K | 关键词 | 关键词悲观 | 向量 | 并集 | 两边都没有 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 800 | 770 | 837 | 847 | 8 |
| 12 | 815 | 793 | 848 | 851 | 4 |
| 15 | 822 | 800 | 852 | 854 | 1 |

分母是 855，不是 858。K=8 时有 47 道只在向量前 8、不在关键词前 8；其中 38 道就是上表的 recall_only 失误。这是上限，不是放开向量门之后的 hit@5。gold 进了前 8 仍可能在筛选或前 5 里输掉。

向量门若以后做实验，必须同时满足，且默认关闭：

- Kingbase 回查成功且 `valid=现行`，引用文本只用这条原文。
- 向量名次不超过 3，相似度不低于一个未标定的下限。`exp.Gate` 里的 0.55 只是草稿，没有网格结果，不能写成已选阈值。
- 问句 bigram 的 IDF 覆盖不低于草稿值 0.2，同样未标定。
- 数值题还要能对上问句里的数字；问句没有数字时，叶子仍要有数值表达式。
- 与 `app/question_pipeline.py` 的 `_PATH3_MODE` 保持同一份名单。只改 `query.py` 不改 pipeline，计划上的 `evidence_mode` 会和执行不一致。

第一刀不改这三份名单。`doc-82ff7190009d2c3e-042`（K1，分子质量 17.6，−150℃）仍是回归用例：归档关键词前 8 无目标，离线向量名次靠前，但在门打开之前不应指望它命中。

### 4.6 分流，以及和 LNG-016 的边界

本仓库 `classify_query` 用子串：`紧急停` 进应急，`实时` 或 `统计` 进实时/统计。归档 3 道因此没有检索计划：

- `doc-b0faa1bdfd0a8f51-157` 外输泵的紧急停车按钮能不能触发外输泵紧急关停（emergency）
- `doc-b0faa1bdfd0a8f51-172` 数据库需要设置实时在线备份功能吗（realtime_query）
- `doc-40d676b33d2003f7-089` 县级以上地方各级人民政府哪个部门应当定期统计分析……（realtime_query）

已落盘消融和“只开回退”都使用 `scope=legacy`，这 3 道仍是 `out_of_scope`。对已保存的结果文件，这句话仍然成立。

知识题例外按 `exp.py` 的 `classify_v2` 写，方向不能写反。含“紧急停”时，只有下面三条同时成立才留在知识检索：问句具备知识线索（`_KNOWLEDGE_CUE`，如应当、是否、什么是、规定、需要、吗），不属于正在发生的事故（`_INCIDENT` 不匹配泄漏了、着火、受伤等），并且“紧急停”后面接上设备或功能词（`_EMERGENCY_TERM`：按钮、系统、设置、周期、规定、功能、装置等）。三条缺一，仍走应急。正在发生的泄漏、着火、受伤继续走应急。按这个方向，归档按钮题和“紧急停车按钮的设置要求是什么”留在知识检索；“能不能紧急停止这台泵”没有 `_EMERGENCY_TERM` 所要求的那类后续词，仍然走应急。上一稿写成“碰到按钮等词才离开知识检索”，条件相反，按钮题修不回来。

“实时”“统计”用同一套知识线索，并加上后续词和时间锚点：

- 问句含“实时”。若同时有知识线索、没有时间或计量锚点（`_TIME_ANCHOR`：现在、今天、本月、多少吨等），且“实时”后接 `_REALTIME_TERM`（在线、备份、监测、数据库、系统等），留在知识检索。否则走实时查询。归档的“实时在线备份”因此留下。
- 问句含“统计”。同样要有知识线索、没有 `_TIME_ANCHOR`，且“统计”后接 `_STAT_TERM`（分析、报表、制度、职责等），才留在知识检索。归档的“定期统计分析”因此留下。
- “现在、本月、这个月、今天、多少吨、未关闭”这些锚点本身仍走实时查询，不因为旁边有知识线索就改判。

独立审查补跑了 `Policy(filters="fallback", scope="v2", rank="legacy", scorer="legacy")`，hit@5 为 786/858，回归 0，状态里不再有 `out_of_scope`。相对 777 多出的 9 道，是第 4.3 节 `question_type_v2` 的类型增益，加上这 3 道分流题；3 道在该离线引擎里都命中。用的是已保存的计划查询和 `question_emb_all.npy`。这 3 道向量是 CPU 补编码，与其余 855 道不是同一设备。786 只作离线参照，不能写成 LNG-020 的交付承诺，也不放进第一刀。

LNG-016 不在这棵树上。它在 `G:/实习工作/lng_fastapi-a2a-v1` 的 `feature/a2a-v1-workflow`（看板基线 `41ecfb8`，另有未提交改动），内容是设备控制/写操作走 `out_of_scope` → `need_delegate`，以及 `prior_turn` 续跑。该树 `classify_query` 的顺序是先应急标记、再实时/统计、然后 `_is_equipment_control`。`_is_equipment_control` 在命中 `_KNOWLEDGE_CUES`（包括“如何、能不能、是否、要求、规定、什么”）时直接返回 false。本仓库的 `classify_query` 没有 `equipment_control`。阶段 A 不把该模式抄进 main，也不改 a2a-v1 工作树。

以后两支如果要合，除了判断顺序，还要处理豁免冲突：

- 顺序改为：先判控制/写操作，再判正在发生的应急，再做上面的知识题例外。该树现在是应急和实时在控制之前。
- 只改顺序不够。当前 `_is_equipment_control` 一见知识线索就返回 false。“如何关闭这台泵”“能不能紧急停止这台泵”都含这些线索，控制规则接不住。无知识线索的“请关闭这台泵”能被现有控制模式接住，这个例子盖不住带“如何 / 能不能 / 要求”的命令。
- 合入时必须改这层豁免，使真正的控制或写操作不会因为句中有“如何、能不能、要求”就漏进知识检索；同时不要把“紧急停车按钮的设置要求”误判成控制。阶段 A 仍不在 main 引入 `equipment_control`。这个合入约束不是本任务要写的代码。

### 4.7 漏斗日志

现行评测只保存最终引用。48 份 case diagnostic 是事后抽样，向量名次还是空的。没有逐候选日志就无法区分召回、准入和排序。

每次检索在评测输出 JSON 里追加一段，不写 Kingbase，不写 Milvus：

- `question_id`、分流结果、预测题型
- 关键词候选：`leaf_id`、分数、名次；向量候选：`leaf_id`、分数、名次
- 丢弃原因：`recall_only`、`not_current`、`vector_rank`、`vector_similarity`、`low_lexical_overlap`、`numeric_mismatch`、`no_numeric_expression`、`pool_filter`、`constraint`、`negation`、`exclusive_empty`、`citation_cap`
- `fallback_fired`（哪一处回退）、回退后池大小
- 最终引用 id、gold id、gold 的关键词名次和向量名次

`exp.py` 里的 `log` 列表是草稿，消融结果没有把逐题日志存下来。日志格式是设计，不是已有实测产物。

### 4.8 禁缓存评测，以及 8/12/15

归档脚本在 `artifacts/eval/team_current_full_10_20261207/run_interaction_eval.py`，被 gitignore，不在版本控制里。两处不能直接重跑：

- 第 66–67 行把源目录写成 `导入文件/jsonl` 和 `导入文件/问题及答案xsxl`。当前文件在 `导入文件lng_kb_eval/`。
- 第 129–133 行：interaction JSON 已存在就直接读档返回。再跑是回放，不是新结果。

`_RECALL_FLOOR = 8`（`app/query.py` 第 26 行）。引用上限 `MAX_CITATIONS = 5`（第 21 行）。`answer_question` 第 1018–1019 行把召回固定为 `max(min(limit, 5), 8)`。公开入口没有 12 或 15 的开关。执行器可以接受 `recall`，但入口没有把 12 或 15 传进去。

LNG-020 以后应新写跟踪脚本 `scripts/run_lng_kb_eval_fresh.py`，不要改 2026-12-07 目录里的 runner，也不要覆盖那批 interaction：

- 脚本必须调用 `answer_question` 完整入口，经过 L2 Validator，规划或执行失败后走 L1 回退，向量 id 经 KingbaseES `valid='现行'` 回查后才可引用。禁止直接调用 `search_keywords` 或 `search_vectors` 来出对照数字，那会绕过这两条红线。
- `--fresh` 写到新的输出目录；看到旧 interaction 也不读。
- 源路径指向 `导入文件lng_kb_eval`。
- 启动前断言 `OPENGAUSS_DB=lng_kb_eval` 且集合是 `clause_chunks_eval`。库名是 `lng_kb` 则拒绝启动。
- 跑前跑后只读核对 903 个 `leaf_id`。脚本里不插入、不更新、不删除。
- 若要做 8/12/15，给 `answer_question` 增加显式参数 `recall_limit`，默认仍为 8，仅评测脚本传入 8、12、15。生产调用不传这个参数时行为与现在相同。三趟输出目录分开。比较 hit@1/3/5、MRR、gold 的 recall@K、准入存活率、855 与 3 分流分开、分文档最低、引用精确率，以及相对归档 714 题集合的新增和回归。
- 不把 `leaf_id` 第三键当作开比的前提。903 条 locator 已唯一，现行 SQL 是 `ORDER BY score DESC, locator`。在这个顺序下，`LIMIT 8` 是 `LIMIT 12` 和 `LIMIT 15` 的确定性前缀，8/12/15 可以直接比。审查复算表明，只在 `app/query.py` 增加 `leaf_id` 第三键改变的题数是 0，因为 Kingbase 已经按 locator 截断。改变截断集合要改 SQL，那不是第一刀。

8/12/15 的 hit@5 没有离线结果。第 4.5 节的召回表只是“gold 在不在前 K”，而且向量名次不是 Milvus。实跑前不能填这三档的命中率。

## 5. 阶段 B：全量字段与映射

阶段 B 只给映射建议。LNG-020 不改转换、不重装 903 条。原因：评测对比要在“叶子仍全部是 clause、valid 仍是现行”的库上做。提前把 11 条改成 definition，会改变概念题过滤器的含义，和阶段 A 的回退实验缠在一起。

统计分两层。原始 940 行是十个文件的全部记录。保留 903 行是 `convert_rows` 去掉容器父块和重复正文之后的叶子，与 `artifacts/team_eval` 的 903 条一一对应。净差 37 行按类型是 clause 17、table_row 1、skeleton_section 19。按机制拆开是两步：容器规则丢弃 35 行（skeleton_section 19 + clause 16），正文去重再丢弃 2 行（clause 1 + table_row 1）。19 条 skeleton 全部死在容器规则上，没有残留叶子。

### 5.1 保留叶子的字段填充（903）

| 字段 | 已填 | 取值 |
| --- | ---: | --- |
| chunk_id、_doc_id、_source_file、text、heading_path、kb、block_type、doc_type、authority_level、status、citable_as_source、desensitized、revision_note、char_count、token_count、chunker_version、ingest_date | 903 | 见下文闭集 |
| chapter | 700 | 多种章节号，空 203 |
| article | 755 | 空 148；培训与深圳资产方案的 article 全空，locator 改由 heading 拼接 |
| parent_id | 657 | 容器关系 |
| clause | 126 | 全部落在 `table_row` 上，不是松散的同量级 |
| table_caption | 130 | |
| referenced_standards | 80 | |
| attachments | 6 | |
| standard_no、standard_family、version、effective_date、expiry_date、业务域、equipment、tag_no、template_id | 0 | 全空 |

`kb` 全部是 `KB-9`。`desensitized` 全部 false。`revision_note` 全部是“待标注复核；临时ID；不代表现行有效或已脱敏”。

`authority_level`：参考 484，企业标准 317，行政法规 102。转换已经抄进叶子的 `level`，schema 不枚举这个字段。继续直抄，不要把“参考”改写成“企业标准”。

`doc_type`：法规标准 557，企业制度 317，案例范本 29。案例范本是员工培训程序，29 条 `block_type` 全是 clause。不要把 doc_type 映射成 `leaf_type=case`。

### 5.2 block_type 到 leaf_type

schema 允许的 `leaf_type` 只有：`clause`、`step`、`case`、`check_item`、`limit`、`definition`、`responsibility`（`app/leaf_schema.py`）。

保留叶子的闭集（实测）：

| block_type | 条数 | 映射 |
| --- | ---: | --- |
| clause | 761 | `clause` |
| table_row | 126 | 见未识别类型 |
| definition | 11 | `definition` |
| table_block | 4 | 见未识别类型 |
| appendix_normative | 1 | 见未识别类型 |

源文件里没有 `step`、`case`、`check_item`、`limit`、`responsibility`。不要从正文猜测这些类型。猜错会让流程题的 step 加分和数值题的 limit 加分打到错误叶子上。

11 条 definition 不能覆盖 44 道概念题。gold 叶子的 block_type 交叉（本轮用压缩正文把源行和转换叶子对齐）：

| 系统题型 | clause | definition | table_row | table_block | appendix_normative |
| --- | ---: | ---: | ---: | ---: | ---: |
| 条款规定类 | 533 | 5 | 41 | 1 | 0 |
| 数值参数类 | 98 | 0 | 38 | 1 | 1 |
| 概念原理类 | 24 | 5 | 15 | 0 | 0 |
| 流程步骤类 | 43 | 0 | 1 | 0 | 0 |
| 职责归属类 | 36 | 0 | 0 | 0 | 0 |
| 是否判定类 | 9 | 0 | 0 | 1 | 0 |
| 比较差异类 | 2 | 0 | 0 | 0 | 0 |
| 物料设备属性类 | 1 | 0 | 0 | 0 | 0 |
| 分流（无题型） | 3 | 0 | 0 | 0 | 0 |

概念题 gold 只有 5 条是 definition，24 条是 clause，15 条是 table_row。即便以后真把 definition 映射过去，exclusive 过滤仍会放掉大部分概念题。阶段 A 的空池回退仍然需要。另外 5 条 definition 的 gold 题被系统判成条款规定类；条款题没有 exclusive 过滤，映射后它们仍可被引用。这不是把概念题准确率修到 100% 的方案。

现行转换在 `convert_rows` 里把 `leaf_type` 写成常量 `"clause"`，`valid` 写成常量 `"现行"`，`obligation` 和限值四字段留空。`tests/test_convert_team_chunks.py` 指向 `导入文件\jsonl\` 下的信息化办法样本。该目录当前不存在，这条断言现在会 skip，跑不到。评测目录 `导入文件lng_kb_eval\jsonl\` 里的同名文件原始 48 行全是 clause，转换后 39 条仍全是 clause。对这份实际存在的文件，“39 条且可保留全 clause 断言”成立；definition 和未识别类型仍要另加夹具，不能只改这一条。重跑该测试前，要把样本路径指到实际存在的 JSONL，或接受它继续 skip。

### 5.3 status 与 citable_as_source

原始 940 行和保留 903 行相同：

- `status` 全部是“待核实”。schema 的 `valid` 只允许“现行、废止、待确认”。“待核实”对不上任何一个。
- `citable_as_source` 全部是布尔 false。叶子 schema 没有这个字段。
- `revision_note` 写明不代表现行有效，也未脱敏。

检索 SQL 只取 `valid='现行'`。若把“待核实”映射成“待确认”或“废止”，903 条都会从关键词和回查里消失，hit@5 变为 0。这不是准确率方案。

策略：

- 阶段 A 和 LNG-020 不改库内 `valid`。历史装载用的“现行”是评测覆盖，不是源数据结论。设计文档和转换清单里写明：`source_status=待核实`，`stored_valid=现行`，理由是沿用 2026-12-07 评测库，不是认定文件已生效。
- 阶段 B 的诚实映射是“待核实 → 待确认”。该映射只能出现在清单里，不能在这次准确率实验中落库。
- 出现“待核实”以外的 status：转换失败并打印文件名、原值和条数，禁止默认写成现行。
- `citable_as_source=false` 不作为检索过滤条件。加上过滤会同样把库掏空。清单里记录该标志。以后新资料入库，false 应拒绝，除非显式打开评测覆盖开关。本批十资料是这个开关的唯一当前理由。
- 原文回查红线继续只认 Kingbase 的 `valid=现行`。不要用 Milvus 或 JSONL 里的 status 字段临时放行。

### 5.4 未识别类型

本批闭集之外没有别的 `block_type`。未进入 schema 的是下面几类。

**skeleton_section（原始 19，保留 0）。** 全部被容器规则丢掉，没有变成叶子。净差 37 行的机制是容器规则 35 行（skeleton 19 + clause 16）加正文去重 2 行（clause 1 + table_row 1），不是 19 条 skeleton 单独凑出 37。策略：它不是可引用叶子。若将来有一条 skeleton 没被容器规则丢掉，转换应失败，不要默默写成 clause。

**table_row（保留 126）、table_block（保留 4）、appendix_normative（保留 1）。** schema 没有 table 或 appendix。例子：

- table_block：`kb-safety-2026-910b069dac26`，Q/GGW 02062 附录 A，正文很长（约 1555 字）
- table_row：同规范附录 B 行 1、行 2，`kb-safety-2026-ec5f9914d5ff`、`kb-safety-2026-1b232e7d1719`
- table_block：深圳资产方案“数据差异性分析”表格，`kb-safety-2026-8f04525e5f2d`
- appendix_normative：SY/T 6934 附录 A，`kb-safety-2026-575069c5d108`

策略：阶段 B 若改转换，这三类仍映射为 `clause`，以便通过 `validate_leaf_record`，同时在转换清单（不要塞进叶子必填字段）保留原始 `block_type`。不要新建 leaf_type，除非单独改 schema 和全部校验。不要因为表格里有数字就标成 `limit`。数值 gold 里有 38 条 table_row 和 1 条 appendix，它们在“全是 clause”的库上已经被出题引用；改类型会让数值加分打偏。

**任何不在 {clause, definition, table_row, table_block, appendix_normative, skeleton_section} 的新值。** 转换失败，输出文件、原值、条数。禁止默认 clause。这是未识别类型的总策略。上述六个值是本批观察到的全部，其中 definition 和 clause 直接映射，skeleton 必须丢掉或失败，其余三个在清单留痕后映射为 clause。

## 6. 90% 目标怎么验收

0.9 × 858 = 772.2。要达到至少 90%，hit@5 至少 773/858。归档 714，缺口 59。

| 情形 | hit@5 | 性质 |
| --- | ---: | --- |
| 归档 / L0 镜像 | 714（83.22%） | 实测，与 2026-12-07 命中集合一致 |
| 只开三处回退和中文数值，排序不变 | 777（90.56%） | 离线复算，回归 0，余量 4 题；第一刀的参照，不是交付承诺 |
| 回退再加正文题型守卫 | 783 | 独立审查离线复算，回归 0；改判 19 题，含 10 道已命中数值题；不进第一刀 |
| 回退再加 scope=v2 | 786 | 独立审查离线补跑，回归 0；含 CPU 补编码的 3 道分流题和既有计划查询；不进第一刀，不是交付承诺 |
| 回退再加 vecfirst | 798（93.01%） | 已落盘消融，回归 2，且会打掉部分回退已找回的并列题 |
| P1 bigram + RRF + 回退 | 839（97.79%） | 已落盘消融，回归 5；向量门并未打开 |
| 回答正确率 | 无 | 缺证据 |
| 召回 12 或 15 的 hit@5 | 无 | 缺证据；只有 gold 是否进入前 K 的上限 |

只开回退的离线余量太小，实跑是验收，不是这一份 777。分文档最低在这一档仍是 qggw02062 的 71.93%。看板要求 LNG-020 报告最低值，没有把 85% 写成已批准门槛。报告里的 85% 是建议，不是本设计的通过线。

引用精确率不要设 90%。每题一个 gold、最多五条引用时，精确率的理论上限约 25%。只开回退时精确率从 21.04% 到 21.37%，是命中增加带来的，不是检索变差。

## 7. 改动白名单

### 7.1 以后 LNG-020 第一刀可以动的文件

新工作树、新分支，基于 `180677a`。不动 main 工作区的 6 项脏文件。

第一刀只做三处空池回退和中文数值表达式，排序保持现行 `_rank_key`，外加漏斗日志和禁缓存评测脚本。题型守卫与 `scope=v2` 分流不进第一刀，作为单独开关或第二小步，各自对照，避免把会改判已命中题、且没有实跑证据的规则混进第一刀。

- `app/query.py`：三处空池回退、中文数值表达式。不改题型规则，不改 `classify_query` 的应急/实时子串，不增加 `equipment_control`，不改 `_VECTOR_RECALL_ONLY`，不改强命中阈值，不加 `leaf_id` 第三键。若评测要做 8/12/15，允许给 `answer_question` 增加 `recall_limit`，默认仍为 8，只有评测脚本传入其他值。
- `tests/test_query.py`、`tests/test_l2_gate_e.py`、`tests/test_question_pipeline.py`：第一刀只覆盖回退和中文“每年/百分之”，并确认 ≥15 分强命中截断仍在（083 这种 14 分 gold 不会因为回退进前 5）。题型守卫的正反例和三道分流误伤放到第二小步的测试里。
- 新脚本 `scripts/run_lng_kb_eval_fresh.py`：必须调用 `answer_question`；`--fresh`、正确源路径、库名断言、新输出目录。8/12/15 通过 `recall_limit` 传入，不绕过 Validator、L1 和现行回查。
- 漏斗日志若落在执行器返回值里，才改 `app/l2/executor.py` 的内存结构。不改表。

### 7.2 第一刀明确不动

- `app/retrieval.py` 的 SQL，包括 `ORDER BY` 和 `LIMIT`（bigram 以及用 `leaf_id` 打破并列截断都是后续决定，且只能只读查询）
- 题型守卫和 `classify_v2` / `scope=v2`（第二小步的独立开关，不与第一刀的回退混在同一次对照里）
- `app/question_pipeline.py` 的 `_PATH3_MODE`（向量门实验才成对修改）
- `scripts/convert_team_chunks_to_leaves.py` 与转换测试（阶段 B，且会改变 903 条的含义）
- `app/leaf_schema.py`
- Kingbase、Milvus、`lng_kb`、`lng_kb_eval` 的数据
- `lng_fastapi-a2a-v1` 上的 LNG-016
- 归档目录 `artifacts/eval/team_current_full_10_20261207/`
- main 上的 `.env.example`、`Dockerfile`、`gate_d2_sse_capture.json`、`README.md`、金仓说明、准确率检查报告

### 7.3 阶段 B 若另开任务

- `scripts/convert_team_chunks_to_leaves.py`：按第 5 节映射，未识别类型失败
- 转换测试：信息化办法若改指到评测目录中的同名文件，转换结果仍是 39 条全 clause，这条断言可以留下；当前测试路径 `导入文件\jsonl\` 不存在，断言会 skip。另加 definition、table_row、未知类型三则
- 清单旁路文件记录 `block_type`、`source_status`、`citable_as_source`、`revision_note`
- 不在该任务里自动装库。装库要单独批准，并且不得把“待核实”写成无注释的“现行”

## 8. 依赖、风险、复现、验收

依赖：

- 代码基线 `180677a`。LNG-020 的新工作树从这里切，不从带 6 项脏文件的 main 索引切出意外内容；脏文件应留在原工作区。
- 评测库 `lng_kb_eval` 与集合 `clause_chunks_eval` 的 903 条对齐是 LNG-012 的看板结论。开跑前要重新只读断言，本设计没有复查数据库。
- 实跑还需要 BGE-M3、当时的 LLM 端点、Kingbase、Milvus。离线 777 不依赖 LLM。
- 归档 interaction 必须保留，作为回归对照的 714 题集合。

风险：

- 777 只比 773 多 4 题。实跑的计划查询有 10 道与原问不同（`rewritten_step_queries.json`），LLM 计划一变，余量就可能没了。
- 前 8 名大面积并列，但 903 条 locator 已唯一，现行 `ORDER BY score DESC, locator` 下 `LIMIT 8` 已是更长 LIMIT 的前缀。只在 `query.py` 加 `leaf_id` 第三键改变不了 Kingbase 已返回的集合。8/12/15 按现有顺序比较；改 SQL 截断另作决定。
- 回退把 `not_found` 清零。未命中会伪装成已回答。验收必须看 gold 是否在引用里，不能看 `answered`。
- 向量名次是本地余弦，不是 Milvus。用它估计放开 recall_only 的收益会偏。
- 3 道分流题的向量是 CPU 补编码。
- 把 status 映射进 `valid`，或按 `citable_as_source=false` 过滤，评测库会变空。
- 在阶段 A 的同一轮改 `leaf_type`，无法解释命中变化来自回退还是来自数据。
- A1/A2/A4 的高分伴随回归。第一刀避开这些排序开关。

复现本设计里的离线数：

1. 确认 HEAD 仍是 `180677add6d7aac3f69a8fcee073a3a29eec4e50`，且第 1 节的 6 项之外没有新的仓库改动。
2. 用第 1 节的 SHA-256 核对十份 JSONL。
3. 读 `results_ablation.json` 的 `L0-legacy`、`A1`、`A2`、`A4 P1-bigram rrf`。不要读一个不存在的 `results_grid.json`。
4. “只开回退”一档：在临时目录把 `exp.py` 所在路径加入 `PYTHONPATH`，构造 `Engine`，运行 `Policy(filters="fallback", rank="legacy", scorer="legacy")`，用已有的 `metrics`。不要把结果写回中间 JSON。
5. 字段闭集以 `stage_b_inventory.json` 为准；本轮用同一 `convert_rows` 对当前十文件重算，原始 940、保留 903、block_type 闭集与该文件一致。

LNG-020 将来的验收（本任务不执行）：

- 新工作树，main 的 HEAD 与 6 项脏文件不变，无提交，数据库零写入。
- `--fresh` 实跑，输出不覆盖 2026-12-07 归档。
- 报告 hit@1、hit@3、hit@5、MRR、引用精确率、855 与 3 分流、分文档最低、相对 714 的新增与回归清单、准入存活率。
- 8、12、15 分目录。没有实跑数字就不要填 hit@5。
- 定向测试通过，`git diff --check` 通过。
- 抽查向量引用的正文仍来自 Kingbase 现行行，Milvus 未命中 id 被丢弃。
- 回答正确率若要报，必须另做人工抽检，不能用 hit@5 代替。
- 独立审查用 Cursor，不用 ZCode、OCR、DeepSeek、Codex。

## 9. 覆盖与产物

本轮保留原有 25 份文件，只新增本文件 `LNG-019_design.md`。

| 要求 | 落点 |
| --- | --- |
| 三处空池回退 | 第 4.1 节，含只开回退的 777/858 与 8 道残留 |
| 中文数值与频次 | 第 4.2 节，含“每年”例题被翻中 |
| 题型过触发 | 第 4.3 节；083 是 15 分截断；正文守卫离线 783，不进第一刀 |
| 关键词分词与长度归一 | 第 4.4 节，P1+RRF 为已保存最高档，细网格缺证据 |
| 向量候选与 Kingbase 回查 | 第 4.5 节，第一刀不放开 recall_only |
| 分流与 LNG-016 | 第 4.6 节 |
| 漏斗日志 | 第 4.7 节 |
| 禁缓存与 8/12/15 | 第 4.8 节 |
| 阶段 B 全量字段与映射 | 第 5 节 |
| status / citable_as_source | 第 5.3 节 |
| 未识别类型的证据与策略 | 第 5.4 节 |
| 858 hit@5、回答正确率、离线估算 | 第 2 节 |
| 基线与 90% | 第 6 节 |
| 白名单、依赖、风险、复现、验收 | 第 7–8 节 |
| 不改仓库、不写库、不提交、不启动 LNG-020 | 文首与第 7.2 节 |

25 份中间产物仍在：`baseline_decomposition.json`、`baseline_sim.json`、`baseline_sim.py`、`consolidated.json`、`decompose.py`、`embed.py`、`embed_all.log`、`embed_all.py`、`emb_ids.json`、`emb_ids_all.json`、`exp.py`、`leaf_emb.npy`、`question_emb.npy`、`question_emb_all.npy`、`results_ablation.json`、`rewritten_step_queries.json`、`run_ablation.py`、`run_grid.py`、`scan_interactions.py`、`simlib.py`、`stage_b_inventory.json`、`stage_b_inventory.py`、`validate_diagnostics.json`、`validate_keyword.json`、`validate_keyword.py`。

HEAD 复核写在第 1 节。写完本文件后应再跑一次 `git status --porcelain`，确认仍只有那 6 项。
