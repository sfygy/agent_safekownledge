# 安全经验知识库智能体：运行与测试说明

**场站 openGauss 7.0.0** 请按[部署指引](docs/modules/openGauss迁移/README.md)安装场站驱动，使用 `.env.example` 的 `127.0.0.1:54329/agents`、`agents_user` 和 `safeqa`，另行注入 `OPENGAUSS_PASSWORD`。设置 `A2A_STORE_BACKEND=opengauss` 可复用主账号，`A2A_OPENGAUSS_DSN` 留空即可。

**升级已有 A2A 任务库** 前请备份并停写。由模式所有者先执行 [会话绑定迁移](sql/migrate_a2a_sessions.sql)，自定义模式需替换脚本中的 `safeqa`。新库使用 [初始化脚本](sql/opengauss_safeqa.sql)。服务启动只检查预建模式，不执行 DDL。请将旧的 `A2A_POSTGRES_DSN` 和 `A2A_POSTGRES_SCHEMA` 改为 `A2A_OPENGAUSS_DSN` 和 `A2A_OPENGAUSS_SCHEMA`。本地 SQLite 需显式设置 `A2A_STORE_BACKEND=sqlite`，首次打开自动回填。重复绑定导致迁移回滚，请核对历史任务归属后再重试。历史空会话没有可恢复的绑定，仍可按 Task ID 查询，新请求需提供非空会话。

问答结果按顺序展示 `blocks`。有已校验的简要结论或业务提示时，首块为 `text`。两者均无时直接展示引用，并记录结论缺失。引用字段异常时本轮返回 `TASK_STATE_FAILED`，状态消息标明引用序号和错误字段。每条引用各占一个 `quote` 块，`content` 保留原文，`citation` 显示出处。无引用时只返回文字。智能大脑负责分配 `seq`。非空业务任务的 `text` 字段仍保留完整播报。

每个新会话使用唯一的 `session_id`，服务会去除首尾空白。回答完成后外层状态为 `TASK_STATE_INPUT_REQUIRED`，答案见本轮新增的 channel Artifact。续跑沿用原 `session_id` 和业务 `task_id`（可为 null）。同一 `user_id` 可以省略外层 `message.taskId` 和 `message.contextId`，服务按会话恢复并返回原 `task.id` 和 `task.contextId`。显式提供的标识仍须匹配。每轮更换 `messageId`，仅重试同一请求时复用。

## 0. 运行形态

- **服务进程直接用 Python 启动**（uvicorn 单进程），不使用 Docker。
- **中间件全部独立部署**：openGauss、Milvus、LLM 服务、bge-m3 模型目录都不在项目内编排。
- 仓库内的 Docker 相关内容只有三份，**只给测试环境 CI 构建与联调使用**（思路对齐 AgentBrain 的双层镜像 + K8s 单文件清单）：

| 文件 | 职责 |
| --- | --- |
| `Dockerfile.deps` | 依赖基础镜像（不常重建）：按 `uv.lock` 预装全部运行依赖（含 CPU 版 PyTorch） |
| `Dockerfile` | 服务镜像：FROM deps 镜像，补齐依赖 + COPY 源码，日常只构建这一个 |
| `lng-safety-kb.yaml` | 测试环境 K8s 单文件清单：Namespace + Secret + Deployment + Service + Ingress（nginx） |

## 1. 直接用 Python 启动

以下命令在仓库根目录执行。Windows 下虚拟环境解释器是 `.\.venv\Scripts\python.exe`，Linux 下是 `.venv/bin/python`，下文统一写 `python`。

### 1.1 安装依赖

需要 Python 3.12（见 `.python-version`）和 `uv`（安装方式见 `https://docs.astral.sh/uv/getting-started/installation/`）。

```bash
uv sync --extra runtime --extra dev
```

`psycopg`、`pymilvus` 和 PyTorch 在 `runtime` extra 里，不在 `dev` extra 里。导入、向量入库和评测脚本要连 openGauss 或读向量，只执行 `uv sync --extra dev` 会在导入时缺少 `psycopg`。Linux 服务器上要装 CPU 版 PyTorch 时加前缀：

```bash
UV_TORCH_BACKEND=cpu uv sync --extra runtime --extra dev
```

### 1.2 配置环境变量

```bash
cp .env.example .env   # Windows: Copy-Item .env.example .env
```

`.env` 不要提交。变量说明见第 3 节，中间件地址与模型路径见第 2 节。

### 1.3 启动与停止

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**一期只跑一个进程**：多个 worker 共用任务库时，启动回收会把对方正在执行的任务写成失败。不要加 `--workers`，也不要在同一库上起第二个实例。

服务器上需要常驻时可用 systemd（示例，路径按实际部署位置调整）：

```ini
[Unit]
Description=LNG safety experience knowledge agent
After=network-online.target

[Service]
User=app
WorkingDirectory=/opt/lng-safety-kb
EnvironmentFile=/opt/lng-safety-kb/.env
ExecStart=/opt/lng-safety-kb/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

### 1.4 健康检查

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/ready
```

`/health` 返回 `status=ok`，`service` 为 `APP_NAME`（默认 `lng-safety-kb`）。`/health` 不查询数据库，能应答只说明进程活着，不说明叶子已经导入。

`/ready` 的字段：

| 字段 | 含义 |
| --- | --- |
| `status` | 模型三项都配置时为 `ready`，否则为 `degraded` |
| `llm_configured` | `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 是否都有值 |
| `embedding_model_exists` | `BGE_MODEL_PATH` 路径是否存在。空目录也是真，不代表 `config.json` 已在 |
| `opengauss_configured` | 检查连接参数及主账号或只读凭据是否配置有效，不联网探测 |
| `milvus_configured` | `MILVUS_URI` 是否非空 |
| `ontology_adapter` | 固定 `empty` |
| `ontology_remote` | 固定 `false` |

`degraded` 只表示没有配齐生成模型，计划走 `rule_fallback`。它不表示 openGauss 或引用原文不可用。

## 2. 外部中间件与模型

| 组件 | 默认地址 / 位置 | 说明 |
| --- | --- | --- |
| openGauss | `127.0.0.1:54329`，库 `agents`，模式 `safeqa` | 主账号 `agents_user`，只读账号 `kb_reader`；A2A 任务库同库复用 |
| Milvus | `http://127.0.0.1:19530` | gRPC 端口；`9091` 是 webui/指标端口，客户端不走它 |
| LLM | `LLM_BASE_URL` 指向的 OpenAI 兼容服务 | 三项配置齐备才有模型计划 |
| bge-m3 模型 | `BGE_MODEL_PATH` 指向的本机目录 | 测试环境容器内固定 `/models/bge-m3` |

bge-m3 目录有两种合法形态：

- 目录里直接有 `config.json`。
- Hugging Face 缓存根目录 `models--BAAI--bge-m3`，其下 `snapshots\<提交号>\config.json` 存在。代码会自己选快照。

没有模型时不要创建空的模型目录。`/ready` 的 `embedding_model_exists` 只检查路径在不在，空目录也返回真；向量入库还要在该目录或 `snapshots` 下找到 `config.json`，空目录会在这一步失败。关键词检索不依赖这个模型。

问答使用的基线数据已经在仓库和镜像里：

```text
artifacts/phase2/leaves.jsonl
artifacts/phase2/leaf_manifest.json
sql/kb_leaf.sql
```

`leaf_manifest.json` 的 `counts.total_leaf_count` 是 105。来源文件是《国家管网集团站场设备设施泄漏管理细则》，`doc_id` 为 `doc-4fdceda99907d368`，其中正文 88 条、附件 1 矩阵 12 条、附件 2 检测方法 5 条。这些是已经切好的叶子，不是现场 PDF。`POST /v1/kb/ingest` 要读镜像外的复核工作簿，所以初始化不要走这个接口，用第 6 节的脚本。

正式库 `agents.safeqa` 和生产集合 `clause_chunks` 只接受 10 份资料、903 条正式叶子（`formal_903` bundle，不在 git 和镜像里）。这 105 条基线不允许写进 `agents.safeqa`，导入脚本会直接拒绝。

## 3. 环境变量

| 变量 | 作用 |
| --- | --- |
| `APP_ENV` | 运行环境标识，默认 `local`。非 `local` 环境下若未配置鉴权令牌，A2A 任务接口与管理端点均失败关闭（返回 503） |
| `OPENGAUSS_PASSWORD`、`OPENGAUSS_READONLY_PASSWORD` | openGauss 口令。只读检索优先使用 `OPENGAUSS_READONLY_PASSWORD`（`kb_reader`），未设时回退 `OPENGAUSS_PASSWORD`；入库写入必填 `OPENGAUSS_PASSWORD` |
| `OPENGAUSS_HOST`、`OPENGAUSS_PORT`、`OPENGAUSS_USER`、`OPENGAUSS_DB`、`OPENGAUSS_SCHEMA` | 连接参数。`OPENGAUSS_DB` 未设置时默认 `agents`，只能包含字母、数字和下划线 |
| `OPENGAUSS_STATEMENT_TIMEOUT_MS` | 只读查询语句超时（毫秒），默认 `5000` |
| `OPENGAUSS_URL` | 仅供 JDBC 客户端参考，不参与 Python 连接或就绪检查 |
| `LNG_DB_DRIVER` | `psycopg`（镜像默认）或 `psycopg2`（场站驱动，见 openGauss 迁移指引） |
| `BGE_MODEL_PATH` | 进程加载 bge-m3 的目录 |
| `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` | 三项都有值时 `/ready` 的 `llm_configured` 为真。缺 API Key 时 `/ready` 为 `degraded`，关键词检索和引用原文仍可用 |
| `L2_PLANNER_ENABLED`、`L2_EXECUTOR_ENABLED` | L2 自主规划与执行为可选模式，**默认关闭（`false`）**，默认走确定性 L1 链路；同时设为 `true` 可显式启用完整 L2 规划/执行与 L1 回退。`L2_PLANNER_ATTEMPTS=2` 表示启用 L2 时同一次问答最多两次规划，`L2_STEP_TIMEOUT_SECONDS=30` 为并行步骤超时（秒） |
| `A2A_BEARER_TOKEN` | A2A 任务接口鉴权令牌。仅在 `APP_ENV=local` 且留空时免鉴权；非 `local` 环境留空时拒绝放行（返回 503），已设令牌时错误/缺失返回 401 |
| `ADMIN_BEARER_TOKEN` | `/v1/kb/ingest` 与 `/v1/admin/*` 管理端点鉴权令牌；未设时回退到 `A2A_BEARER_TOKEN`，同样遵循非 `local` 失败关闭策略 |
| `A2A_SSE_TIMEOUT_SECONDS` | `/message:stream` SSE 服务端最长流式推送超时（秒），默认 `120`。测试环境 Ingress 读超时（180）必须大于它 |
| `A2A_PUBLIC_URL` | 名片上的接口地址，不要加路径前缀。直接启动默认 `http://127.0.0.1:8000`；测试环境填 Ingress 域名（如 `https://export-agent.example.com`） |
| `MILVUS_URI`、`MILVUS_SEARCH_TIMEOUT_SECONDS`、`MILVUS_TOKEN` | Milvus 地址、检索超时（默认 `10` 秒）与鉴权 token |
| `MILVUS_COLLECTION` | 向量集合名。**未设置时默认指向生产集合 `clause_chunks`**，导入命令必须显式带集合名 |
| `A2A_STORE_BACKEND` | `opengauss`（默认复用主账号）或 `sqlite`（本地文件 `data/a2a_tasks.sqlite`） |
| `A2A_OPENGAUSS_SCHEMA`、`A2A_OPENGAUSS_DSN` | A2A 任务库模式与独立连接 DSN（可选） |

## 4. 测试环境 CI 镜像

镜像只在本地构建、给测试环境 CI 联调使用，不推送私仓；`lng-safety-kb.yaml` 部署清单同样只留在本地，已加进 `.gitignore`。

**依赖基础镜像**（只在 `pyproject.toml` / `uv.lock` 变化或升级基础镜像时重建）：

```bash
docker build -f Dockerfile.deps -t registry.example.com/lng/lng-deps:py312 .
```

**服务镜像**（日常只构建这一个；改代码不触发依赖下载）：

```bash
docker build -f Dockerfile -t registry.example.com/export-agent:latest .
```

镜像里的 Torch 来自 CPU 索引上的 `torch==2.15.0`，构建结束时会检查没有装入 `nvidia-*`、`cuda-*` 或 `triton`。基础镜像 `registry.example.com/python:3.12-slim` 是私仓里的 python 官方镜像副本（3.12 的 slim 默认就是 bookworm 底版）。

## 5. 测试环境 K8s 部署（lng-safety-kb.yaml）

单文件清单：Namespace + Secret + Deployment（单副本 Recreate）+ Service（ClusterIP）+ Ingress（nginx）。中间件全部按外部实例访问，模型用节点 hostPath 挂载。

**部署前必改**：

| 项 | 位置 | 说明 |
| --- | --- | --- |
| Secret 占位值 | `export-agent-secrets` | `OPENGAUSS_PASSWORD`、`OPENGAUSS_READONLY_PASSWORD`、`LLM_API_KEY`、`A2A_BEARER_TOKEN`、`ADMIN_BEARER_TOKEN`。填好口令的文件不要提交进 git |
| bge-m3 hostPath | `volumes[0].hostPath.path` | 默认 `/data/models/bge-m3`，改成测试节点实际路径。目录不存在时向量检索不可用，关键词检索不受影响。多节点集群需固定节点或改 PVC/NFS |
| 中间件地址 | `MILVUS_URI`、`OPENGAUSS_*` | 与测试环境实际实例核对 |
| Ingress 域名 | `rules[0].host` 与 `A2A_PUBLIC_URL` | 两处必须同源同 scheme，`A2A_PUBLIC_URL` 不要加路径前缀 |

部署与查看：

```bash
kubectl apply -f lng-safety-kb.yaml
kubectl -n export-agent get pods
kubectl -n export-agent rollout status deploy/export-agent
kubectl -n export-agent logs deploy/export-agent --tail=200
```

清单里不配置 K8s 探针；Pod 起来后按第 1.4 节手工核对 `/health` 与 `/ready`（能应答只说明进程活着、配置已注入，不说明叶子已导入或中间件可达）。

A2A 的 `/message:stream` 是 SSE 长连接，Ingress 上已配置两条注解：`proxy-buffering: off`（关闭代理缓冲，事件实时下发）和 `proxy-read-timeout: 180`（大于 `A2A_SSE_TIMEOUT_SECONDS=120`）。不要删这两条，否则流式回答会被代理缓冲或中途掐断。

本机访问测试环境服务（不想走 Ingress 时）：

```bash
kubectl -n export-agent port-forward svc/export-agent 8000:8000
```

然后按 `http://127.0.0.1:8000` 使用下面各节的命令。注意 port-forward 只转发 HTTP，`A2A_PUBLIC_URL` 仍应保持 Ingress 域名。

## 6. 知识库初始化与核对

导入脚本自带生产保护（`scripts/load_guards.py`）：

- 本地 `127.0.0.1:54329` 使用 `agents`（PG）。旧 A 库 `agents_a_backup` 默认只读，应用账号已撤销写权限，两个应用账号均无建表或增删改权限。在线审核入库与 kb_reader 授权入口拒绝 agents_a_backup 和 lng_kb，允许 agents。向备份库批量导入时即使带 `--allow-baseline` 也拒绝该库。`agents` 和 `lng_kb` 均为受保护库，写入它们必须显式 `--allow-baseline`，且进程环境里已显式设置同名的 `OPENGAUSS_DB`。
- 生产集合 `clause_chunks` 同理：必须显式 `--allow-baseline` 且显式 `MILVUS_COLLECTION=clause_chunks`；写入前校验恰好 10 份资料、903 条唯一叶子。
- `load_kb_leaves.py`（105 条基线）**拒绝写入 `agents.safeqa`**。基线只能进非生产库。正式库必须用 `load_eval_documents.py --bundle-dir formal_903/docs --allow-baseline` 导入 903 条正式叶子。
- 未设 `MILVUS_COLLECTION` 时向量命令默认指向生产集合 `clause_chunks`，每条导入命令都必须显式带集合名。
- 所有导入命令必须已设置 `OPENGAUSS_PASSWORD`。

### 6.1 正式库 agents.safeqa（903 条）

在有 `formal_903` bundle 的机器上执行（bundle 不在 git 和镜像里）：

```bash
export OPENGAUSS_HOST=127.0.0.1 OPENGAUSS_PORT=54329
export OPENGAUSS_USER=agents_user OPENGAUSS_PASSWORD='<口令>'
export OPENGAUSS_DB=agents
python scripts/load_eval_documents.py --bundle-dir formal_903/docs --allow-baseline
```

向量入库（同一批叶子，删除并重建集合）：

```bash
export MILVUS_URI=http://127.0.0.1:19530
export MILVUS_COLLECTION=clause_chunks
export BGE_MODEL_PATH='<bge-m3 目录>'
python scripts/load_milvus_vectors.py --jsonl <formal_903 合并后的 leaves.jsonl> --allow-baseline
```

脚本只按传入的 jsonl 编码，不从 openGauss 读叶子。`--jsonl` 传 105 条基线时生产集合会只剩基线，必须传 903 条正式叶子。

### 6.2 测试环境容器内执行

测试环境的 pod 已经配好连接与模型挂载，可以用 `kubectl exec` 直接跑（镜像里只有 105 条基线，正式 903 条要先 `kubectl cp` 进去或改在主机执行）：

```bash
kubectl -n export-agent exec deploy/export-agent -- \
  python scripts/load_kb_leaves.py --help
```

注意 pod 环境里 `OPENGAUSS_DB=agents`、`MILVUS_COLLECTION` 未设置（默认生产集合），覆盖环境变量用 `env` 前缀：

```bash
kubectl -n export-agent exec deploy/export-agent -- \
  env MILVUS_COLLECTION=clause_chunks_eval BGE_MODEL_PATH=/models/bge-m3 \
  python scripts/load_milvus_vectors.py --jsonl /tmp/leaves.jsonl
```

### 6.3 核对条数

```bash
kubectl -n export-agent exec deploy/export-agent -- python -c "
import os, psycopg
conn = psycopg.connect(host=os.environ['OPENGAUSS_HOST'], port=int(os.environ['OPENGAUSS_PORT']),
    user=os.environ['OPENGAUSS_USER'], password=os.environ['OPENGAUSS_PASSWORD'],
    dbname=os.environ['OPENGAUSS_DB'])
print(conn.execute('SELECT count(*) FROM safeqa.kb_leaf').fetchone()[0])
"
```

正式库应为 903。再用同一份叶子 jsonl 比较 `leaf_id` 集合（脚本或 python 均可），Milvus 侧用 `MilvusClient.query` 对比集合内 `leaf_id`。`load_milvus_vectors.py` 打印的 `kingbase_text_matches` 只代表第一条样本，不能证明全部一致。

## 7. 工作台第一条问答，并核对来源

直接启动时浏览器打开 `http://127.0.0.1:8000/a2a`；测试环境走 Ingress 域名或 port-forward。页面标题是「A2A 联调工作台」。左上角服务状态来自 `GET /health` 和 `GET /.well-known/agent-card.json`。名片技能 id 应为 `safety_experience_kb`，接口绑定为 `HTTP+JSON` `1.0`。

1. 在「快速生成一条问句」填入 `什么是突发性泄漏？`。页面默认句是 `发生设备泄漏应该如何处置？`，两条都可以，但概念定义用前一句更容易对照术语叶子。
2. 点「生成请求」。请求体是 `message.role=ROLE_USER`，`message.parts[0].data.schema` 为 `lng.station.worker.input/v1`，`step_input.mode` 为 `answer`，`step_input.question` 为刚才的问句，`step_input.question_type` 为 `条款规定类`。
3. 配置了 `A2A_BEARER_TOKEN` 时，把同一个值填进 Bearer 框。留空则不要填。
4. 点「发送 A2A 请求」。页面请求 `POST /message:stream`，并带 `Content-Type: application/json` 和 `A2A-Version: 1.0`。

页面模板把 `question_type` 先写成 `条款规定类`。服务会按问句重新分类，`什么是突发性泄漏？` 的 `output.question_type` 可以是 `概念原理类`。核对时以 `leaf_id` 和原文为准。

看「引用证据」和「结构化 output」。引用字段是：

| 字段 | 含义 |
| --- | --- |
| `leaf_id` | 叶子主键 |
| `doc_name` | 文件名 |
| `title_name` | 章节名 |
| `locator` | 条款定位 |
| `quote` | 引用原文，应等于 openGauss 的 `text` |
| `level` | 发文层级 |

再用叶子接口回查（把 `<leaf_id>` 换成页面上的值）：

```bash
curl -s "http://127.0.0.1:8000/v1/kb/leaves/<leaf_id>"
```

`text` 必须与 `quote` 一致，`locator`、`doc_name` 必须与引用一致，`valid` 应为 `现行`。接口找不到现行叶子时返回 404，连不上库时返回 503，正文是 `kingbase_unavailable`。

也可以不经过页面，直接问知识接口：

```bash
curl -s -X POST http://127.0.0.1:8000/v1/knowledge/query \
  -H 'Content-Type: application/json; charset=utf-8' \
  -d '{"query":"什么是突发性泄漏？","limit":3}'
```

响应里的 `output.citations` 使用同一组字段。`speech` 在响应顶层，不在 `output` 里面；其中的出处行以 `出处：` 开头。

工作台里的计划包在 Worker 输出信封中。顶层 `schema` 是 `lng.station.worker.output/v1`。`lng.local.task_plan/v1` 和 `plan_source` 在 `output` 里面：`output.kind` 为 `task_plan`，`output.schema` 为 `lng.local.task_plan/v1`，`output.plan_source` 在没有配齐模型时可以是 `rule_fallback`。`rule_fallback` 表示规则计划，不是模型计划。不要把 `rule_fallback`、页面模拟或缺少向量的关键词结果写成真实模型验收。

`A2A_PUBLIC_URL` 如果写成带路径的地址，A2A 路由会挂到该路径下，工作台却仍然请求根路径 `/message:stream`，页面会失败。

模拟页 `/brain` 不是智能大脑。

## 8. A2A 冒烟

冒烟在主机上跑，对着已经启动的服务（直接启动或测试环境 port-forward 均可）。它使用 HTTP 客户端模拟大脑，不代替大脑节点 6 发任务，也不代替节点 7 收结果。

```bash
python -B -X utf8 scripts/run_brain_a2a.py --base-url http://127.0.0.1:8000 --expect-status completed
python -B -X utf8 -m scripts.verify_brain_a2a --base-url http://127.0.0.1:8000 --expect-l2-plan
```

两条命令的默认问句都是 `什么是突发性泄漏？`。服务配置了 `A2A_BEARER_TOKEN` 时，先在同一个窗口设置同名环境变量，或给第一条加上 `--token`。第二条读取 `A2A_BEARER_TOKEN`。

`run_brain_a2a.py` 检查名片、鉴权、版本、错误体、阻塞 `message:send`、SSE、`tasks/{id}`、相同 `messageId` 重放、L2 计划、澄清续跑、越界分流和取消。`--expect-status completed` 时，完成结果里的每条引用都要有 `leaf_id`、`quote` 和 `locator`。T08 分别看阻塞 Send 和 SSE 的第一份计划，默认允许 `llm` 或 `rule_fallback`，两边可以不同。加上 `--require-llm-plan` 后，两边都必须是 `llm`，任一端为规则降级就在 T08 失败并退出 `1`。没有模型配置时不要加这个参数，退出 `1` 是预期，不是服务崩溃。

`verify_brain_a2a.py` 的 `--base-url` 必填。`--expect-l2-plan` 仅在服务端显式开启 `L2_PLANNER_ENABLED=true` 时适用（默认关闭 L2 时可省略该参数），要求流里出现 L2 计划，规则计划也可以通过。它还检查澄清重放、原任务续跑和取消。

退出码：`0` 是检查通过，`1` 是某个检查失败，`2` 是参数错误。失败 JSON 里的 `failed_check` 和 `error` 指明断点。成功 JSON 的 `ok` 为 `true`。

定向回归不连接 openGauss：

```bash
python -B -X utf8 -m pytest -p no:cacheprovider -q tests/test_brain_a2a_smoke.py tests/test_l2_a2a.py
```

这两组使用内存任务库和替身检索。通过它们不等于上一节的真实叶子回查已经通过。

## 9. 评测入口

评测不得写入生产库 `agents` 和生产集合 `clause_chunks`。评测目标是独立实例或同实例上的评测库/集合（`lng_kb_eval` / `clause_chunks_eval`），每次导入前先核对当前窗口指向：

```bash
echo "HOST=$OPENGAUSS_HOST PORT=$OPENGAUSS_PORT DB=$OPENGAUSS_DB COLLECTION=$MILVUS_COLLECTION"
```

十份评测资料（`导入文件lng_kb_eval`）不在仓库里。转换入口是 `scripts/convert_team_chunks_to_leaves.py`：对每一对切分 jsonl 和问题工作簿，去掉只重复子块的父块、按正文去重，生成 `leaves.jsonl`、`manifest.json`、`questions.jsonl`。这十份资料的 `status` 全是 `待核实`、`citable_as_source` 全是 `false`，必须带 `--eval-override` 才能转换出 `valid=现行` 的叶子（检索 SQL 只取 `valid='现行'`，否则 903 条会全部消失）。十份合计 903 条叶子、858 道题，`leaf_id` 无重复；若转换后不是 903，先核对输入文件，不要改验收值。

```powershell
$outRoot = Join-Path $env:TEMP 'lng-kb-eval-leaves'
# 每对:$pair.Chunk 为切分 jsonl,$pair.Question 为问题工作簿,文件名见 导入文件lng_kb_eval
.\.venv\Scripts\python.exe scripts\convert_team_chunks_to_leaves.py --jsonl $pair.Chunk --questions $pair.Question --out-dir (Join-Path $outRoot $pair.Name) --eval-override
```

写入评测库（固定拒绝 `lng_kb`；默认先 `TRUNCATE` 评测库，`--append` 才保留旧行）：

```powershell
$env:OPENGAUSS_HOST = '127.0.0.1'; $env:OPENGAUSS_PORT = '54329'
$env:OPENGAUSS_USER = 'agents_user'; $env:OPENGAUSS_PASSWORD = '<口令>'
$env:OPENGAUSS_DB = 'lng_kb_eval'
# 每个 --jsonl 紧挨自己的 --manifest,十个目录按顺序追加
.\.venv\Scripts\python.exe scripts\load_eval_documents.py --jsonl <dir1>\leaves.jsonl --manifest <dir1>\manifest.json ...
```

向量入库用十份合并后的 `leaves.jsonl`（不能拿合并文件去评分，评分一次只接受一个 `doc_id`）：

```powershell
$env:MILVUS_URI = 'http://127.0.0.1:19530'
$env:MILVUS_COLLECTION = 'clause_chunks_eval'
$env:BGE_MODEL_PATH = '<bge-m3 目录>'
.\.venv\Scripts\python.exe scripts\load_milvus_vectors.py --jsonl <合并后的 leaves.jsonl>
```

脚本在写入前核对 `kb.kb_leaf` 的唯一约束必须是 `UNIQUE (doc_id, locator)`；仍是旧单列约束时只有显式 `--apply-composite-unique-migration` 才会执行 `sql/migrations/001_unique_doc_id_locator.sql`（幂等）。

正式评分一次只接受一份资料，三个路径用同一份资料的转换结果：

```powershell
.\.venv\Scripts\python.exe scripts\run_retrieval_eval_mvp.py `
  --jsonl <某一份资料的leaves.jsonl> `
  --manifest <同一份资料的manifest.json> `
  --questions <同一份资料的questions.jsonl> `
  --dataset-id 批次名 `
  --out (Join-Path $env:TEMP 'lng-eval-out')
```

`--dataset-id` 不能是 `baseline`、`baseline_v1`、`production`、`lng_kb` 或 `clause_chunks`。`--dry-run` 只映射标准答案并写报告骨架，不调用问答。`--compare-l2` 用同一题集比较 L1 和 L2。`--top-k` 只能是 `5`。仓库里可直接 dry-run 的跟踪小样本有两套：`artifacts\gate1_eval_smoke\` 和 `artifacts\eval\l2_gate_f_sample\input\`。

## 10. 常见故障

| 现象 | 处理 |
| --- | --- |
| `未配置 OPENGAUSS_PASSWORD` | `.env` 或进程环境里填写口令后再导入 |
| `禁止指向生产库 agents` / `禁止写生产 Collection clause_chunks` | 生产导入必须 `--allow-baseline` 且显式设置 `OPENGAUSS_DB` / `MILVUS_COLLECTION`；评测改用 `lng_kb_eval` / `clause_chunks_eval` |
| `禁止单文档覆盖 agents.safeqa` | 基线脚本不能写正式库。用 `load_eval_documents.py --bundle-dir formal_903/docs --allow-baseline` 导入 903 条正式叶子 |
| 问答返回 `kingbase_unavailable` | 核对 `OPENGAUSS_*` 连接与口令、中间件是否可达，以及叶子是否已导入 |
| 管理接口返回 `milvus_unavailable` | 核对 `MILVUS_URI` 与中间件状态 |
| A2A/管理接口返回 503 且日志提示鉴权未配置 | 非 `local` 环境失败关闭：配置 `A2A_BEARER_TOKEN` / `ADMIN_BEARER_TOKEN` 后重启（K8s 环境改 Secret 后 `kubectl rollout restart`） |
| `/ready` 为 `degraded` | 补齐三个 LLM 变量后重启。引用原文不因此改变 |
| `embedding_model_exists` 为假 | `BGE_MODEL_PATH` 路径不存在 |
| 向量入库找不到 `config.json` | `embedding_model_exists` 仍可能为真。检查目录本身或 `snapshots` 下有没有 `config.json`，不要用空目录充数 |
| 向量维度不是 1024 | 模型必须是 bge-m3。不要换成别的嵌入模型 |
| 向量 `added` 是 105，库里却是 903 | `load_milvus_vectors.py` 默认读 105 条基线。传入 903 条的合并 jsonl，并显式带集合名 |
| 工作台发送失败，但直接请求名片正常 | 检查是否给 `A2A_PUBLIC_URL` 加了路径前缀，或与 Ingress 域名不同源 |
| 冒烟 T08 在 `--require-llm-plan` 下退出 1 | 没有可用模型时这是预期。去掉该参数后，`rule_fallback` 可以通过本地冒烟 |
| 测试环境流式回答卡住或整段一次吐出 | Ingress 的 `proxy-buffering: off` / `proxy-read-timeout` 注解被删了，恢复 `lng-safety-kb.yaml` 里的两条注解 |
| 测试环境 Pod 起不来，事件提示 hostPath 挂载失败 | 节点上没有 `/data/models/bge-m3`。修路径或把模型放到目标节点 |
| 测试环境 Pod `ImagePullBackOff` | 本机没有 `registry.example.com/export-agent` 镜像，先按第 4 节构建 |
| 主机导入报缺少 `psycopg` | 执行 `uv sync --extra runtime --extra dev`。只装 `dev` extra 不够 |
| `JSONL doc_id 与 manifest 不一致` | 评分一次只接受一份资料。按第 9 节把每一对 jsonl 和 manifest 分开运行 |

口令或 API Key 出现在终端、日志或文档里时，在本机更换，并检查 `.env` 与集群 Secret。不要把真实值贴到聊天或提交里。

## 11. 真实大脑联调还缺什么

本地工作台、`/brain`、`scripts/run_brain_a2a.py` 和 `scripts/verify_brain_a2a.py` 都是本机模拟。它们不能代替真实智能大脑。

真实联调至少要同时满足：

- 大脑所在网络能访问名片 `supportedInterfaces[].url`。只监听 `127.0.0.1` 时，另一台机器访问不到。
- 大脑按名片发送 `A2A-Version: 1.0`。配置了 `A2A_BEARER_TOKEN` 时，请求带 `Authorization: Bearer <同一个令牌>`，名片里才会声明 Bearer。
- 下发的 data Part 使用 `lng.station.worker.input/v1`，知识问答的 `contract.intent` 为 `knowledge_qa`，`step_input.mode` 为 `answer`。
- `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 可用，并且 `L2_PLANNER_PROVIDER`、`L2_PLANNER_MODEL` 指向这套模型。这样计划的 `plan_source` 才能是 `llm`。只打开 `L2_PLANNER_ENABLED` 和 `L2_EXECUTOR_ENABLED` 并不自动产生模型计划。
- 大脑侧完成技能注册、节点 6 的任务下发和节点 7 的结果接收。这些不在本仓库里。
- 本体仍是空适配器。现场设备、岗位和真实本体不在本次启动范围内。

没有上述条件时，本地冒烟即使退出 `0`，也只说明当前服务和模拟客户端的契约。它不是真实大脑验收，也不是真实模型验收。
