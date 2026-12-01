# LNG 安全经验知识库接口说明

更新时间为 2026-11-26。服务版本 `0.1.0`，入口在 `app/main.py`。

本服务提供健康检查、现行叶子读取、知识检索与问答、大脑单步调用、复核入库，以及 Milvus 只读查看。默认基址为 `http://127.0.0.1:8000`。接口没有鉴权。请求和响应均为 JSON，字符编码 UTF-8。

引用正文只来自 KingbaseES 的现行叶子。Milvus 只返回 `leaf_id` 和相似度，不能把向量命中直接当作回答引用。

FastAPI 同时提供交互式文档：

| 地址 | 内容 |
| --- | --- |
| `GET /docs` | Swagger UI |
| `GET /redoc` | ReDoc |
| `GET /openapi.json` | OpenAPI 描述 |

## 1. 接口一览

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| `GET` | `/health` | 进程存活 |
| `GET` | `/ready` | 依赖配置是否齐备 |
| `GET` | `/v1/kb/leaves/{leaf_id}` | 读取一条现行叶子 |
| `POST` | `/v1/knowledge/search` | 关键词检索与向量检索，不生成回答 |
| `POST` | `/v1/knowledge/query` | 一次知识问答 |
| `POST` | `/v1/agent/safety_experience_kb/invoke` | 大脑单步调用 |
| `POST` | `/v1/kb/ingest` | 按复核结果幂等入库 |
| `GET` | `/v1/admin/milvus/collections` | 列出 Milvus 集合 |
| `GET` | `/v1/admin/milvus/collections/{name}/sample` | 抽样查看主键和向量前几维 |
| `POST` | `/v1/admin/milvus/search` | 按问句召回主键和分数 |
| `GET` | `/brain` | 模拟大脑页面，返回 HTML |

## 2. 公共约定

### 2.1 校验失败

请求体不符合字段约束时，FastAPI 返回 `422`，正文为 Pydantic 的 `detail` 数组。业务侧主动拒绝时返回 `400`，`detail` 为字符串。

### 2.2 依赖不可用

读叶子、Milvus 管理和入库失败时返回 `503`，正文是短结构：

```json
{"status": "failed", "error": "kingbase_unavailable"}
```

| `error` | 接口 |
| --- | --- |
| `kingbase_unavailable` | `GET /v1/kb/leaves/{leaf_id}` |
| `milvus_unavailable` | 三个 Milvus 管理接口 |
| `ingest_failed` | `POST /v1/kb/ingest` 的非校验错误 |

问答和单步调用在金仓关键词检索失败时也返回 `503`，正文是完整回答信封：`status` 为 `failed`，`speech` 为「知识库暂时不可用。」，`output.error` 为 `kingbase_unavailable`。异常原文不会返回给调用方。向量检索失败不返回 `503`，改用关键词结果作答。

### 2.3 问答信封

`POST /v1/knowledge/query` 与单步调用的内部回答使用同一套结构。

```json
{
  "status": "completed",
  "speech": "……原文……\n出处：《文件名》第三条（二）。",
  "output": {},
  "cards": []
}
```

| 字段 | 说明 |
| --- | --- |
| `status` | `completed`、`failed` 或 `need_clarify`。本服务不返回 `waiting_hitl` |
| `speech` | 面向对话的文本。有引用时，每段是叶子原文，下一行是出处。指代不清时说明无法确定设备，不猜测条款 |
| `output` | 结构化结果，见下表 |
| `cards` | 指代不清时给出设备类型卡，每张有 `id` 和 `label`。`id` 是类型编号，不是设备实例。其余情况为 `[]` |

`output` 字段：

| 字段 | 说明 |
| --- | --- |
| `answer_status` | `answered`、`conflict`、`not_found`、`out_of_scope`、`need_clarify` |
| `question_type` | 十类知识问句之一。复合问句的子问题类型不一致时为 `null`。超出知识问答时为 `null` |
| `sub_questions` | 仅复合问句出现。每项有 `question`、`question_type`、`answer_status`、`citation_leaf_ids` |
| `paths_used` | 实际走过的检索路径，取 `keyword`、`vector`。范围外或失败时为 `[]` |
| `citations` | 引用列表，最多 5 条 |
| `conflicts` | 同一限值名称、同一条件下的矛盾 |
| `suggest_intent` | 范围外时为 `emergency` 或 `realtime_query`，否则为 `null` |
| `ontology` | 仅知识问答且金仓检索未失败时出现 |
| `conclusion` | 仅在配置了 LLM、且收束句通过原文校验时出现 |
| `error` | 仅失败时出现，值为 `kingbase_unavailable` |

知识问答成功时会带上 `ontology`：

| 字段 | 说明 |
| --- | --- |
| `adapter` | 当前为 `empty` |
| `ran` | 本问是否执行路径 1 |
| `called_remote` | 当前恒为 `false` |
| `aligned` | 对齐到的对象，空适配器下为 `[]` |
| `leaf_ids` | 路径 1 得到的叶子 ID。这些 ID 不会单独成为引用 |

一条引用：

| 字段 | 说明 |
| --- | --- |
| `leaf_id` | 叶子 ID，形如 `kb-safety-2026-` 加 12 位十六进制 |
| `doc_name` | 文件名 |
| `title_name` | 章节或标题 |
| `locator` | 条款定位，如 `第三条（二）` |
| `quote` | KingbaseES 中的 `text` 原文 |
| `level` | 文件层级 |

一条冲突：

| 字段 | 说明 |
| --- | --- |
| `limit_name` | 限值名称 |
| `leaf_ids` | 参与比较的叶子 |
| `selected_leaf_id` | 能判断更严的一条时给出；同一层级或无法比较时为 `null` |
| `note` | 「采用更严的一条，并引用较宽的一条」或「同一层级或无法判断更严的一条，并列引用」 |

`answer_status` 与 `speech`：

| `answer_status` | `speech` |
| --- | --- |
| `answered` | 引用原文及出处。配置了 LLM 且收束句合格时，收束句放在引用之前 |
| `conflict` | 同上，并按冲突规则加一句说明 |
| `not_found` | 条款类：「库中没有找到与该问题对应的现行条款。」案例类：「库中没有对应案例。」概念类：「库中无定义。」否定式没有同一事项的禁止叶子时：「库中没有该事项的禁止或豁免条款。」 |
| `out_of_scope` | 应急：「这个问题交给应急处置。」实时或统计：「这个问题交给实时或统计查询。」 |
| `need_clarify` | 「无法确定所指的某设备，请补充位号或设备类型。」不检索 |

问句在服务内分类，调用方传入的 `question_type` 不覆盖这个结果。

| 范围 | 触发词（问句去掉空白后包含即命中，先匹配者生效） | `question_type` |
| --- | --- | --- |
| 应急 | 这边漏了、闻到、着火、起火、爆炸了、有人受伤、紧急停 | 无，`suggest_intent=emergency` |
| 实时或统计 | 现在、本月、这个月、今天、多少吨、实时、未关闭、统计 | 无，`suggest_intent=realtime_query` |
| 知识问答 | 案例、事故通报、曾经发生 | 案例经验类 |
| 知识问答 | 区别、差异、不同点、比较 | 比较差异类 |
| 知识问答 | 哪一条、第几条、在哪一、哪个文件 | 查找定位类 |
| 知识问答 | 谁负责、谁审批、职责、由谁、哪个岗位、谁来做、责任主体 | 职责归属类 |
| 知识问答 | 能不能、可不可以、是否可以、能否、允许、禁止 | 是否判定类 |
| 知识问答 | 多少、几个、几级、范围、限值、不低于、不超过、浓度、多久、多长、周期、频次 | 数值参数类 |
| 知识问答 | 怎么、如何、步骤、流程、处置、怎么办、哪些措施、哪些处理、怎么处理、如何处理 | 流程步骤类 |
| 知识问答 | 材质、属性、规格、型号、用什么材料 | 物料设备属性类 |
| 知识问答 | 什么是、是什么、什么意思、含义、定义、指的是、指什么、属于什么 | 概念原理类 |
| 知识问答 | 以上都不命中 | 条款规定类 |

问句先做语义解析，再按独立诉求拆开，每个子问题单独落入十类。否定、错误前提、条件约束和指代另记，不改写这十类。应急和实时问题不检索。指代了设备但没有位号、也没有 `object_ids` 时返回 `need_clarify`，三条路径都不跑。

知识问题走路径 2，并默认同时走路径 3。路径 1 按设计文档的路径选择表决定是否查询：概念原理类、比较差异类不跑；职责归属类、案例经验类必跑；数值参数类只在对象专属时跑；是否判定类在点了对象或环境条件时跑；物料设备属性类在设备实例专属时跑；条款规定类、流程步骤类、查找定位类只在已经对齐对象，或问句点了设备、岗位、区域、作业种类、危害时跑。路径 1 的叶子 ID 不是引用。条款规定类、数值参数类、物料设备属性类只保留关键词也命中的向量叶子，向量结果不单独提供数字。向量检索失败时仍用关键词结果作答，`paths_used` 只有 `keyword`。

复合问句的每个子问题单独检索，话术按子问顺序拼接，引用去重后最多 5 条，有命中的子问先各留一条，只收束一次。条数上限仍放不下的子问，`answer_status` 为 `truncated`，不写未命中话术，也不把它算进已回答。任一子问仍指代着未消解的设备时，整句返回 `need_clarify`，其他子问不检索。子问类型不一致时整体 `question_type` 为 `null`。部分子问未命中时整体仍是 `completed`。任一子问的关键词检索失败时整体为 `failed`。否定式只引用同一事项的 `shall_not` 叶子，不从「应当」反推「可以不」。错误前提先给出「问句里的「…」在现行原文中没有出处。」，再给收束句和原文；条款号、文件名和标题里的数字不能证明前提成立。适用条件与问句不一致的限值叶子不引用。HTTP 只在 `failed` 时返回 503，澄清返回 200。

配置了 `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 时，已回答或存在冲突的结果会尝试在 `speech` 前加一句收束，并写入 `output.conclusion`。收束句若引入原文没有的数字、条款号或义务词（严禁、不得、禁止、应当），或模型调用失败，则保持原来的引用文本，不写 `conclusion`。

### 2.4 叶子字段

`GET /v1/kb/leaves/{leaf_id}` 返回 `kb.kb_leaf` 的现行行，字段如下。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `leaf_id` | string | 主键 |
| `doc_id` | string | 文件 ID |
| `doc_name` | string | 文件名 |
| `title_name` | string | 标题 |
| `locator` | string | 条款定位 |
| `leaf_type` | string | `clause`、`step`、`case`、`check_item`、`limit`、`definition`、`responsibility` |
| `question_types` | string[] | 该叶子适用的知识问句类型 |
| `text` | string | 引用正文 |
| `keywords` | string[] | 关键词 |
| `obligation` | string | `shall`、`shall_not`、`may` 或空字符串 |
| `limit_name` | string 或空 | 限值名称；四个限值字段同空或同有值 |
| `limit_value` | string 或空 | 限值 |
| `limit_unit` | string 或空 | 单位 |
| `limit_condition` | string 或空 | 适用条件 |
| `work_type` | string[] | 作业类型 |
| `post` | string[] | 岗位 |
| `equipment_type` | string[] | 设备类型 |
| `area` | string[] | 区域 |
| `hazard` | string[] | 危害 |
| `safety_topic` | string[] | 安全主题 |
| `level` | string | 文件层级 |
| `valid` | string | 本接口只返回 `现行` |
| `ontology_refs` | array | 本体引用，可为空数组 |

检索接口里的命中在上述业务字段之外还有 `path`（`keyword` 或 `vector`）和 `score`。关键词分数来自标题、定位、正文和标签的重合；向量分数是 Milvus 的 distance。

## 3. 健康检查

### `GET /health`

```json
{"status": "ok", "service": "lng-safety-kb"}
```

`service` 取环境变量 `APP_NAME`，默认 `lng-safety-kb`。

### `GET /ready`

报告配置是否写齐，不探测数据库或向量库是否真的能连上。

```json
{
  "status": "ready",
  "llm_configured": true,
  "embedding_model_exists": true,
  "kingbase_configured": true,
  "milvus_configured": true,
  "ontology_adapter": "empty",
  "ontology_remote": false
}
```

`LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 三项都有值时 `status` 为 `ready`，否则为 `degraded`。`embedding_model_exists` 表示 `BGE_MODEL_PATH` 指向的目录存在。`kingbase_configured`、`milvus_configured` 表示对应连接串非空。本体适配器固定为 `empty`，`ontology_remote` 固定为 `false`。

## 4. 现行叶子

### `GET /v1/kb/leaves/{leaf_id}`

按叶子 ID 读取一条 `valid = 现行` 的记录。字段见 2.4。

| HTTP | 条件 |
| --- | --- |
| `200` | 找到现行叶子 |
| `404` | ID 为空、不存在，或该叶子不是现行。`detail` 为「现行叶子不存在」 |
| `503` | KingbaseES 不可用，`error` 为 `kingbase_unavailable` |

## 5. 检索与问答

### `POST /v1/knowledge/search`

同时返回关键词命中和向量命中，不分类、不生成 `speech`。

请求体：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 问句。去掉空白后不足 2 个字符时，两路都返回空列表 |
| `limit` | 可选，1 到 20，默认 5 | 每一路的条数上限 |

```json
{"query": "泄漏后怎么处置", "limit": 5}
```

响应：

```json
{
  "keyword": [],
  "vector": []
}
```

每一项是 2.4 中的叶子字段，另加 `path` 和 `score`。向量命中会先回查 KingbaseES，查不到现行叶子的 ID 会被丢掉。本接口不捕获依赖异常；KingbaseES 或 Milvus 失败时由框架返回 `500`。

### `POST /v1/knowledge/query`

对一个问句做分类、检索和原文作答。

请求体：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 问句 |
| `limit` | 可选，1 到 5，默认 5 | 最终引用条数。检索召回不少于 8 条，再按问句类型截断 |

```json
{"query": "泄漏后怎么处置", "limit": 3}
```

响应为 2.3 的问答信封。金仓失败时 HTTP `503`，正文里 `status` 为 `failed`。

## 6. 大脑单步调用

### `POST /v1/agent/safety_experience_kb/invoke`

场站大脑调用本智能体的工人入口。本服务只回答当前这一步：不保存检查点，不调用其他智能体。`progress`、`remote` 为空。`cards` 只在指代未消解时返回设备类型卡，其余情况为空。

请求体：

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `task_id` | 必填，非空 | 原样回传 |
| `request_id` | 必填，非空 | 原样回传 |
| `trace_id` | 必填，非空 | 原样回传 |
| `actor.user_id` | 必填，非空 | 调用人 |
| `step_input.mode` | 必填 | `answer` 或 `slice` |
| `step_input.question` | 必填，非空 | 本步问句。两种模式都用这句作答 |
| `step_input.question_type` | 可选 | 接收后不参与分类，不覆盖服务内结果 |
| `step_input.entities.work_type` | 可选，字符串数组，默认 `[]` | 接收后不参与检索 |
| `step_input.entities.object_ids` | 可选，字符串数组，默认 `[]` | 接收后不参与检索 |
| `step_input.ontology_pack.posts` | 可选，数组，默认 `[]` | 非空时会让路径 1 执行 |
| `step_input.ontology_pack.equipment` | 可选，数组，默认 `[]` | 同上 |
| `step_input.ontology_pack.leaf_ids` | 可选，字符串数组，默认 `[]` | 非空时会让路径 1 执行。这些 ID 不会直接变成引用 |
| `step_input.prior_turn` | 可选对象 | 接收后不参与作答 |

`answer` 与 `slice` 走同一条作答路径，都会把 `ontology_pack` 交给路径 1。当前本体适配器是空的，路径 1 不访问外部本体，得到的叶子 ID 只记在 `output.ontology.leaf_ids`，不会单独成为引用。

```json
{
  "task_id": "task-1",
  "request_id": "req-1",
  "trace_id": "trace-1",
  "actor": {"user_id": "operator"},
  "step_input": {
    "mode": "answer",
    "question": "泄漏后怎么处置",
    "question_type": "流程步骤类",
    "entities": {"work_type": [], "object_ids": []},
    "ontology_pack": {"posts": [], "equipment": [], "leaf_ids": []},
    "prior_turn": null
  }
}
```

响应在问答信封之外回传三个标识，并固定带上空的进度、卡片和远程字段：

```json
{
  "task_id": "task-1",
  "request_id": "req-1",
  "trace_id": "trace-1",
  "status": "completed",
  "speech": "……",
  "output": {},
  "progress": {},
  "cards": [],
  "remote": {}
}
```

`output` 与 2.3 相同。范围外问题仍由本接口完成，`status` 为 `completed`，`suggest_intent` 指出应交由哪一类能力处理，响应里没有转调字段。金仓失败时 HTTP `503`，三个标识仍然回传，`output.error` 为 `kingbase_unavailable`。

## 7. 复核入库

### `POST /v1/kb/ingest`

把复核状态为「通过」的叶子按既有 `leaf_id` 写入 KingbaseES。重复调用更新同一 ID，不新编号。正文变化时才重写 Milvus 向量。

请求体可省略，或三个路径都省略。路径相对于项目根目录，不能指向项目外。

| 字段 | 默认 |
| --- | --- |
| `leaves_path` | `artifacts/phase2/leaves.jsonl` |
| `review_path` | `artifacts/phase2/leaf_review.xlsx`，工作表「复核清单」 |
| `manifest_path` | `artifacts/phase2/leaf_manifest.json` |

```json
{}
```

响应：

| 字段 | 说明 |
| --- | --- |
| `status` | 成功时为 `completed` |
| `approved` | 复核通过的条数 |
| `skipped` | 未通过而跳过的条数 |
| `skipped_by_status` | 按复核状态计数，如 `{"待复核": 2}` |
| `inserted` | 新插入条数 |
| `updated` | 内容有变化而更新的条数 |
| `unchanged` | 内容相同、未改写的条数 |
| `milvus_upserted` | 因正文变化而重写向量的条数 |
| `generated_leaf_ids` | 恒为 `0` |
| `leaf_count` | 写入后 `kb.kb_leaf` 的总行数 |

| HTTP | 条件 |
| --- | --- |
| `200` | 入库完成 |
| `400` | 路径超出项目目录，或 JSONL 字段校验失败。`detail` 为原因 |
| `503` | 其他失败，`error` 为 `ingest_failed` |

未通过复核的叶子不会写入。向量重写需要本机 bge-m3 和可连接的 Milvus；只改标签、不改正文时 `milvus_upserted` 为 `0`。

## 8. Milvus 只读

这三个接口只返回主键、字段定义、向量预览或相似度。响应中没有条款正文。

### `GET /v1/admin/milvus/collections`

```json
{
  "collections": [
    {
      "name": "clause_chunks",
      "row_count": 105,
      "fields": [
        {"name": "leaf_id", "type": "VARCHAR", "primary": true, "max_length": 64},
        {"name": "vector", "type": "FLOAT_VECTOR", "primary": false, "dimension": 1024}
      ]
    }
  ]
}
```

Milvus 不可用时返回 `503`，`error` 为 `milvus_unavailable`。

### `GET /v1/admin/milvus/collections/{name}/sample`

查询参数 `limit` 默认 5，服务端限制在 1 到 20。

```json
{
  "collection": "clause_chunks",
  "samples": [
    {
      "leaf_id": "kb-safety-2026-aaaaaaaaaaaa",
      "vector_dimension": 1024,
      "vector_preview": [0.012346, 0.008421]
    }
  ]
}
```

`vector_preview` 最多 8 个数，保留 6 位小数。集合不存在时 `404`，`detail` 为「集合不存在」。Milvus 不可用时 `503`。

### `POST /v1/admin/milvus/search`

| 字段 | 约束 | 说明 |
| --- | --- | --- |
| `query` | 必填，至少 1 个字符 | 去掉空白后不足 2 个字符时返回 `400`，`detail` 为「问句至少两个字」 |
| `collection` | 可选，默认 `clause_chunks` | 集合名 |
| `limit` | 可选，1 到 20，默认 5 | 召回条数 |

```json
{"query": "泄漏后怎么处置", "collection": "clause_chunks", "limit": 5}
```

```json
{
  "collection": "clause_chunks",
  "query": "泄漏后怎么处置",
  "hits": [
    {"leaf_id": "kb-safety-2026-aaaaaaaaaaaa", "score": 0.81}
  ]
}
```

集合不存在时 `404`。Milvus 不可用，或向量模型无法加载时，返回 `503`。

## 9. 模拟页面

### `GET /brain`

返回 `web/brain.html`，`Content-Type` 为 `text/html`。页面把请求发到 `POST /v1/agent/safety_experience_kb/invoke`，用来在浏览器里看单步调用，不是场站大脑进程。

## 10. 调用示例

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready

Invoke-RestMethod http://127.0.0.1:8000/v1/kb/leaves/kb-safety-2026-aaaaaaaaaaaa

$queryBody = @{ query = '泄漏后怎么处置'; limit = 3 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/knowledge/query -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($queryBody))

$invokeBody = @{
  task_id = 'task-1'
  request_id = 'req-1'
  trace_id = 'trace-1'
  actor = @{ user_id = 'operator' }
  step_input = @{
    mode = 'answer'
    question = '泄漏后怎么处置'
  }
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/agent/safety_experience_kb/invoke -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($invokeBody))

Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/kb/ingest -ContentType 'application/json' -Body '{}'
Invoke-RestMethod http://127.0.0.1:8000/v1/admin/milvus/collections
```

含中文的 JSON 要用 UTF-8 字节发送。PowerShell 的 `ConvertTo-Json` 默认写出 Unicode 转义，直接作为 `-Body` 字符串时可能按系统代码页编码，问句会失真。
