# WeAgent 自定义插件编写说明

本文单独说明如何在 WeAgent 中创建、调试和发布自定义插件。插件属于智能体或工作流内部的工具能力，场站智能大脑通过已发布的 WeAgent 智能体调用插件结果，不直接把插件注册成主图节点。

## 1. 选择插件类型

| 类型 | 适用场景 | 需要准备的内容 |
| --- | --- | --- |
| API 插件 | 已有 HTTP API、内部业务服务或查询服务 | 服务 URL、请求方法、入参、出参、认证方式 |
| MCP 插件 | 已经实现 MCP Server，或希望以工具列表方式接入 | MCP Server 的启动命令或远程 URL、环境变量、认证方式 |

场站智能大脑的首批插件优先选择资料读取、文档转换和只读查询。正式写入、通知下发、隔离建议和控制类动作需要在主图或场景子图中经过人工确认。

## 2. 编写 API 插件

### 2.1 先固定服务契约

在创建插件前，先把每个工具写成一条稳定的服务契约。

- 工具名称和用途
- 请求方法和路径
- Path、Query、Header、Body 参数
- 参数类型、是否必填、默认值和示例
- 响应体格式和出参结构
- 超时、错误码和重试边界
- 认证方式和凭据责任人

查询类工具建议返回对象标识、查询条件、数据值、单位、采集时间、来源系统和完整性状态。不要只返回一段无法验收的自然语言。

### 2.2 创建插件

进入目标工作空间的“企业连接 > 插件管理”，选择自定义插件并创建 API 插件。可手动创建，也可通过 OpenAPI 导入。

需要填写的内容包括插件名称、插件描述、插件 URL、Header 列表和授权方式。插件名称建议使用清晰的业务名称，长度按平台规则控制在 2 到 128 个字符。插件描述说明能力和使用场景，长度按平台规则控制在 1 到 500 个字符。

授权方式可以选择无认证、Basic Auth、Bearer Token、API Key 或 OAuth2。授权凭据只写入插件授权配置，不写进提示词、代码仓库、OpenAPI 示例或 Debug 样例。

### 2.3 添加工具

可以手动添加工具，也可以导入 OpenAPI 或 CURL。

工具基本信息至少应包含以下内容。

- 工具名称和描述
- 工具路径，例如 `/v1/alarm/query`
- 请求方法，例如 `GET` 或 `POST`
- 请求体格式，例如 `json`、`form-data`、`x-www-form-urlencoded` 或 `none`
- 工具超时时间，按平台支持范围设置，默认值不应掩盖真实服务耗时
- 是否使用流式输出。只有服务支持 SSE 且符合平台数据协议时才开启

输入参数要逐项配置名称、描述、数据类型、参数位置、是否必填和默认值。参数位置可以是 Body、Path、Query 或 Header。Path 参数必须在路径中以 `{name}` 形式引用。

输出参数要配置响应体格式、名称、描述、数据类型和是否必填。必填出参会在调用结束时校验，缺失时工具调用应失败并返回明确原因。

### 2.4 OpenAPI 示例

下面的示例只展示工具契约，不包含真实地址和凭据。导入前需要替换服务地址、字段和响应结构。

```yaml
openapi: 3.0.3
info:
  title: LNG Alarm Query API
  version: 1.0.0
  description: 查询指定位号在时间范围内的报警记录
servers:
  - url: https://example.internal
paths:
  /v1/alarm/query:
    post:
      operationId: queryAlarm
      summary: 查询报警记录
      description: 只读查询指定位号的报警记录，返回数据时间和来源系统
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [tag_id, start_time, end_time]
              properties:
                tag_id:
                  type: string
                  description: 现场对象位号
                start_time:
                  type: string
                  description: 查询开始时间，使用 ISO 8601 格式
                end_time:
                  type: string
                  description: 查询结束时间，使用 ISO 8601 格式
      responses:
        '200':
          description: 查询成功
          content:
            application/json:
              schema:
                type: object
                required: [tag_id, records, source_system]
                properties:
                  tag_id:
                    type: string
                  records:
                    type: array
                    items:
                      type: object
                      required: [event_time, value, unit]
                      properties:
                        event_time:
                          type: string
                        value:
                          type: number
                        unit:
                          type: string
                  source_system:
                    type: string
```

导入后仍需在 WeAgent 工具页面检查输入输出映射，不能把 OpenAPI 文件导入成功当成工具调试完成。

### 2.5 Debug 工具

填写一组不含敏感信息的测试入参，执行 Debug 并检查以下内容。

- 请求是否发送到正确的路径和方法
- 参数是否落在正确的位置
- 必填参数缺失时是否能明确报错
- 出参是否能按配置解析
- 空结果、部分结果和服务端错误是否能区分
- 输出是否适合能力智能体的结构化 Schema

Debug 通过后再完成工具创建。不要把包含 Token、密码、真实事故记录或敏感人员信息的 Debug 结果保存为公开示例。

## 3. 编写 MCP 插件

### 3.1 选择传输方式

WeAgent 自定义 MCP 插件支持三种传输方式。

- `STDIO`。MCP Server 在平台本地运行
- `SSE`。MCP Server 通过远程服务运行
- `StreamableHTTP`。MCP Server 通过远程 HTTP 服务运行

### 3.2 STDIO 配置

STDIO 需要配置命令、参数和环境变量。平台支持 `npx`、`uvx` 和 `docker` 作为命令类型。参数之间使用空格分隔，可以引用环境变量。

示例配置如下。

```json
{
  "mcpServers": {
    "station-readonly": {
      "command": "uvx",
      "args": ["station-readonly-mcp"],
      "env": {
        "STATION_API_KEY": "<provided-by-user>"
      }
    }
  }
}
```

环境变量需要说明变量名、类型、是否敏感、是否必填和默认值。敏感变量在回显配置时使用密文显示。密钥不能写进代码包和仓库。

### 3.3 远程 MCP 配置

SSE 或 StreamableHTTP 需要填写远程 MCP URL。若服务需要认证，再配置 Basic Auth、Bearer Token、API Key 或其他平台支持的认证方式。

创建后先执行“同步工具”。同步工具需要授权时，先补齐环境变量或认证信息。同步成功后，工具列表会覆盖原来的工具列表，失败时保留原配置。

### 3.4 配置出参和 Debug

MCP 协议能够提供工具入参，但通过 `listTools` 导入的工具不能直接替代工作流所需的出参配置。同步完成后仍要补充工具描述、输出参数、必填校验和 Debug。

工具调试重点检查以下内容。

- MCP Server 是否能稳定启动或连接
- 工具名称和描述是否能让大模型正确选择
- 输入参数是否能被服务端接受
- 返回结果是否能解析为结构化出参
- 服务异常是否包含可定位的错误信息

## 4. 发布和版本管理

插件创建完成后，在插件详情页发布版本，填写版本号和版本说明。智能体或工作流使用已发布版本，插件编辑后的内容在再次发布前不会生效。

推荐按以下规则管理版本。

1. 工具路径或出参结构变化时升级版本。
2. 只修改描述时也保留发布记录，方便回溯。
3. 工作流固定勾选目标插件版本，不依赖最新草稿。
4. 插件发布后再绑定到智能体或工作流。
5. 需要共享时，再将已发布版本上架到插件中心。
6. API 插件可以导出 OpenAPI，也可以通过 OpenAPI 或 DSL 导入，便于不同空间迁移。

## 5. 在 LNG 智能大脑中绑定

### 5.1 资料读取

资料读取智能体选择流程编排型。静态 PDF、Word、Excel、CSV、TXT 和服务端渲染网页优先使用 `browser_basic`；SPA 页面使用 `browser_pro`；批量或耗时任务使用 `browser_async`，下一轮使用 `query_task` 查询。

输出至少包含来源、定位、抽取结果、任务状态和证据不足说明。当前离线文档给出的 browser 约束包括最大超时 30 分钟、默认输出字符上限 50000、默认输入页数上限 50 和最大文件 20 MB，具体上线参数以实际环境配置为准。

### 5.2 文档转换

Markdown 转换插件的输入是 Markdown 文本。需要处理 Word、PDF 等源文件时，先使用 MarkItDown 得到 Markdown，再调用 Markdown 转换工具。

大文件不要把完整内容放入主图消息。建议返回文件句柄、文件名、目标格式、版本和转换状态。当前离线文档还记录了自定义插件单次输出 2097152 字节的限制，超过时应改用文件存储、分页或知识库。

### 5.3 只读数据查询

只读 API 或 MCP 插件返回的数据至少包含对象标识、值、单位、采集时间、来源系统和完整性状态。主图节点 7 按能力智能体的出口 Schema 验收，不能直接验收插件的自由文本。

WeAgent 插件如果需要访问场站办公网，先验证 Runtime 到办公网的网络路径和网关。验证完成前，场站实时数据继续由本地 `cap.*` 能力或本网 A2A 提供。

## 6. 发布前检查清单

- [ ] 插件名称、描述、工具名称和工具描述能准确说明用途
- [ ] OpenAPI 或 MCP 工具的入参、出参和示例已固定
- [ ] 认证方式和授权责任人已确定
- [ ] 密钥没有出现在代码、提示词、仓库和调试示例中
- [ ] API 工具或 MCP 工具已经完成 Debug
- [ ] 空结果、超时、4xx、5xx 和重复调用都有处理方式
- [ ] 输出可以被能力智能体和主图节点 7 解析
- [ ] 插件已发布并绑定明确版本
- [ ] 涉及写入或控制的动作已经配置人工确认闸
- [ ] 插件的网络可达性和数据权限已经完成验证
