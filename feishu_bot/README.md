# 飞书个人单聊演示

入口独立于 FastAPI。默认只回复“公开演示：已收到单聊文本，未查询知识库。”，不需要启动问答服务。仅使用公开样例测试，勿发送公司材料、个人信息或凭据。

## 欢迎卡片和帮助菜单

在测试应用的「事件与回调」中保留长连接和接收消息事件，添加以下订阅。

| 事件 | 标识 |
| --- | --- |
| 用户和机器人的会话首次被创建 | `p2p_chat_create` |
| 用户进入与机器人的会话 | `im.chat.access_event.bot_p2p_chat_entered_v1` |
| 用户点击机器人菜单 | `application.bot.menu_v6` |

在「机器人」的自定义菜单中添加「能力介绍」，选择点击后推送事件，事件 Key 填 `lng_help`。保存测试应用配置并重启机器人。不要改动正式应用或扩大可用范围。

机器人只给配置的本人账号发送静态卡片。首次创建与进入单聊共用每天一次的额度，按本机自然日计算。飞书确认发送后，程序在 `%LOCALAPPDATA%\LNG-FeishuBot\welcome.sqlite3` 保存应用和账号组合的 UUID 与日期。重启保留记录。未确认发送时，下次进入可用同一 UUID 再试。

发送「帮助」或点击「能力介绍」可随时查看同一卡片，不占每日额度，不查询知识库。没有新增事件订阅时，仍可通过单聊发送「帮助」。普通问答继续使用原消息回复接口。

## 离线验证

在仓库根目录用 PowerShell 运行以下命令。测试只使用标准库、模拟事件、假 SDK 和假 HTTP 客户端，无需配置应用。

```powershell
.\.venv\Scripts\python.exe -I -S -B -c "import sys, unittest; sys.path.insert(0, '.'); unittest.main(module=None, argv=['unittest','discover','-s','tests','-p','test_feishu_bot.py','-v'])"
```

## 获准连接后启动

1. 在自建测试应用启用机器人，确认仅本人在可用范围，核对单聊消息接收、以机器人身份发送消息两项权限。不需要群聊权限。
2. 准备 Python 3.11+ 独立环境和 [飞书官方 Python SDK](https://github.com/larksuite/oapi-sdk-python)（包名 `lark-oapi`）。使用支持 [ClientBuilder.timeout](https://github.com/larksuite/oapi-sdk-python/blob/v2_main/lark_oapi/client.py) 与 [回复 UUID](https://github.com/larksuite/oapi-sdk-python/blob/v2_main/lark_oapi/api/im/v1/model/reply_message_request_body.py) 的版本。项目依赖未变，离线测试未验证 SDK 版本。
3. 参照同目录 `.env.example`，通过安全的进程环境注入 `FEISHU_APP_ID`、`FEISHU_APP_SECRET` 和此应用下本人的 `FEISHU_OWNER_OPEN_ID`（以 `ou_` 开头）。缺失则拒绝启动。两个演示开关都留空。入口不加载任何 .env 文件。不要把值写入仓库、命令历史或聊天。
4. 在仓库根目录用上述环境运行 `python -m feishu_bot`，只启动一个实例。入口关闭 SDK 日志，需在飞书后台确认长连接在线。选择长连接接收事件，保存并订阅 `im.message.receive_v1`，核对权限、订阅和可用范围是否已在测试版本生效。若需发布或审批，另行授权后处理。
5. 用本人账号单聊发送“你好”，预期只收到一次固定回复。按 Ctrl+C 停止。不要在未获授权时启动连接或发消息。

仅处理本人发送的 p2p 用户文本，回复目标固定为原消息。单进程按 message_id 去重一小时，重启清空，回复使用稳定 UUID。后台单线程最多容纳 16 条待处理及执行中的消息，去重记录最多 4096 条。满载丢弃新事件。回复请求设置 5 秒超时，失败时不主动重试，不打印消息或异常详情。

## 可选的隔离公开问答

默认保持关闭。只有在负责人明确确认 `127.0.0.1:8000` 的服务与真实知识库、内部数据和外部模型完全隔离，且只包含已审核公开演示数据后，才可在单独进程同时设置 `FEISHU_ENABLE_LOCAL_DEMO=1` 和 `FEISHU_CONFIRM_ISOLATED_PUBLIC_DATA=YES`。单独启用转发会拒绝启动。开关表达操作者的确认，无法自行证明服务隔离。若端口归属不明，保持关闭。

仅当文本去除首尾空白后等于“水的化学式是什么？”时才向回环地址 POST `/v1/knowledge/query`，请求固定为 `{"query":"水的化学式是什么？","limit":1}`，不附带身份、原文或会话信息。其余文本仍走固定回复。HTTP 连接和读操作超时为 3 秒，不跟随重定向。仅接受 HTTP 200、JSON、最多 64 KiB、`status=completed`、`output.answer_status=answered` 且 `speech` 精确等于“水的化学式是 H₂O。”的响应。仅回复本地预审常量，其他结果和异常统一回复“公开演示暂不可用。”，不回传原始响应、卡片或引用。

## 可选的真实知识库问答模式（默认关闭）

与上述“默认固定回复”及“隔离公开演示模式”完全独立，且与公开演示模式互斥（同时开启会拒绝启动）。仅当用户本人明确确认本机 `lng_fastapi` 知识库服务、数据范围及可能的外部模型调用已获授权时，才在当前 PowerShell 进程显式启用：

```powershell
# 启用（仅当前 PowerShell 进程生效，不写入文件）
$env:FEISHU_ENABLE_REAL_QA = "1"
$env:FEISHU_CONFIRM_REAL_QA = "YES"
# 可选：仅允许本机回环地址与 1..60 秒超时（默认 http://127.0.0.1:8000 与 25 秒）
# $env:FEISHU_KB_BASE_URL = "http://127.0.0.1:8000"
# $env:FEISHU_KB_TIMEOUT = "25"

# 回滚/关闭（恢复默认固定回复，不查询知识库）
Remove-Item Env:FEISHU_ENABLE_REAL_QA, Env:FEISHU_CONFIRM_REAL_QA, Env:FEISHU_KB_BASE_URL, Env:FEISHU_KB_TIMEOUT -ErrorAction SilentlyContinue
```

行为与边界：
- 仍严格限定本人 `FEISHU_OWNER_OPEN_ID` 的 `p2p` 单聊文本、1 小时去重与 16 并发上限；回复仅通过原 `message_id` 发回原单聊。
- 仅向本机回环地址 `POST /v1/knowledge/query` 发送 `{"query": "<去除首尾空白的问句>", "limit": 5}`，不附带 `open_id`、`message_id` 或飞书凭据；不跟随重定向。
- 问句超过 500 字直接返回“问题过长，请精简至 500 字以内后重试。”，不发请求；响应体上限 256 KiB，仅接受 HTTP 200、JSON、`status` 为 `completed`/`need_clarify` 且 `output.answer_status` 为合法枚举的响应，仅提取 `speech` 并在超过 2000 字时截断附加提示，不透传 `cards` 或内部诊断字段。
- 超时、断连、非 200（如 503）或异常响应均兜底回复“知识库问答暂不可用，请稍后重试。”，不泄露异常原文。

## 可选的本地脱敏诊断模式

默认关闭。仅当需要区分回调是否进入、静默过滤原因（如本人 `open_id` 不匹配）、任务是否入队以及回复调用成败类别时，由操作者本人在当前终端进程显式启用：

```powershell
# 启用（仅当前 PowerShell 进程生效）
$env:FEISHU_DIAGNOSTIC_MODE = "1"

# 关闭（或直接不设置该变量）
Remove-Item Env:FEISHU_DIAGNOSTIC_MODE -ErrorAction SilentlyContinue
```

诊断模式只向标准输出打印形如 `[feishu_bot:diag] <固定枚举>` 的固定状态名（如 `diagnostics_enabled`、`callback_entered`、`filter_owner_mismatch`、`task_enqueued`、`reply_started`、`reply_succeeded`、`reply_failed_proxy`、`reply_failed_tls`、`reply_failed_timeout`、`reply_failed_token`、`reply_failed_api` 等），仍保持关闭 SDK 原始日志，绝不输出消息内容、任何 ID、凭据、URL、异常原文或原始事件，也不会放宽任何过滤或启用知识库转发。
