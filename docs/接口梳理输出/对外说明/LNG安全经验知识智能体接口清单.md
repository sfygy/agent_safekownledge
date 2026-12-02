# LNG 安全经验知识智能体联调接口清单

服务版本 `0.1.0`，基址 `http://127.0.0.1:8000`。下面每个返回都是这次进程上的实测结果。长正文只保留开头，并标明截取。

本次启动没有配置 `A2A_BEARER_TOKEN`。Agent Card 不带安全方案，四个任务接口不带 `Authorization` 也返回成功。业务 REST、`/health`、`/ready` 没有鉴权。

`/brain` 只记为模拟页面。

智能大脑对接使用下面五个 A2A 接口。`POST /v1/agent/safety_experience_kb/invoke` 仍保留，它是现有工人 REST，供本地模拟页面和兼容调用。

| 分类       | 接口                                                                                        | 调用方                                |
| -------- | ----------------------------------------------------------------------------------------- | ---------------------------------- |
| 正式智能大脑对接 | Agent Card、`/message:stream`、`/message:send`、`/tasks/{task_id}`、`/tasks/{task_id}:cancel` | 智能大脑对接入口。本仓库没有大脑调用点                |
| 业务 REST  | 知识问答、知识检索、工人调用、叶子读取、入库、三个 Milvus 只读接口                                                     | 工人调用供 `web/brain.html` 和兼容调用。其余待确认 |
| 运维       | `/health`、`/ready`                                                                        | 仓库内为 `web/brain.html`，容器编排待确认      |
| 模拟页面     | `/brain`                                                                                  | 开发调试，不是业务 API                      |

A2A 任务接口的公共请求头：

```text
A2A-Version: 1.0
Content-Type: application/json
```

`role` 使用 `ROLE_USER`、`ROLE_AGENT`。Part 不使用 `kind`。任务状态使用 `TASK_STATE_WORKING`、`TASK_STATE_COMPLETED`、`TASK_STATE_CANCELED` 这类全名。

## 一、A2A 1.0

### 1.1 `GET /.well-known/agent-card.json` — 能力发现

- 请求参数：无。不要求 `A2A-Version`，不要求 Bearer。
- 返回示例（200，实测）：

```json
{
  "name": "安全经验知识库",
  "description": "检索安全经验知识，核对证据并回答知识问题",
  "version": "0.1.0",
  "supportedInterfaces": [
    {
      "url": "http://127.0.0.1:8000",
      "protocolBinding": "HTTP+JSON",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "extendedAgentCard": false
  },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "skills": [
    {
      "id": "safety_experience_kb",
      "name": "安全经验知识问答",
      "description": "根据问句检索现行安全条款、案例和定义，核对原文后返回答案和出处",
      "tags": ["knowledge_qa", "safety"],
      "inputModes": ["application/json"],
      "outputModes": ["application/json"]
    }
  ]
}
```

- 说明：响应头 `Cache-Control: no-store`。`streaming` 为 `true` 表示可以走 `POST /message:stream`。本次名片没有 `securitySchemes`。

### 1.2 `POST /message:stream` — 下发（SSE 主通道）

- 请求体：`message.messageId` 必填，相同 ID 不重复执行。`message.role` 固定 `ROLE_USER`。`message.taskId` 为空字符串时按新任务处理，有值时续跑已有任务。`message.contextId` 可省略，省略时服务生成。`parts` 至少一个 `mediaType=application/json` 的 data Part。

- 请求示例（下发，实测）：

```json
{
  "message": {
    "messageId": "msg-liantiao-stream-165257",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-liantiao",
          "actor": {"user_id": "user-liantiao", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {"mode": "answer", "question": "泄漏后怎么处置"}
        }
      }
    ]
  }
}
```

- 返回示例（200，`text/event-stream`，实测 3 帧。线上每帧是 `data: ` 加一行 JSON，帧之间一个空行。这里把 JSON 展开，长正文和 5 条引用只留 1 条）：

帧 1，`task`，此时为 `TASK_STATE_WORKING`：

```json
{
  "task": {
    "id": "897ebd72-24bb-4235-a6f0-f01d8fc7ac07",
    "contextId": "6c8631c2-f267-4a35-9cc7-c06e22979d02",
    "status": {
      "state": "TASK_STATE_WORKING",
      "message": {
        "messageId": "bcc0f2b8-e92f-4e8a-904c-0abdedd667d6",
        "role": "ROLE_AGENT",
        "taskId": "897ebd72-24bb-4235-a6f0-f01d8fc7ac07",
        "contextId": "6c8631c2-f267-4a35-9cc7-c06e22979d02",
        "parts": [{"text": "正在检索安全经验知识。"}]
      }
    },
    "artifacts": []
  }
}
```

帧 2，`artifactUpdate`。产物 `status` 为 `completed`，`progress` 固定为空链路、空里程碑和 `percent: 0`。实测 `citations` 共 5 条：

```json
{
  "artifactUpdate": {
    "taskId": "897ebd72-24bb-4235-a6f0-f01d8fc7ac07",
    "contextId": "6c8631c2-f267-4a35-9cc7-c06e22979d02",
    "artifact": {
      "artifactId": "ca858025-6ab1-42e5-b051-6cf346c1c780",
      "parts": [
        {
          "mediaType": "application/json",
          "data": {
            "schema": "lng.station.worker.output/v1",
            "status": "completed",
            "output": {
              "answer_status": "answered",
              "question_type": "流程步骤类",
              "paths_used": ["keyword", "vector"],
              "citations": [
                {
                  "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
                  "doc_name": "国家管网集团站场设备设施泄漏管理细则",
                  "title_name": "第三章 管理内容第四节 泄漏处置",
                  "locator": "第二十三条",
                  "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
                  "level": "集团级"
                }
              ],
              "conflicts": [],
              "suggest_intent": null,
              "ontology": {
                "adapter": "empty",
                "ran": true,
                "called_remote": false,
                "aligned": [],
                "leaf_ids": []
              },
              "conclusion": "泄漏后先设置警戒区并处置泄漏点控制事态，对暂不能消除的泄漏开展风险评估、加强巡检监控并限期整改，同时备齐应急物资和堵漏器具，按预案落实检测、防火防爆、隔离警戒疏散和安全监护。"
            },
            "progress": {"link": "", "milestone": "", "percent": 0},
            "speech": "泄漏后先设置警戒区并处置泄漏点控制事态……（实测正文更长，后接五条原文和出处）",
            "options": [],
            "delegate_to": null
          }
        }
      ]
    }
  }
}
```

帧 3，`statusUpdate`，本次实测为 `TASK_STATE_COMPLETED`。`status.message.parts[0].text` 与产物 `speech` 相同。

源码中，`statusUpdate` 在任务进入 `TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_CANCELED` 或 `TASK_STATE_INPUT_REQUIRED` 时作为最后一帧发送，发送后当前 SSE 结束。`TASK_STATE_REJECTED` 也在这个结束集合里，默认问答路径不产生。

- 返回示例（同一 `messageId` 重放，实测，只有 1 帧）：

再次提交 `msg-liantiao-stream-165257`，HTTP 200，`frame_count` 为 1。帧内仍是任务 `897ebd72-24bb-4235-a6f0-f01d8fc7ac07`，`status.state` 已是 `TASK_STATE_COMPLETED`，`artifacts` 有 1 条。没有 `artifactUpdate`，也没有 `statusUpdate`。

- 说明：断开 SSE 不会取消任务。随后用第 1.4 节的 Get 读取同一任务 ID。`actor.user_id` 只做校验，不进入问答，也不出现在产物里。`configuration.returnImmediately` 只由 `POST /message:send` 使用。`/message:stream` 不读取该字段，始终按 SSE 返回任务事件。

### 1.3 `POST /message:send` — 下发并等待或立即返回

- 请求体：与第 1.2 节相同，可加 `configuration.returnImmediately`。
- 请求示例（立即返回，实测）：

```json
{
  "message": {
    "messageId": "msg-liantiao-immediate-165257",
    "role": "ROLE_USER",
    "parts": [
      {
        "mediaType": "application/json",
        "data": {
          "schema": "lng.station.worker.input/v1",
          "trace_id": "trace-liantiao",
          "actor": {"user_id": "user-liantiao", "role": "main_operator"},
          "contract": {"intent": "knowledge_qa"},
          "step_input": {"mode": "answer", "question": "泄漏后怎么处置"}
        }
      }
    ]
  },
  "configuration": {"returnImmediately": true}
}
```

- 返回示例（200，实测。成功体包在 `task` 里，此时仍是 `TASK_STATE_WORKING`）：

```json
{
  "task": {
    "id": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
    "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
    "status": {
      "state": "TASK_STATE_WORKING",
      "message": {
        "messageId": "f867b76c-bef1-4525-a608-2e55c8fb2363",
        "role": "ROLE_AGENT",
        "taskId": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
        "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
        "parts": [{"text": "正在检索安全经验知识。"}]
      }
    },
    "artifacts": []
  }
}
```

- 请求示例（等待终态，实测）：`messageId` 为 `msg-liantiao-send-165257`，`step_input.question` 为「什么是安全阀」，`configuration.returnImmediately` 为 `false`。
- 返回示例（200，实测，引用只留 1 条）：

```json
{
  "task": {
    "id": "b854304a-6f50-4ce1-8005-8e3479eb72b4",
    "contextId": "95ca081b-6da6-4393-8254-deb279526949",
    "status": {
      "state": "TASK_STATE_COMPLETED",
      "message": {
        "role": "ROLE_AGENT",
        "parts": [
          {
            "text": "给出的原文只说明逸散性泄漏的含义，未对安全阀作出定义。\n\n术语与定义（二）逸散性泄漏主要是介质从装置的阀门、法兰、机泵、人孔等密闭系统密封处发生非预期或隐蔽泄漏。\n出处：《国家管网集团站场设备设施泄漏管理细则》第三条（二）。"
          }
        ]
      }
    },
    "artifacts": [
      {
        "artifactId": "9c1bc88a-cab5-49da-b961-e772a3c6486c",
        "parts": [
          {
            "mediaType": "application/json",
            "data": {
              "schema": "lng.station.worker.output/v1",
              "status": "completed",
              "output": {
                "answer_status": "answered",
                "question_type": "概念原理类",
                "paths_used": ["keyword", "vector"],
                "citations": [
                  {
                    "leaf_id": "kb-safety-2026-c6bfc482a961",
                    "doc_name": "国家管网集团站场设备设施泄漏管理细则",
                    "title_name": "第一章 总则",
                    "locator": "第三条（二）",
                    "quote": "术语与定义（二）逸散性泄漏主要是介质从装置的阀门、法兰、机泵、人孔等密闭系统密封处发生非预期或隐蔽泄漏。",
                    "level": "集团级"
                  }
                ],
                "conflicts": [],
                "suggest_intent": null,
                "conclusion": "给出的原文只说明逸散性泄漏的含义，未对安全阀作出定义。"
              },
              "progress": {"link": "", "milestone": "", "percent": 0},
              "options": [],
              "delegate_to": null
            }
          }
        ]
      }
    ]
  }
}
```

- 说明：`returnImmediately` 只在本接口生效。省略或设为 `false` 时，默认最多等 `A2A_SEND_WAIT_SECONDS`（本次环境为 90 秒）。本次等待在时限内完成，没有打到 504。

### 1.4 `GET /tasks/{task_id}` — 断流续取

- 请求参数：路径 `task_id`。查询参数 `historyLength` 接受非负整数。
- 请求示例（实测）：

```text
GET /tasks/897ebd72-24bb-4235-a6f0-f01d8fc7ac07?historyLength=1
A2A-Version: 1.0
```

- 返回示例（200，实测）：HTTP 200，顶层就是 Task，没有外层 `task`。`status.state` 为 `TASK_STATE_COMPLETED`，`artifacts` 长度为 1。响应里没有 `history` 字段。
- 不存在（404，实测 `GET /tasks/missing-task`）：

```json
{
  "error": {
    "code": 404,
    "status": "NOT_FOUND",
    "message": "The specified task ID does not exist or is not accessible",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_FOUND",
        "domain": "a2a-protocol.org",
        "metadata": {"taskId": "missing-task"}
      }
    ]
  }
}
```

- 说明：这是读库，不会重新执行问答。

### 1.5 `POST /tasks/{task_id}:cancel` — 取消

- 请求参数：路径 `task_id`。体可空。本次对进行中的任务提交了 `{}`，对已完成任务提交了空体。
- 返回示例（200，实测。取消第 1.3 节仍在 `WORKING` 的任务 `f5b93cd9-f57e-4510-af16-2ffaf7120f0d`）：

```json
{
  "id": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
  "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
  "status": {
    "state": "TASK_STATE_CANCELED",
    "message": {
      "messageId": "8e07fb26-f2ca-411b-a639-e78582735816",
      "role": "ROLE_AGENT",
      "taskId": "f5b93cd9-f57e-4510-af16-2ffaf7120f0d",
      "contextId": "22dafe6f-b4c2-4a6e-8f63-82cf9d99e474",
      "parts": [{"text": "任务已取消"}]
    }
  },
  "artifacts": []
}
```

- 返回示例（已完成任务不可取消，实测 400）：对已完成任务 `b854304a-6f50-4ce1-8005-8e3479eb72b4` 再取消。

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "The task cannot be canceled",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "TASK_NOT_CANCELABLE",
        "domain": "a2a-protocol.org",
        "metadata": {"taskId": "b854304a-6f50-4ce1-8005-8e3479eb72b4"}
      }
    ]
  }
}
```

- 说明：成功体是裸 Task。取消之后用 Get 读到的仍是 `TASK_STATE_CANCELED`。源码中，`TASK_STATE_SUBMITTED`、`TASK_STATE_WORKING`、`TASK_STATE_INPUT_REQUIRED` 取消返回 200。已经是 `TASK_STATE_CANCELED` 时再取消仍返回 200 和原任务。`TASK_STATE_COMPLETED`、`TASK_STATE_FAILED`、`TASK_STATE_REJECTED` 返回 400，`reason` 为 `TASK_NOT_CANCELABLE`。后两种 400 和重复取消的 200 本次没有单独重放。

### 1.6 缺协议版本

- 请求示例（实测）：`POST /message:send` 只带 `Content-Type: application/json`，不带 `A2A-Version`。
- 返回示例（400，实测）：

```json
{
  "error": {
    "code": 400,
    "status": "FAILED_PRECONDITION",
    "message": "A2A-Version must be 1.0",
    "details": [
      {
        "@type": "type.googleapis.com/google.rpc.ErrorInfo",
        "reason": "VERSION_NOT_SUPPORTED",
        "domain": "a2a-protocol.org"
      }
    ]
  }
}
```

### 1.7 问答结果与任务状态

下面是适配层的源码映射，不是本次新增的实测响应。没有检索到答案时任务仍然完成，`not_found` 不是任务失败。

| 问答结果           | A2A 任务                 | 产物 `status`     |
| -------------- | ---------------------- | --------------- |
| `answered`     | `TASK_STATE_COMPLETED` | `completed`     |
| `conflict`     | `TASK_STATE_COMPLETED` | `completed`     |
| `not_found`    | `TASK_STATE_COMPLETED` | `completed`     |
| `out_of_scope` | `TASK_STATE_COMPLETED` | `need_delegate` |
| 金仓不可用          | `TASK_STATE_FAILED`    | `failed`        |

`out_of_scope` 时产物里的 `output.answer_status` 仍是 `out_of_scope`，`delegate_to` 为 `emergency` 或 `realtime_query`。`not_found` 时产物 `output.answer_status` 为 `not_found`。

## 二、业务 REST

### 2.1 `POST /v1/knowledge/query` — 知识问答

- 请求体：

```json
{"query": "泄漏后怎么处置", "limit": 2}
```

`query` 至少 1 个字符。`limit` 为 1 到 5，默认 5。

- 返回示例（已回答，200，实测。引用共 2 条，此处留全）：

```json
{
  "status": "completed",
  "speech": "泄漏后的处置包括立即采取防范控制和应急处置措施、设置警戒区、处置泄漏点以防止事态扩大，以及对不能及时消除的泄漏进行风险评估、采取针对性防范措施、加强巡检监控并限期整改。\n\n突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。\n出处：《国家管网集团站场设备设施泄漏管理细则》第二十三条。\n\n对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。\n出处：《国家管网集团站场设备设施泄漏管理细则》第二十四条。",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
        "level": "集团级"
      },
      {
        "leaf_id": "kb-safety-2026-a0803648eacd",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十四条",
        "quote": "对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": true,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    },
    "conclusion": "泄漏后的处置包括立即采取防范控制和应急处置措施、设置警戒区、处置泄漏点以防止事态扩大，以及对不能及时消除的泄漏进行风险评估、采取针对性防范措施、加强巡检监控并限期整改。"
  },
  "cards": []
}
```

- 返回示例（范围外，200，实测 `{"query":"现在着火了","limit":2}`）：

```json
{
  "status": "completed",
  "speech": "这个问题交给应急处置。",
  "output": {
    "answer_status": "out_of_scope",
    "question_type": null,
    "paths_used": [],
    "citations": [],
    "conflicts": [],
    "suggest_intent": "emergency"
  },
  "cards": []
}
```

- 返回示例（空问句，422，实测 `{"query":""}`）：

```json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": ["body", "query"],
      "msg": "String should have at least 1 character",
      "input": "",
      "ctx": {"min_length": 1}
    }
  ]
}
```

- 说明：范围外时顶层 `status` 仍是 `completed`。本次范围外响应没有 `ontology`。调用方待确认。知识问答图并行调度路径 1、路径 2 和路径 3。路径 1 是否执行由问句类型和对象线索决定：概念原理类、比较差异类跳过；职责归属类、案例经验类执行；其他类型在本体包有对象字段，或问句点到设备、岗位、区域、作业类型、危害时执行。当前默认适配器是 `empty`，不发起远程本体查询，`called_remote` 为 false。上面示例里的 `ontology.ran` 仍是这次实测值。

### 2.2 `POST /v1/knowledge/search` — 知识检索

- 请求体：`{"query":"泄漏后怎么处置","limit":2}`。`limit` 为 1 到 20，默认 5。
- 返回示例（200，实测。两路各 2 条，这里各留第 1 条，关键词正文截取）：

```json
{
  "keyword": [
    {
      "leaf_id": "kb-safety-2026-da239c53042d",
      "doc_id": "doc-4fdceda99907d368",
      "doc_name": "国家管网集团站场设备设施泄漏管理细则",
      "title_name": "第二章 机构与职责",
      "locator": "第七条",
      "leaf_type": "responsibility",
      "text": "所属单位二级单位、基层管理单元（两级管理的作业区）贯彻落实国家、集团公司和本企业有关站场设备设施泄漏管理的工作要求……（截取）",
      "keywords": ["基层管理单元", "站场设备设施", "泄漏", "密封点", "密封点台账", "台账"],
      "obligation": "shall",
      "limit_name": null,
      "limit_value": null,
      "limit_unit": null,
      "limit_condition": null,
      "level": "集团级",
      "valid": "现行",
      "path": "keyword",
      "score": 6.0
    }
  ],
  "vector": [
    {
      "leaf_id": "kb-safety-2026-a0803648eacd",
      "doc_id": "doc-4fdceda99907d368",
      "doc_name": "国家管网集团站场设备设施泄漏管理细则",
      "title_name": "第三章 管理内容第四节 泄漏处置",
      "locator": "第二十四条",
      "leaf_type": "clause",
      "text": "对于不能及时消除的泄漏应当进行风险评估，采取针对性防范措施，加强巡检和监控，并限期整改。",
      "keywords": ["泄漏", "风险评估"],
      "obligation": "shall",
      "limit_name": null,
      "limit_value": null,
      "limit_unit": null,
      "limit_condition": null,
      "level": "集团级",
      "valid": "现行",
      "path": "vector",
      "score": 0.7800325155258179
    }
  ]
}
```

- 返回示例（问句只有一个字，200，实测 `{"query":"泄","limit":2}`）：

```json
{"keyword": [], "vector": []}
```

- 说明：命中元素实测只有上面这些键，没有 `question_types`、`work_type`、`post`、`equipment_type`、`area`、`hazard`、`safety_topic`、`ontology_refs`。一个字仍是 HTTP 200 和空数组，不是 400。调用方待确认。

### 2.3 `POST /v1/agent/safety_experience_kb/invoke` — 工人调用

- 请求示例（实测）：

```json
{
  "task_id": "task-liantiao",
  "request_id": "req-liantiao",
  "trace_id": "trace-liantiao",
  "actor": {"user_id": "operator"},
  "step_input": {"mode": "answer", "question": "泄漏后怎么处置"}
}
```

- 返回示例（200，实测。`speech` 和 5 条引用截取，三个标识原样回传）：

```json
{
  "task_id": "task-liantiao",
  "request_id": "req-liantiao",
  "trace_id": "trace-liantiao",
  "status": "completed",
  "speech": "泄漏后的处置包括立即控制泄漏点、设置警戒和防止事态扩大……（实测正文更长，后接原文和出处）",
  "output": {
    "answer_status": "answered",
    "question_type": "流程步骤类",
    "paths_used": ["keyword", "vector"],
    "citations": [
      {
        "leaf_id": "kb-safety-2026-d78d1ad9c3b5",
        "doc_name": "国家管网集团站场设备设施泄漏管理细则",
        "title_name": "第三章 管理内容第四节 泄漏处置",
        "locator": "第二十三条",
        "quote": "突发性泄漏应当立即采取防范控制和应急处置措施，设置警戒区，处置泄漏点，防止事态扩大。",
        "level": "集团级"
      }
    ],
    "conflicts": [],
    "suggest_intent": null,
    "ontology": {
      "adapter": "empty",
      "ran": true,
      "called_remote": false,
      "aligned": [],
      "leaf_ids": []
    },
    "conclusion": "泄漏后的处置包括立即控制泄漏点、设置警戒和防止事态扩大，对不能及时消除的泄漏开展风险评估、加强巡检监控并限期整改，同时配备应急物资并做好预案演练和人员培训。"
  },
  "progress": {},
  "cards": [],
  "remote": {}
}
```

- 说明：实测 `citations` 共 5 条。`progress` 和 `remote` 固定为空对象。`task_id` 是业务标识，不是 A2A 的 `task.id`。`actor.user_id` 只做校验。`object_ids` 本次未传。本接口是现有工人 REST，供本地模拟页面和兼容调用；智能大脑对接使用第一节的五个 A2A 接口。路径 1 的执行条件与第 2.1 节相同：概念原理类和比较差异类跳过，职责归属类和案例经验类执行，其他类型看本体包或问句里的对象线索。本体包非空也不会让概念原理类、比较差异类执行路径 1。当前适配器是 `empty`，`called_remote` 为 false。仓库内调用方是 `web/brain.html`。

### 2.4 `GET /v1/kb/leaves/{leaf_id}` — 现行叶子

- 请求示例（实测）：`GET /v1/kb/leaves/kb-safety-2026-da239c53042d`
- 返回示例（200，实测）：

```json
{
  "leaf_id": "kb-safety-2026-da239c53042d",
  "doc_id": "doc-4fdceda99907d368",
  "doc_name": "国家管网集团站场设备设施泄漏管理细则",
  "title_name": "第二章 机构与职责",
  "locator": "第七条",
  "leaf_type": "responsibility",
  "question_types": ["职责归属类", "条款规定类"],
  "text": "所属单位二级单位、基层管理单元（两级管理的作业区）贯彻落实国家、集团公司和本企业有关站场设备设施泄漏管理的工作要求，负责建立健全本单位密封点台账、风险分级、泄漏记录等基础信息，开展站场设备设施泄漏风险识别、泄漏检测、泄漏处置等全过程管理工作。",
  "keywords": ["基层管理单元", "站场设备设施", "泄漏", "密封点", "密封点台账", "台账", "风险分级", "泄漏检测", "泄漏处置"],
  "obligation": "shall",
  "limit_name": null,
  "limit_value": null,
  "limit_unit": null,
  "limit_condition": null,
  "work_type": [],
  "post": ["所属单位二级单位", "所属单位", "基层管理单元"],
  "equipment_type": [],
  "area": [],
  "hazard": ["泄漏"],
  "safety_topic": [],
  "level": "集团级",
  "valid": "现行",
  "ontology_refs": []
}
```

- 返回示例（404，实测 `GET /v1/kb/leaves/not-a-leaf`）：

```json
{"detail": "现行叶子不存在"}
```

- 说明：叶子读取有 23 个字段。检索命中没有其中的数组标签和 `ontology_refs`。调用方待确认。

### 2.5 `POST /v1/kb/ingest` — 复核入库

- 请求示例（实测）：`{}`
- 返回示例（200，实测）：

```json
{
  "status": "completed",
  "approved": 105,
  "skipped": 0,
  "skipped_by_status": {},
  "inserted": 0,
  "updated": 0,
  "unchanged": 105,
  "milvus_upserted": 0,
  "generated_leaf_ids": 0,
  "leaf_count": 105
}
```

- 说明：10 个键都在。这次复跑没有新增、更新或重写向量。`skipped` 等于 `skipped_by_status` 各项之和，本次为 0。调用方待确认。这是写接口，联调时不要对非正式库反复调用。

### 2.6 Milvus 只读

`GET /v1/admin/milvus/collections`

- 请求参数：无。
- 返回示例（200，实测）：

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

`GET /v1/admin/milvus/collections/clause_chunks/sample?limit=2`

- 返回示例（200，实测。`vector_preview` 实测 8 个数，这里留 4 个）：

```json
{
  "collection": "clause_chunks",
  "samples": [
    {
      "leaf_id": "kb-safety-2026-00336371ee67",
      "vector_dimension": 1024,
      "vector_preview": [-0.005033, 0.010135, -0.033111, -0.037611]
    }
  ]
}
```

实测 `samples` 共 2 条。

- 返回示例（集合不存在，404，实测）：

```json
{"detail": "集合不存在"}
```

`POST /v1/admin/milvus/search`

- 请求示例（实测）：

```json
{"query": "泄漏后怎么处置", "collection": "clause_chunks", "limit": 2}
```

- 返回示例（200，实测）：

```json
{
  "collection": "clause_chunks",
  "query": "泄漏后怎么处置",
  "hits": [
    {"leaf_id": "kb-safety-2026-a0803648eacd", "score": 0.7800325155258179},
    {"leaf_id": "kb-safety-2026-d78d1ad9c3b5", "score": 0.7618899345397949}
  ]
}
```

- 返回示例（问句只有一个字，400，实测 `{"query":"泄","limit":2}`）：

```json
{"detail": "问句至少两个字"}
```

- 说明：三个接口的响应都没有条款正文。命中只有 `leaf_id` 和 `score`。调用方待确认。

## 三、运维与模拟页面

### 3.1 `GET /health`

- 请求参数：无。
- 返回示例（200，实测）：

```json
{"status": "ok", "service": "lng-safety-kb"}
```

### 3.2 `GET /ready`

- 请求参数：无。不连接数据库和 Milvus。
- 返回示例（200，实测）：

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

- 说明：本次 `status` 为 `ready`，因为 LLM 三项配置都有值。这个字段不表示 KingbaseES 或 Milvus 已经连通。

### 3.3 `GET /brain` — 模拟页面

- 请求参数：无。
- 实测：`GET /brain` 返回 307，`Location` 为 `http://127.0.0.1:8000/brain/`。`GET /brain/` 返回 200，`Content-Type` 为 `text/html`，正文 23856 字节，开头为 `<!DOCTYPE html>`。
- 说明：页面会调用工人入口、`/health` 和 `/ready`。它不是业务 API，本清单不贴 HTML。

## 四、错误码总表

| HTTP | 本次实测                                                 | 正文                                                                                                     |
| ---- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| 200  | 问答、范围外、一个字的知识检索、A2A 下发、重放、立即返回、取消进行中的任务、入库、Milvus 读取 | 各节中的 JSON 或 SSE                                                                                        |
| 200  | 源码行为，本次未单独重放。已经是 `TASK_STATE_CANCELED` 时再取消          | 返回原任务，成功体与首次取消相同                                                                                       |
| 307  | `GET /brain`                                         | 空体，跳到 `/brain/`                                                                                        |
| 400  | Milvus 管理检索只有一个字                                     | `{"detail":"问句至少两个字"}`                                                                                 |
| 400  | 任务接口没有 `A2A-Version: 1.0`                            | `reason` 为 `VERSION_NOT_SUPPORTED`                                                                     |
| 400  | 取消已完成任务（实测）。失败或拒绝的任务同样返回 400，本次未单独触发                 | `reason` 为 `TASK_NOT_CANCELABLE`                                                                       |
| 404  | 叶子 ID 不存在                                            | `{"detail":"现行叶子不存在"}`                                                                                 |
| 404  | Milvus 集合不存在                                         | `{"detail":"集合不存在"}`                                                                                   |
| 404  | A2A 任务不存在                                            | `reason` 为 `TASK_NOT_FOUND`                                                                            |
| 422  | 知识问答的 `query` 为空字符串                                  | Pydantic `detail` 数组                                                                                   |
| 401  | 本次未触发。只有配置了 `A2A_BEARER_TOKEN` 且令牌不匹配时出现             | `reason` 为 `UNAUTHENTICATED`                                                                           |
| 500  | 本次未触发。知识检索遇到未捕获的依赖异常时由框架返回                           | 框架错误体                                                                                                  |
| 503  | 本次未触发。`/ready` 显示金仓和 Milvus 配置都在，问答与入库均成功            | 叶子、Milvus、入库为 `{"status":"failed","error":"..."}`；问答和工人调用为完整信封，`output.error` 为 `kingbase_unavailable` |
| 504  | 本次未触发。Send 在 90 秒内已经完成                               | `reason` 为 `DEADLINE_EXCEEDED`，任务继续执行                                                                  |

A2A 错误都是 `google.rpc.Status`：`error.code`、`error.status`、`error.message`、`error.details[0].reason`。业务 REST 的 400 和 404 使用 `detail` 字符串，校验失败使用 `detail` 数组。
