# 安全经验知识智能体：测试运行说明

本文给测试同事在仓库根目录启动当前 `main`。默认使用根目录 `compose.yaml`，不要先用 `deploy/milvus-standalone.yml`。那份文件只启动一套独立的 Milvus，容器名是 `lng-milvus`、`lng-milvus-etcd`、`lng-milvus-minio`、`lng-attu`，MinIO 镜像名是 `yuxi-minio:RELEASE.2024-12-18T13-15-44Z`，端口绑在 `0.0.0.0:19530` 和 `3000`。它和根目录 Compose 会抢 `19530`，也不能代替应用和 KingbaseES。

下面的步骤在仓库根目录执行。本机检出路径是 `G:\实习工作\lng_fastapi`。服务只回答安全知识，不连接真实场站本体，也不能代替智能大脑。

## 1. 安装和 Docker 服务

需要：

- Windows 上的 Docker Desktop，引擎为 Linux。
- 能构建镜像的网络。应用基础镜像是 `python:3.12-slim-bookworm`，Python 依赖在构建时安装。
- 仓库 `.python-version` 是 `3.12`。主机上的冒烟和评测使用 `.venv`，不要求把这套虚拟环境装进镜像。

在仓库根目录检查：

```powershell
docker version
docker compose version
docker info --format '{{.OSType}}'
```

最后一条应输出 `linux`。

主机脚本先要有 `uv`。安装方式见 `https://docs.astral.sh/uv/getting-started/installation/`。在仓库根目录执行：

```powershell
uv sync --extra runtime --extra dev
```

`psycopg`、`pymilvus` 和 PyTorch 在 `runtime` extra 里，不在 `dev` extra 里。主机上的 `import_lng_kb.ps1`、`import_lng_kb_eval.ps1`、`load_eval_documents.py`、`load_milvus_vectors.py` 和评测脚本都要连 KingbaseES 或读向量，只执行 `uv sync --extra dev` 会在导入时缺少 `psycopg`。`dev` extra 里的 `httpx` 和 `pytest` 给第 7 节的冒烟和回归使用。容器内入库使用镜像里已经装好的 CPU 版 PyTorch，不依赖这台 Windows 机器上的 CUDA。

## 2. 应用镜像和 KingbaseES 镜像从哪里来

| 组件 | 镜像 | 全新环境怎么准备 |
| --- | --- | --- |
| 应用基础镜像 | `python:3.12-slim-bookworm` | `docker build` 从 Docker Hub 拉取。仓库不附带这个 tar |
| 应用 | `lng-safety-kb:0.1.0` | 只能本地构建或 `docker load`。`pull_policy: never`，不会自动拉取 |
| KingbaseES | `kingbase_v009r001c010b0004_single_x86:v1` | 仓库没有镜像、安装包、下载地址和校验值。`pull_policy: never` |
| Milvus | `milvusdb/milvus:v3.0.2` | 公开仓库可拉取。2026-12-10 的独立复跑里 `docker manifest inspect` 退出 0 |
| etcd | `quay.io/coreos/etcd:v3.5.25` | 同上，该次 manifest 检查退出 0 |
| MinIO | `quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z` | 匿名拉取当前返回 401。仓库没有 tar，也不能改用本机旧缓存冒充首次取得 |
| Attu | `zilliz/attu:v3.0.2` | 只有 `--profile view` 才启动。该次 manifest 检查退出 0 |

构建应用镜像：

```powershell
docker build -t lng-safety-kb:0.1.0 .
docker image inspect lng-safety-kb:0.1.0
```

镜像里的 Torch 来自 CPU 索引上的 `torch==2.15.0`。构建结束时会检查没有装入 `nvidia-*`、`cuda-*` 或 `triton`。因此容器里的向量计算是 CPU，不是本机 GPU。

`scripts\export_delivery.ps1` 会构建同一个标签，并把镜像存成 `dist\交付\lng-safety-kb.tar`。它复制出去的 `交付说明.md` 仍是 `docs\archive\初搭建智能体\智能体交付说明.md`。测试步骤以本文件为准。

KingbaseES 不随项目分发。`docs\archive\初搭建智能体\金仓数据库安装与导入说明.md` 只写了人大金仓官方渠道或公司内部仓库，没有 URL、工单、联系人或校验值。交付方需要另外提供 x86_64 单机版 `v009r001c010b0004` 的镜像 tar 或安装包，以及加载后应使用的标签和校验值。拿到 tar 之后：

```powershell
$loadedTag = '加载后的仓库名:标签'
docker load -i .\交付方提供的镜像.tar
docker tag $loadedTag kingbase_v009r001c010b0004_single_x86:v1
docker image inspect kingbase_v009r001c010b0004_single_x86:v1
```

没有这份材料时，不要启动第 4 节。根目录 Compose 会创建容器名 `kingbase`。不要同时运行 `scripts\install_kingbase.ps1`：那个脚本也使用容器名 `kingbase`，并且使用没有项目前缀的卷名 `kingbase_data`。

MinIO 同样没有放进仓库。`docker pull quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z` 对匿名访问返回 401，Docker Hub 上的 `minio/minio` 同名标签也不能匿名取得。`compose.yaml` 仍引用前一个标签，因为还没有一份已经拉取成功、并可交给同事的替代地址。交付方需要提供该 RELEASE 的镜像 tar 或一个当前网络能够拉取的仓库地址，并给出校验值。镜像要能执行 `server /minio_data --console-address ":9001"`，并接受 `MINIO_ROOT_USER`、`MINIO_ROOT_PASSWORD`。在此之前，全新机器的 `docker compose up` 会停在 MinIO，应用不会启动。不要把某台机器上已经存在的 `yuxi-minio` 或其他缓存标签写成首次安装步骤。

在本检出目录 `G:\实习工作\lng_fastapi` 下直接运行时，Compose 项目名是 `lng_fastapi`。命名卷的实际名字是：

```text
lng_fastapi_kingbase_data
lng_fastapi_lng_milvus_etcd
lng_fastapi_lng_milvus_minio
lng_fastapi_lng_milvus_data
```

`compose.yaml` 里的短名 `kingbase_data` 会加上项目前缀，不会变成单独的 `kingbase_data`。用下面的命令核对，不要删除名字刚好是 `kingbase_data` 的卷，那是安装脚本留下的另一份数据：

```powershell
docker volume ls --filter name=lng_fastapi_
```

## 3. 模型、脱敏数据和环境变量

```powershell
if (Test-Path .env) {
  Write-Host ".env 已存在，本命令不会覆盖。请按下面的表手工核对新增变量。"
} else {
  Copy-Item .env.example .env
}
notepad .env
```

`.env` 不要提交。至少填写 `KINGBASE_PASSWORD`。口令只用字母、数字、点、下划线和短横线，避免 Compose 插值被特殊字符打断。`KINGBASE_PASSWORD` 留空时，`docker compose up` 会直接拒绝启动。

| 变量 | 作用 |
| --- | --- |
| `APP_ENV` | 运行环境标识，默认 `local`。非 `local` 环境下若未配置鉴权令牌，A2A 任务接口与管理端点均失败关闭（返回 503） |
| `KINGBASE_PASSWORD`、`KINGBASE_READONLY_PASSWORD` | KingbaseES 口令。只读检索优先使用 `KINGBASE_READONLY_PASSWORD`（`kb_reader`），未设时回退 `KINGBASE_PASSWORD`；入库写入必填 `KINGBASE_PASSWORD`。不再调用 `docker exec` 读取容器口令 |
| `KINGBASE_HOST`、`KINGBASE_PORT`、`KINGBASE_USER` | 主机脚本使用。默认 `127.0.0.1`、`54321`、`system`。容器内会被改成服务名 `kingbase`、端口 `54321` |
| `KINGBASE_STATEMENT_TIMEOUT_MS` | KingbaseES 只读查询语句超时（毫秒），默认 `5000` |
| `KINGBASE_URL` | 只给 `/ready` 看是否写过，不参与真实连接 |
| `BGE_MODEL_PATH` | 主机进程加载 bge-m3 的目录 |
| `BGE_MODEL_HOST_PATH` | 只给 Compose 挂载。容器内固定为 `/models/bge-m3`。不设置时挂载 `./models/bge-m3` |
| `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` | 三项都有值时 `/ready` 的 `llm_configured` 为真。缺 API Key 时 `/ready` 为 `degraded`，关键词检索和引用原文仍可用 |
| `L2_PLANNER_ENABLED`、`L2_EXECUTOR_ENABLED` | L2 自主规划与执行为可选模式，**默认关闭（`false`）**，默认走确定性 L1 链路；同时设为 `true` 可显式启用完整 L2 规划/执行与 L1 回退。`L2_PLANNER_ATTEMPTS=2` 表示启用 L2 时同一次问答最多两次规划，`L2_STEP_TIMEOUT_SECONDS=30` 为并行步骤超时（秒） |
| `A2A_BEARER_TOKEN` | A2A 任务接口鉴权令牌。仅在 `APP_ENV=local` 且留空时免鉴权；非 `local` 环境留空时拒绝放行（返回 503），已设令牌时错误/缺失返回 401 |
| `ADMIN_BEARER_TOKEN` | `/v1/kb/ingest` 与 `/v1/admin/*` 管理端点鉴权令牌；未设时回退到 `A2A_BEARER_TOKEN`，同样遵循非 `local` 失败关闭策略 |
| `A2A_SSE_TIMEOUT_SECONDS` | `/message:stream` SSE 服务端最长流式推送超时（秒），默认 `120` |
| `A2A_PUBLIC_URL` | 默认 `http://127.0.0.1:8000`，不要加路径前缀 |
| `MILVUS_URI`、`MILVUS_SEARCH_TIMEOUT_SECONDS` | 主机默认 `http://127.0.0.1:19530`（容器内固定为 `http://milvus:19530`）；向量检索超时默认 `10` 秒 |

不要在 `.env` 里写 `KINGBASE_DB` 或 `MILVUS_COLLECTION`。`.env` 和进程都没设置时，库名是 `lng_kb`，集合名是 `clause_chunks`。当前 PowerShell 如果已经设置了 `KINGBASE_DB`，`docker compose` 会把这个值插进 app，覆盖 `lng_kb` 这个默认值。评测库和评测集合只在当前窗口临时设置，导入见第 5 节，评分见第 8 节。

bge-m3 目录有两种合法形态：

- 目录里直接有 `config.json`。
- Hugging Face 缓存根目录 `models--BAAI--bge-m3`，其下 `snapshots\<提交号>\config.json` 存在。代码会自己选快照。

本机缓存示例：

```text
C:\Users\你的用户名\.cache\huggingface\hub\models--BAAI--bge-m3
```

挂载这个目录：

```powershell
# 写在 .env 中，改成你自己的路径。不要写尖括号，PowerShell 会把未加引号的 < 当成保留运算符。
# BGE_MODEL_HOST_PATH=C:/Users/你的用户名/.cache/huggingface/hub/models--BAAI--bge-m3
```

没有模型时不要创建空的 `models\bge-m3`。`/ready` 的 `embedding_model_exists` 只检查这个路径在不在，空目录也返回真。向量入库还要在该目录或 `snapshots` 下找到 `config.json`，空目录会在这一步失败。关键词检索不依赖这个模型。

问答使用的基线数据已经在仓库和镜像里：

```text
artifacts/phase2/leaves.jsonl
artifacts/phase2/leaf_manifest.json
sql/kb_leaf.sql
```

`leaf_manifest.json` 的 `counts.total_leaf_count` 是 105。来源文件是《国家管网集团站场设备设施泄漏管理细则》，`doc_id` 为 `doc-4fdceda99907d368`，其中正文 88 条、附件 1 矩阵 12 条、附件 2 检测方法 5 条。这些是已经切好的叶子，不是现场 PDF。`Dockerfile` 对 `artifacts/phase2` 显式只复制 `leaves.jsonl` 和 `leaf_manifest.json`，原始 PDF 和复核工作簿 `artifacts/phase2/leaf_review.xlsx` 不会进入镜像。`POST /v1/kb/ingest` 要读这本工作簿，所以初始化不要走这个接口，用下一节的脚本。

这 105 条只给默认问答库 `lng_kb` 和集合 `clause_chunks`。标准评测库 `lng_kb_eval` 和集合 `clause_chunks_eval` 来自 `导入文件lng_kb_eval` 的十份资料，不使用这 105 条。该目录被 `.gitignore` 排除，不在 git 和镜像里。

## 4. 启动、容器状态和健康检查

确认 `8000`、`54321`、`19530` 没有被占用，并且不存在名为 `kingbase` 的容器。已有同名容器或这些端口上的库时，不要执行 `docker compose up`，也不要 `docker compose down -v`。那会碰到别人的容器、库或卷。

```powershell
docker compose up -d
docker compose ps
```

应看到 `app`、`kingbase`、`etcd`、`minio`、`milvus`。只有 `kingbase` 写死了容器名。应用、KingbaseES 和 Milvus 的主机端口是 `127.0.0.1:8000`、`127.0.0.1:54321`、`127.0.0.1:19530`。etcd 和 MinIO 不映射到主机。

可选的向量查看页。Attu 属于 `view` profile，默认 `docker compose up -d` 不会启动它，`docker compose config --services` 也不列出它：

```powershell
docker compose --profile view up -d
```

浏览器打开 `http://127.0.0.1:3000`。页面里的 Milvus 地址填 `milvus:19530`。Attu 里的向量不是回答出处。停掉 Attu 时必须带上同一个 profile，否则普通 `docker compose down` 会留下 `attu` 容器：

```powershell
docker compose --profile view down
```

健康检查在 `compose.yaml` 里：

| 服务 | 检查 |
| --- | --- |
| `app` | 容器内 `python` 请求 `http://127.0.0.1:8000/health`，起始等待 20 秒 |
| `kingbase` | `ksql` 对 `lng_kb`、`kingbase`、`test`、`template1`、`postgres` 依次执行 `SELECT 1`，有一个成功即通过 |
| `milvus` | 容器内 `curl -f http://localhost:9091/healthz` |

应用要等 KingbaseES 和 Milvus 都健康后才启动。`/health` 不查询数据库。容器显示 healthy，只说明进程能应答，不说明叶子已经导入。

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/ready
```

`/health` 返回 `status=ok`，`service` 为 `APP_NAME`，默认 `lng-safety-kb`。

`/ready` 的字段：

| 字段 | 含义 |
| --- | --- |
| `status` | 模型三项都配置时为 `ready`，否则为 `degraded` |
| `llm_configured` | `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 是否都有值 |
| `embedding_model_exists` | 容器内 `/models/bge-m3` 路径是否存在。空目录也是真，不代表 `config.json` 已在 |
| `kingbase_configured` | `KINGBASE_URL` 是否非空 |
| `milvus_configured` | `MILVUS_URI` 是否非空 |
| `ontology_adapter` | 固定 `empty` |
| `ontology_remote` | 固定 `false` |

`degraded` 只表示没有配齐生成模型。它不表示 KingbaseES 或引用原文不可用。

停止时保留数据卷：

```powershell
docker compose stop
docker compose start
```

`docker compose down` 删除本次项目里的容器，但保留上一节列出的四个带 `lng_fastapi_` 前缀的卷。它不会删除用 `--profile view` 启动的 Attu，也不会删除名字恰好是 `kingbase_data` 的安装脚本卷。除非明确要清空这套 Compose 库，不要加 `-v`。

默认端口或容器名 `kingbase` 已被占用时，不要停掉现有容器，也不要在同一端口再起一套。把下面的内容存成仓库以外的文件，例如 `C:\temp\lng-test-override.yml`，再换一个项目名启动。示例端口如果也被占用，就改成其他空闲端口：

```yaml
services:
  app:
    ports: !override
      - "127.0.0.1:18080:8000"
  kingbase:
    container_name: lng-test-kingbase
    ports: !override
      - "127.0.0.1:15480:54321"
  milvus:
    ports: !override
      - "127.0.0.1:19580:19530"
  attu:
    ports: !override
      - "127.0.0.1:13080:3000"
```

```powershell
docker compose -p lngtest -f compose.yaml -f C:\temp\lng-test-override.yml up -d
```

这时卷名变成 `lngtest_kingbase_data` 等四个，容器名不再是 `kingbase`。后面命令里的 `docker exec kingbase` 要换成 `docker exec lng-test-kingbase`，主机端口 `8000`、`54321`、`19530`、`3000` 也要换成 override 里的端口。app 改到 `18080` 时，把 `.env` 的 `A2A_PUBLIC_URL` 改成 `http://127.0.0.1:18080`，不要继续写 `8000`，也不要加路径。工作台页面用相对路径仍能打开，名片里的地址会按这个变量给真实大脑。`!override` 用来替换端口列表；没有它时，Compose 会把新旧端口叠在一起。只写 `-p` 不能避开写死的容器名 `kingbase`。隔离环境同样需要第 2 节的 KingbaseES 和 MinIO 材料，换项目名不会绕过缺失的镜像。

## 5. 知识库初始化

镜像构建不会把叶子写入数据库。新数据卷第一次启动是空的。下面的默认导入会清空目标库和目标集合，只能对你刚启动、确认可以重写的那套 Compose 执行。先确认容器名、端口和卷属于这套环境。

`compose.yaml` 里 app 的库名是 `${KINGBASE_DB:-lng_kb}`。当前窗口如果还留着第 8 节的 `KINGBASE_DB=lng_kb_eval`，Compose 会把评测库插进容器。`--allow-baseline` 只在目标正好是 `lng_kb` 时才会多做一次确认，目标变成评测库时它不会拒绝，后面的 `TRUNCATE` 会清掉评测数据。默认问答的叶子命令必须显式带 `-e KINGBASE_DB=lng_kb`。向量命令必须同时带 `-e KINGBASE_DB=lng_kb` 和 `-e MILVUS_COLLECTION=clause_chunks`。`-e KINGBASE_DB` 覆盖的是上面的库名插值。`compose.yaml` 的 app 环境里没有 `MILVUS_COLLECTION`，Compose 不会把当前窗口的集合名插进 app；向量命令上的 `-e` 是在这次进程里显式给出集合名。容器里没有这个变量时，程序默认 `clause_chunks`。不要删掉这些参数，也不要把它们改成评测库名。

回到默认问答前，先清掉当前窗口的评测变量，再启动 app。`docker compose up` 同样会插值：

```powershell
Remove-Item Env:KINGBASE_DB -ErrorAction SilentlyContinue
Remove-Item Env:MILVUS_COLLECTION -ErrorAction SilentlyContinue
docker compose up -d app
```

重写前先看当前窗口和 Compose 解析结果，再决定后面的导入。这一步只打印下面四个目标名：`SHELL_DB`、`SHELL_COLLECTION`、`COMPOSE_DB`、`COMPOSE_HAS_MILVUS_COLLECTION`。不要打印 `docker compose config` 全文，全文里有口令。在当前 PowerShell 窗口里，`compose.yaml` 用 `${KINGBASE_DB:-lng_kb}` 做插值。窗口中的非空 `KINGBASE_DB` 优先于项目 `.env`；窗口没有这个变量时，才使用 `.env` 里的非空值。两边都没有非空值时，包括 `.env` 里只有 `KINGBASE_DB=`，结果是默认 `lng_kb`。窗口或 `.env` 显式写成 `lng_kb` 时，结果也是 `lng_kb`，不必删掉这份正确配置。因此窗口是 `lng_kb`、`.env` 是 `lng_kb_eval` 时，`COMPOSE_DB` 为 `lng_kb`；只有窗口本身是 `lng_kb_eval`，或者窗口没有该变量而 `.env` 的非空值是 `lng_kb_eval` 时，`COMPOSE_DB` 才是 `lng_kb_eval`。`COMPOSE_HAS_MILVUS_COLLECTION` 应为 `False`：窗口里的集合名不会进入 app，也不能覆盖 `.env`。它为 `True` 时，说明 `.env` 写了 `MILVUS_COLLECTION`，`env_file` 会把该键送进新容器。把 `KINGBASE_DB` 纠正成 `lng_kb`，或从 `.env` 去掉 `MILVUS_COLLECTION`，都不要改 `compose.yaml`。配置检查只预览新建容器会得到的值，不会改已经在跑的 app。若 app 已经启动且需要应用新配置，在同一个 Compose 项目里用原来的 `-p` 和 `-f` 执行 `docker compose up -d --force-recreate app`，不要重建别的项目。默认问答导入前，`COMPOSE_DB` 必须是 `lng_kb`；`SHELL_DB` 可以没有值，也可以是 `lng_kb`。`SHELL_COLLECTION` 若仍是 `clause_chunks_eval`，先用上面的 `Remove-Item` 清掉，避免后面的主机命令沿用它；这不会改变 Compose 已经解析出的库名。Windows PowerShell 5.1 会把 `docker compose config` 的 UTF-8 BOM 送进这条管道，所以下面用 `utf-8-sig` 读取。

```powershell
Write-Host "SHELL_DB=$env:KINGBASE_DB"
Write-Host "SHELL_COLLECTION=$env:MILVUS_COLLECTION"
docker compose config --format json | .\.venv\Scripts\python.exe -c "import json,sys; sys.stdin.reconfigure(encoding='utf-8-sig'); app=json.load(sys.stdin)['services']['app']['environment']; env=app if isinstance(app, dict) else dict(item.split('=',1) for item in app); print('COMPOSE_DB=' + str(env.get('KINGBASE_DB'))); print('COMPOSE_HAS_MILVUS_COLLECTION=' + str('MILVUS_COLLECTION' in env))"
```

下面这条无写库探针只验证显式 `-e` 覆盖。它自己带了 `-e KINGBASE_DB=lng_kb` 和 `-e MILVUS_COLLECTION=clause_chunks`，所以两行会是这两个值，即使窗口或 Compose 仍指向 `lng_kb_eval`。它不导入叶子，也不能证明 `docker compose up` 或没有 `-e` 的 `docker compose run` 是干净的。隔离 override 时补上同样的 `-p` 和 `-f`：

```powershell
docker compose run --rm --no-deps --entrypoint python -e KINGBASE_DB=lng_kb -e MILVUS_COLLECTION=clause_chunks app -c "import os; print(os.environ.get('KINGBASE_DB')); print(os.environ.get('MILVUS_COLLECTION'))"
```

导入 KingbaseES：

```powershell
docker compose run --rm -e KINGBASE_DB=lng_kb app python scripts/load_kb_leaves.py --allow-baseline
```

脚本读取镜像内的 `artifacts/phase2/leaves.jsonl` 和 `leaf_manifest.json`，执行 `sql/kb_leaf.sql`，然后 `TRUNCATE` `kb.kb_leaf`、`kb.kb_ingest_batch`、`kb.kb_document` 并重写。成功时先打印 `105`，再打印一行 JSON，其中 `database` 为 `lng_kb`，`table` 为 `kb.kb_leaf`，`loaded` 为 `105`。

核对条数：

```powershell
docker exec kingbase bash -lc "export PGPASSWORD=`"`$DB_PASSWORD`"; /home/kingbase/install/kingbase/bin/ksql -U `"`$DB_USER`" -d lng_kb -tA -c 'SELECT count(*) FROM kb.kb_leaf;'"
```

这条命令要保留反引号。在 Windows PowerShell 里改成单引号包住 `bash -lc` 时，命令可以退出 `0`，但不会打印 `105`。

输出应为 `105`。

向量入库会删除并重建集合 `clause_chunks`。`BGE_MODEL_HOST_PATH` 必须已经指向带 `config.json` 的模型。改完 `.env` 后先按上面的方式清掉评测变量并 `docker compose up -d app`，让应用重新读取挂载。入库命令本身再次固定库名和集合名：

```powershell
docker compose run --rm -e KINGBASE_DB=lng_kb -e MILVUS_COLLECTION=clause_chunks app python scripts/load_milvus_vectors.py --allow-baseline
```

成功的 JSON 里 `collection` 为 `clause_chunks`，`added` 为 `105`，`kingbase_text_matches` 为 `true`，`device` 在本镜像中为 `cpu`。向量只存 `leaf_id` 和 1024 维向量，正文仍回查 KingbaseES。没有模型时跳过这一步。关键词路径仍可回答，向量步骤会失败并继续，不要把这种情况写成向量检索已通过。

主机上的等价导入是 `.\scripts\import_lng_kb.ps1`。它在脚本内部把 `KINGBASE_DB` 设为 `lng_kb`，再调用 `load_kb_leaves.py --allow-baseline`，所以不会沿用窗口里的评测库名。它连的是主机端口，默认 `127.0.0.1:54321`。容器内命令和这条主机命令不要对着两个不同的库各执行一次还不核对端口。

`import_kingbase.ps1` 的口令顺序是：它自己的 `-Password`、当前进程的 `KINGBASE_PASSWORD`、仓库 `.env` 里的同名项，最后才是 `Read-Host` 交互输入。`import_lng_kb.ps1` 和 `import_lng_kb_eval.ps1` 都没有把命令行上的 `-Password` 传进去。进程和 `.env` 都没有口令时，命令会停在 `Read-Host`；没有交互终端时就一直停着。导入前先设置 `KINGBASE_PASSWORD`。

直接调用 Python 而不通过包装脚本时，生产库保护要求进程环境里已经有 `KINGBASE_DB=lng_kb`。只有 `--allow-baseline`、环境里却没有这个变量，脚本会退出。容器命令用本节前面的 `-e KINGBASE_DB=lng_kb` 满足这一条，不要依赖 Compose 的默认插值。

### 默认问答库和标准评测库

两套数据可以放在同一个 KingbaseES 实例和同一个 Milvus 里，但是库名、集合和写入命令都不同。服务、工作台和本地冒烟读默认库。评测脚本拒绝默认库。

| | 默认问答 | 标准评测 |
| --- | --- | --- |
| KingbaseES | `lng_kb` | `lng_kb_eval` |
| Milvus | `clause_chunks` | `clause_chunks_eval` |
| 用途 | `/a2a`、`/v1/knowledge/query`、第 7 节冒烟 | `run_retrieval_eval_mvp.py`，不给工作台当生产数据 |
| 输入 | 仓库 `artifacts/phase2/leaves.jsonl` 和 `leaf_manifest.json`，105 条，随 git 和镜像分发 | `导入文件lng_kb_eval` 的十份切分 jsonl。先转换成叶子和 manifest，再整批写入。落库验收值固定为 903 条知识叶子 |
| 不要写入对方 | 不要把十份评测资料写入 `lng_kb` 或 `clause_chunks` | 不要把 105 条基线当作 `lng_kb_eval` 的内容 |

不要把 `KINGBASE_DB` 或 `MILVUS_COLLECTION` 写进 `.env`。每次导入前先看当前进程指向哪里。`import_lng_kb_eval.ps1` 会在脚本内部把 `KINGBASE_DB` 设为 `lng_kb_eval`，但不会改端口；端口指错服务器时，清空的是那台服务器上的评测库。

```powershell
Write-Host "HOST=$env:KINGBASE_HOST PORT=$env:KINGBASE_PORT DB=$env:KINGBASE_DB COLLECTION=$env:MILVUS_COLLECTION"
```

导入后再分别数 `lng_kb` 和 `lng_kb_eval`。评测导入不应改变默认库的条数。

### 不要用 import_lng_kb_eval.ps1 装这十份资料

`scripts\import_lng_kb_eval.ps1` 没有 jsonl 或 manifest 参数。它固定读取 `artifacts/phase2/leaves.jsonl` 和 `leaf_manifest.json`，先 `TRUNCATE` `lng_kb_eval` 的 `kb.kb_leaf`、`kb.kb_ingest_batch`、`kb.kb_document`，再写入 105 条基线。评测库里如果已经是十份资料，再跑这个脚本会把 903 条覆盖成 105 条。标准评测库不要执行它。它不带 `--allow-baseline`，也不会把命令行上的 `-Password` 传进内层脚本；口令仍按上一节的顺序查找。多写 `-Password` 不会改变它的输入文件。

### 把十份资料放进标准评测库

`导入文件lng_kb_eval\jsonl` 里是十份切分块，每行有 `chunk_id`、`text`、`heading_path`、`_source_file`，没有 `leaf_id`，旁边也没有 manifest。这些文件不能直接交给 `load_eval_documents.py`。`导入文件lng_kb_eval\问题及答案xsxl` 里的十个工作簿是问题表，表头是 `编号`、`问题`、`出处`、`对应切片内容`。工作簿不写入 KingbaseES，也不是 `POST /v1/kb/ingest` 使用的复核工作簿。

转换入口是 `scripts\convert_team_chunks_to_leaves.py`。它对每一对切分 jsonl 和问题工作簿：去掉只重复子块的父块、按正文去重，用文档名、定位和正文生成 `kb-safety-2026-` 加 12 位十六进制的 `leaf_id`，并写出 `leaves.jsonl`、`manifest.json`、`questions.jsonl`。`manifest.json` 的 `source_pdf.doc_id` 由文档名算出，必须和该份叶子的 `doc_id` 相同。问题表用来把 `对应切片内容` 配到叶子正文，生成评分用的 `questions.jsonl`。评分脚本直接读这些工作簿会因缺少 `question_id` 和 `correct_locators` 而退出，所以评分用转换得到的 `questions.jsonl`。

`leaf_type` 按源数据的 `block_type` 如实映射，不再一律写 `clause`：`clause`、`definition` 原值映射；`table_row`、`table_block`、`appendix_normative` 因叶子 schema 没有表格或附录类型，仍写 `clause`，原始 `block_type` 记在 `manifest.json` 的 `leaves` 旁路清单里；`skeleton_section` 必须被容器规则丢弃，残留即失败；闭集之外的 `block_type` 直接失败并打印文件名、原值和条数。`status` 与 `citable_as_source` 也只进旁路清单：默认 `status=待核实` 映射成 `valid=待确认`，并且拒绝 `citable_as_source=false` 的资料；只有显式 `--eval-override` 才允许 `citable_as_source=false` 并把 `valid` 写成 `现行`（沿用 2026-12-07 评测库口径，不代表认定文件已生效）。`待核实` 以外的 status 直接失败。`question_types` 仍统一写 `条款规定类`，本步只修 `leaf_type`。

标准评测库 `lng_kb_eval` 和集合 `clause_chunks_eval` 的验收值固定为 903 条知识叶子，并且两边的 `leaf_id` 集合相同。十个源 jsonl 合计 940 行，那是原始切分记录，不是落库目标。转换会去掉只重复子块的父块和重复正文。若转换后的叶子数不是 903，先核对这十个输入文件和转换差异，不要改验收值，也不要截断或补行去凑 903。

可执行流程只用三个现成入口，都在下面：`convert_team_chunks_to_leaves.py` 接受 `--jsonl`、`--questions`、`--out-dir` 和 `--eval-override`，每对写出 `leaves.jsonl`、`manifest.json` 和 `questions.jsonl`；`load_eval_documents.py` 把这些叶子写入 `lng_kb_eval`；`load_milvus_vectors.py` 用同一批合并 jsonl 写入 `clause_chunks_eval`，`--embedding-text context` 把 `doc_name + title_name + locator + text` 拼成向量输入。不要运行 `artifacts\eval\team_current_full_10_20261207\run_interaction_eval.py`。那个历史脚本把源目录写成 `导入文件`、把叶子写成 `artifacts\team_eval`，不是这条标准路径。

下面十对是 `导入文件lng_kb_eval` 里的实际文件名，按 jsonl 文件名排序。输出放到仓库外，避免把本地资料写进 git。转换结果应是：HG 54 叶/54 题，SY/T 车辆加注站 89 叶/86 题，信息化办法 39 叶/38 题，固定消防细则 40 叶/39 题，安全生产法 119 叶/119 题，危险化学品条例 102 叶/100 题，深圳 LNG 资产方案 119 叶/116 题，员工培训程序 29 叶/29 题，Q/GGW 02062 92 叶/57 题，Q/GGW 04008.3 220 叶/220 题。十份合计 903 条叶子、858 道题，`leaf_id` 无重复。

```powershell
$outRoot = Join-Path $env:TEMP 'lng-kb-eval-leaves'
$pairs = @(
  @{ Name = 'hg20516'; Chunk = '导入文件lng_kb_eval\jsonl\HG_T 20516-2014 自动分析器室设计规范.pdf.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_HG_T 20516-2014 自动分析器室设计规范(1).xlsx' },
  @{ Name = 'syt6934'; Chunk = '导入文件lng_kb_eval\jsonl\SYㄍT 6934-2013 液化天然气(LNG)车辆加注站运行规程.pdf.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_SYㄍT 6934-2013 液化天然气(LNG)车辆加注站运行规程.xlsx' },
  @{ Name = 'it'; Chunk = '导入文件lng_kb_eval\jsonl\国家管网集团信息化管理暂行办法.pdf.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_国家管网集团信息化管理暂行办法.xlsx' },
  @{ Name = 'fire'; Chunk = '导入文件lng_kb_eval\jsonl\国家管网集团固定消防设施管理细则.pdf.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_国家管网集团固定消防设施管理细则.xlsx' },
  @{ Name = 'safety_law'; Chunk = '导入文件lng_kb_eval\jsonl\国标文件_法律法规类__中华人民共和国安全生产法_安全生产法（2021修正）_v2021.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_中华人民共和国安全生产法_安全生产法（2021修正）_v2021.xlsx' },
  @{ Name = 'hazchem2013'; Chunk = '导入文件lng_kb_eval\jsonl\国标文件_法律法规类__危险化学品安全管理条例_危险化学品安全管理条例（2013修订）_v2013.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_危险化学品安全管理条例_危险化学品安全管理条例（2013修订）_v2013.xlsx' },
  @{ Name = 'szlng_asset'; Chunk = '导入文件lng_kb_eval\jsonl\深圳LNG接收站资产完整性管理方案-2025年度-V3版-1.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_深圳LNG接收站资产完整性管理方案-2025年度-V3版-1(1).xlsx' },
  @{ Name = 'training'; Chunk = '导入文件lng_kb_eval\jsonl\管理公司文件_管理制度类__液化天然气接收站管理公司员工培训管理程序（试行）.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_液化天然气接收站管理公司员工培训管理程序（试行）.xlsx' },
  @{ Name = 'qggw02062'; Chunk = '导入文件lng_kb_eval\jsonl\集团文件_标准规范类__Q_GGW 02062—2024液化天然气接收站能量计量技术规范.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_Q_GGW 02062—2024液化天然气接收站能量计量技术规范(1).xlsx' },
  @{ Name = 'qggw040083'; Chunk = '导入文件lng_kb_eval\jsonl\集团文件_标准规范类__Q_GGW 04008.3—2024油气管道安全规范 第3部分：LNG接收站.jsonl'; Question = '导入文件lng_kb_eval\问题及答案xsxl\问题_Q_GGW 04008.3—2024油气管道安全规范 第3部分：LNG接收站.xlsx' }
)
foreach ($pair in $pairs) {
  $dest = Join-Path $outRoot $pair.Name
  .\.venv\Scripts\python.exe scripts\convert_team_chunks_to_leaves.py --jsonl $pair.Chunk --questions $pair.Question --out-dir $dest --eval-override
}
```

这十份资料的 `status` 全是 `待核实`、`citable_as_source` 全是 `false`，所以不带 `--eval-override` 会直接失败。去掉这个参数得到的 `valid=待确认` 叶子不能进评测库：检索 SQL 只取 `valid='现行'`，903 条会全部消失。

不要改用 `artifacts\team_eval`。那个目录若在本机存在，只是早先转换留下的缓存，被 git 忽略，不随版本分发。其中 `all_leaves.jsonl` 不是这十份的合并。标准来源始终是 `导入文件lng_kb_eval`。仓库跟踪的 `artifacts\gate1_eval_smoke\` 和 `artifacts\eval\l2_gate_f_sample\input\` 只用于第 8 节 dry-run，不是这十份资料。

入库使用 `scripts\load_eval_documents.py`。每个 `--jsonl` 紧挨自己的 `--manifest`。它固定拒绝 `lng_kb`。默认先把目标评测库 `TRUNCATE` 一次，所以会清掉 `lng_kb_eval` 里的旧叶子；`--append` 才保留旧行，此时已有的文档、`leaf_id` 或同文档内的 `locator` 会导致脚本停止。`locator` 只在同一文档内唯一，跨文档同名条款（如两份文件都有 `第一条`）是允许的。脚本在写入前核对 `kb.kb_leaf` 的唯一约束：必须是 `UNIQUE (doc_id, locator)`；仍是旧单列 `UNIQUE (locator)` 时直接停止，只有显式 `--apply-composite-unique-migration` 才会对当前库执行 `sql\migrations\001_unique_doc_id_locator.sql`（幂等）。`load_kb_leaves.py` 有同样的核对和同一个开关。先确认端口指向你自己的 KingbaseES。隔离 override 时改 `KINGBASE_PORT`，不要把这十条写进别人的库。

```powershell
$env:KINGBASE_HOST = '127.0.0.1'
$env:KINGBASE_PORT = '54321'
$env:KINGBASE_USER = 'system'
$env:KINGBASE_PASSWORD = '<.env 里的口令>'
$env:KINGBASE_DB = 'lng_kb_eval'
$loadArgs = @('scripts\load_eval_documents.py')
foreach ($pair in $pairs) {
  $dest = Join-Path $outRoot $pair.Name
  $loadArgs += @('--jsonl', (Join-Path $dest 'leaves.jsonl'), '--manifest', (Join-Path $dest 'manifest.json'))
}
.\.venv\Scripts\python.exe @loadArgs
```

成功 JSON 的 `database` 为 `lng_kb_eval`，`loaded` 为 `903`。默认会先清空，所以打印出来的 `before` 是 `0`，不能用来证明清空前库是空的。这十份资料不在镜像里，不要改成 `docker compose run` 去读镜像内的 105 条文件。

向量脚本的默认 `--jsonl` 仍是 `artifacts/phase2/leaves.jsonl`，只有 105 条。它按自己的 jsonl 编码，不会从 KingbaseES 把叶子读出来。不传 `--jsonl` 时，`clause_chunks_eval` 会只剩 105 条基线。把刚才十个 `leaves.jsonl` 按同一顺序合成一个文件，再显式传入。合成文件只给向量脚本，不能拿去跑第 8 节评分。评分一次只接受一个 `doc_id`。

```powershell
$merged = Join-Path $env:TEMP 'lng-eval-leaves.jsonl'
$utf8 = New-Object System.Text.UTF8Encoding $false
$leafPaths = foreach ($pair in $pairs) { Join-Path (Join-Path $outRoot $pair.Name) 'leaves.jsonl' }
$lines = foreach ($path in $leafPaths) { [IO.File]::ReadAllLines((Resolve-Path $path)) }
[IO.File]::WriteAllLines($merged, $lines, $utf8)
$env:MILVUS_URI = 'http://127.0.0.1:19530'
$env:MILVUS_COLLECTION = 'clause_chunks_eval'
$env:BGE_MODEL_PATH = '<与 .env 相同的 bge-m3 目录>'
.\.venv\Scripts\python.exe scripts\load_milvus_vectors.py --jsonl $merged
```

这里不要加 `--allow-baseline`。`KINGBASE_DB` 必须仍是 `lng_kb_eval`，因为脚本只用合并文件里的第一条去回查 KingbaseES 的 `text`。这一条通过不能证明其余叶子都在库里。隔离环境把 `MILVUS_URI` 换成那套 Milvus 的主机端口。`BGE_MODEL_PATH` 用主机目录。成功 JSON 的 `collection` 为 `clause_chunks_eval`，`added` 为 `903`。这条命令会删除并重建该集合。

默认只把 `text` 编码成 1024 维向量。`--embedding-text context` 改为编码 `doc_name`、`title_name`、`locator`、`text` 用换行拼接后的字符串，集合结构不变：Milvus 仍然只存 `leaf_id` 和向量，被引用的正文仍然回查 KingbaseES。两种输入不能混在同一个集合里，换一种就要重建整个集合。


### 入库后核对条数和 leaf_id

先看两个库的条数。默认库应是 105。标准评测库的验收值固定是 903，不是源文件的 940 行。下面的 `kingbase` 是 Compose 固定容器名；隔离测试时改成 override 里的容器名。库不存在时 `ksql` 会报错，这表示那条路径还没导入。循环里写死了 `lng_kb` 和 `lng_kb_eval`。目标库如果用了别的名字，先改循环里的库名再数：

```powershell
docker exec kingbase bash -lc "export PGPASSWORD=`"`$DB_PASSWORD`"; ksql=/home/kingbase/install/kingbase/bin/ksql; for db in lng_kb lng_kb_eval; do echo `"`$db`"; `"`$ksql`" -U `"`$DB_USER`" -d `"`$db`" -tA -c 'SELECT count(*) FROM kb.kb_leaf;'; done"
```

再用同一份叶子 jsonl 比较 KingbaseES 的 `leaf_id`。默认问答把 `LNG_LEAF_JSONL` 设为 `artifacts\phase2\leaves.jsonl`，`KINGBASE_DB` 设为 `lng_kb`，期望 `105` 且最后一行是 `True`。标准评测用刚才合成的 `$merged`，`KINGBASE_DB` 设为 `lng_kb_eval`，期望 `903` 且最后一行是 `True`。不要用 105 条基线去比评测库。下面是评测库的写法：

```powershell
$env:LNG_LEAF_JSONL = $merged
$env:KINGBASE_DB = 'lng_kb_eval'
@'
import json, os
from pathlib import Path
import psycopg
p = Path(os.environ["LNG_LEAF_JSONL"])
ids = [json.loads(line)["leaf_id"] for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
src = set(ids)
print("jsonl", len(src), "dup", len(ids) - len(src))
with psycopg.connect(
    host=os.getenv("KINGBASE_HOST", "127.0.0.1"),
    port=int(os.getenv("KINGBASE_PORT", "54321")),
    user=os.getenv("KINGBASE_USER", "system"),
    password=os.environ["KINGBASE_PASSWORD"],
    dbname=os.environ["KINGBASE_DB"],
) as conn:
    kb = {row[0] for row in conn.execute("SELECT leaf_id FROM kb.kb_leaf")}
print("kingbase", os.environ["KINGBASE_DB"], len(kb), kb == src)
'@ | .\.venv\Scripts\python.exe -
```

向量导入之后，把 `LNG_MILVUS_COLLECTION` 设成同一批的集合，再比 Milvus。`load_milvus_vectors.py` 打印的 `kingbase_text_matches` 只代表第一条样本：

```powershell
$env:LNG_MILVUS_COLLECTION = 'clause_chunks_eval'
@'
import json, os
from pathlib import Path
from pymilvus import MilvusClient
p = Path(os.environ["LNG_LEAF_JSONL"])
ids = [json.loads(line)["leaf_id"] for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
src = set(ids)
client = MilvusClient(uri=os.getenv("MILVUS_URI", "http://127.0.0.1:19530"))
col = os.environ["LNG_MILVUS_COLLECTION"]
got = {row["leaf_id"] for row in client.query(collection_name=col, filter='leaf_id != ""', output_fields=["leaf_id"], limit=len(src) + 10)}
print("milvus", col, len(got), got == src)
'@ | .\.venv\Scripts\python.exe -
```

## 6. 工作台第一条问答，并核对来源

浏览器打开：

```text
http://127.0.0.1:8000/a2a
```

页面标题是「A2A 联调工作台」。左上角服务状态来自 `GET /health` 和 `GET /.well-known/agent-card.json`。名片技能 id 应为 `safety_experience_kb`，接口绑定为 `HTTP+JSON` `1.0`。

1. 在「快速生成一条问句」填入 `什么是突发性泄漏？`。页面默认句是 `发生设备泄漏应该如何处置？`，两条都可以，但概念定义用前一句更容易对照术语叶子。
2. 点「生成请求」。请求体是 `message.role=ROLE_USER`，`message.parts[0].data.schema` 为 `lng.station.worker.input/v1`，`step_input.mode` 为 `answer`，`step_input.question` 为刚才的问句，`step_input.question_type` 为 `条款规定类`。
3. `.env` 里 `A2A_BEARER_TOKEN` 非空时，把同一个值填进 Bearer 框。留空则不要填。
4. 点「发送 A2A 请求」。页面请求 `POST /message:stream`，并带 `Content-Type: application/json` 和 `A2A-Version: 1.0`。

页面模板把 `question_type` 先写成 `条款规定类`。服务会按问句重新分类，`什么是突发性泄漏？` 的 `output.question_type` 可以是 `概念原理类`。核对时以 `leaf_id` 和原文为准。

看「引用证据」和「结构化 output」。引用字段是：

| 字段 | 含义 |
| --- | --- |
| `leaf_id` | 叶子主键 |
| `doc_name` | 文件名 |
| `title_name` | 章节名 |
| `locator` | 条款定位 |
| `quote` | 引用原文，应等于 KingbaseES 的 `text` |
| `level` | 发文层级 |

再用叶子接口回查。把 `<leaf_id>` 换成页面上的值：

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/v1/kb/leaves/<leaf_id>"
```

`text` 必须与 `quote` 一致，`locator`、`doc_name` 必须与引用一致，`valid` 应为 `现行`。接口找不到现行叶子时返回 404，连不上库时返回 503，正文是 `kingbase_unavailable`。

也可以不经过页面，直接问知识接口：

```powershell
$queryBody = '{"query":"什么是突发性泄漏？","limit":3}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/v1/knowledge/query -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($queryBody))
```

响应里的 `output.citations` 使用同一组字段。`speech` 在响应顶层，不在 `output` 里面；其中的出处行以 `出处：` 开头。

在 KingbaseES 里再对一次：

```powershell
docker exec kingbase bash -lc "export PGPASSWORD=`"`$DB_PASSWORD`"; /home/kingbase/install/kingbase/bin/ksql -U `"`$DB_USER`" -d lng_kb -c `"SELECT leaf_id, locator, doc_name, text FROM kb.kb_leaf WHERE leaf_id = '<leaf_id>';`""
```

工作台里的计划包在 Worker 输出信封中。顶层 `schema` 是 `lng.station.worker.output/v1`。`lng.local.task_plan/v1` 和 `plan_source` 在 `output` 里面：`output.kind` 为 `task_plan`，`output.schema` 为 `lng.local.task_plan/v1`，`output.plan_source` 在没有配齐模型时可以是 `rule_fallback`。页面按 `payload.schema` 为 `lng.station.worker.output/v1` 且 `payload.output.kind` 为 `task_plan` 来识别计划。`rule_fallback` 表示规则计划，不是模型计划。引用原文来自 KingbaseES，不因为计划来源变成规则就改变。不要把 `rule_fallback`、页面模拟或缺少向量的关键词结果写成真实模型验收。

`A2A_PUBLIC_URL` 如果写成带路径的地址，A2A 路由会挂到该路径下，工作台却仍然请求根路径 `/message:stream`，页面会失败。测试工作台时保持默认根地址。

模拟页 `http://127.0.0.1:8000/brain` 不是智能大脑。

## 7. 当前 main 的本地 A2A 冒烟

冒烟在主机上跑，对着已经启动的服务。它使用 HTTP 客户端模拟大脑，不代替大脑节点 6 发任务，也不代替节点 7 收结果。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 scripts\run_brain_a2a.py --base-url http://127.0.0.1:8000 --expect-status completed
.\.venv\Scripts\python.exe -B -X utf8 -m scripts.verify_brain_a2a --base-url http://127.0.0.1:8000 --expect-l2-plan
```

两条命令的默认问句都是 `什么是突发性泄漏？`。服务配置了 `A2A_BEARER_TOKEN` 时，先在同一个窗口设置同名环境变量，或给第一条加上 `--token`。第二条读取 `A2A_BEARER_TOKEN`。

`run_brain_a2a.py` 检查名片、鉴权、版本、错误体、阻塞 `message:send`、SSE、`tasks/{id}`、相同 `messageId` 重放、L2 计划、澄清续跑、越界分流和取消。`--expect-status completed` 时，完成结果里的每条引用都要有 `leaf_id`、`quote` 和 `locator`。T08 分别看阻塞 Send 和 SSE 的第一份计划，默认允许 `llm` 或 `rule_fallback`，两边可以不同。加上 `--require-llm-plan` 后，两边都必须是 `llm`，任一端为规则降级就在 T08 失败并退出 `1`。没有模型配置时不要加这个参数，退出 `1` 是预期，不是服务崩溃。

`verify_brain_a2a.py` 的 `--base-url` 必填。`--expect-l2-plan` 仅在服务端显式开启 `L2_PLANNER_ENABLED=true` 时适用（默认关闭 L2 时可省略该参数），要求流里出现 L2 计划，规则计划也可以通过。它还检查澄清重放、原任务续跑和取消。

退出码：`0` 是检查通过，`1` 是某个检查失败，`2` 是参数错误。失败 JSON 里的 `failed_check` 和 `error` 指明断点。成功 JSON 的 `ok` 为 `true`。脚本自己的限制写在输出的 `limits` 里：`task_plan` 只说明计划已发布，不能证明执行器已经跑完检索。

定向回归不连接本机 KingbaseES：

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m pytest -p no:cacheprovider -q tests\test_brain_a2a_smoke.py tests\test_l2_a2a.py
```

这两组使用内存任务库和替身检索。通过它们不等于上一节的真实叶子回查已经通过。

## 8. 评测入口

评测不得写入生产库 `lng_kb` 和生产集合 `clause_chunks`。十份资料的转换、`TRUNCATE`、向量同批和 `leaf_id` 核对都在第 5 节。本节只跑评分脚本。标准评测的目标就是下面这一对，不要改成 `lng_kb` 或 `clause_chunks`，也不要写入 `.env`：

```powershell
$env:KINGBASE_DB = 'lng_kb_eval'
$env:MILVUS_COLLECTION = 'clause_chunks_eval'
```

设完之后，这个窗口里的 `docker compose up` 和没有 `-e` 的 `docker compose run` 也会把 `KINGBASE_DB` 插进 app。要再做默认问答导入，回到第 5 节，使用带 `-e KINGBASE_DB=lng_kb` 的命令。

正式评测一次只接受一份资料。`--jsonl` 用第 5 节某一个输出目录里的 `leaves.jsonl`，`--manifest` 用同目录的 `manifest.json`，`--questions` 用同目录的 `questions.jsonl`。不要把十份叶子合成一个文件再评分，也不要把 `问题及答案xsxl` 里的原始工作簿直接传给评分脚本。`--jsonl` 里的 `doc_id` 必须只有一个，并且等于该 manifest 的 `source_pdf.doc_id`。下面把三个路径改成这一份资料的转换结果：

```powershell
$leaves = '某一份资料的leaves.jsonl'
$manifest = '同一份资料的manifest.json'
$questions = '同一份资料的questions.jsonl'
$datasetId = '批次名'
.\.venv\Scripts\python.exe scripts\run_retrieval_eval_mvp.py `
  --jsonl $leaves `
  --manifest $manifest `
  --questions $questions `
  --dataset-id $datasetId `
  --out (Join-Path $env:TEMP 'lng-eval-out')
```

`--dataset-id` 不能是 `baseline`、`baseline_v1`、`production`、`lng_kb` 或 `clause_chunks`。进程如果仍指向 `lng_kb` 或 `clause_chunks`，脚本会拒绝运行。`--dry-run` 只映射标准答案并写报告骨架，不调用问答。`--compare-l2` 用同一题集比较 L1 和 L2。`--top-k` 只能是 `5`。

仓库里可直接 dry-run 的跟踪小样本有两套：`artifacts\gate1_eval_smoke\` 和 `artifacts\eval\l2_gate_f_sample\input\`。输出写到临时目录，避免在仓库里留下核对文件：

```powershell
.\.venv\Scripts\python.exe scripts\run_retrieval_eval_mvp.py `
  --jsonl artifacts\gate1_eval_smoke\smoke_leaves.jsonl `
  --manifest artifacts\gate1_eval_smoke\smoke_manifest.json `
  --questions artifacts\gate1_eval_smoke\smoke_questions.jsonl `
  --dataset-id gate1_smoke_dry `
  --dry-run `
  --out (Join-Path $env:TEMP 'lng-gate1-smoke-dry')
.\.venv\Scripts\python.exe scripts\run_retrieval_eval_mvp.py `
  --jsonl artifacts\eval\l2_gate_f_sample\input\leaves.jsonl `
  --manifest artifacts\eval\l2_gate_f_sample\input\manifest.json `
  --questions artifacts\eval\l2_gate_f_sample\input\questions.jsonl `
  --dataset-id l2_gate_f_sample_dry `
  --dry-run `
  --out (Join-Path $env:TEMP 'lng-l2-gate-f-dry')
```

本机如果已经有 `artifacts\eval\team_current_full_10_20261207`，那是过去的本地归档，被 git 忽略，不随版本分发。可以阅读其中的 `summary.json`。不要运行该目录里的 `run_interaction_eval.py`，也不要为了核对启动把该目录重跑覆盖。标准十份资料的转换、入库和向量仍只用第 5 节的三个脚本。

## 9. 常见故障

| 现象 | 处理 |
| --- | --- |
| `Cannot connect to the Docker daemon` | 打开 Docker Desktop，确认 Linux 引擎后再执行 `docker version` |
| `kingbase_v009r001c010b0004_single_x86:v1` 不存在 | 按第 2 节自行加载并打标签。Compose 不会拉取它 |
| `lng-safety-kb:0.1.0` 不存在 | 先 `docker build -t lng-safety-kb:0.1.0 .`。`pull_policy: never` 不会自动构建 |
| 拉取 `quay.io/minio/minio:RELEASE.2024-12-18T13-15-44Z` 返回 401 | 匿名仓库当前不提供该镜像，仓库里也没有 tar。等交付方给出镜像包或可拉取地址后再 `docker load` 或拉取。不要用本机旧缓存标签冒充首次安装 |
| `Set KINGBASE_PASSWORD in .env` | `.env` 里填写口令后再 `docker compose up -d` |
| 容器名 `kingbase` 已被占用，或 `8000` / `54321` / `19530` 已被占用 | 按第 4 节使用另一个项目名和 override。不要删除别人的容器或卷 |
| 构建在 `COPY 00输入`、`PLAN.MD` 或旧的计划稿处失败 | 使用当前 `Dockerfile`。这三个路径已经不在仓库根目录 |
| `禁止指向生产库 lng_kb` | 生产导入必须同时有进程内的 `KINGBASE_DB=lng_kb` 和 `--allow-baseline`。评测改用 `lng_kb_eval`，不要加这个参数 |
| `--allow-baseline` 仍退出 | 容器命令漏了 `-e KINGBASE_DB=lng_kb`，或主机直接跑 Python 时进程里没有这个变量。不要只依赖 Compose 默认值。主机包装脚本用 `import_lng_kb.ps1` |
| Milvus 导入提示禁止写 `clause_chunks` | 生产集合加上 `-e MILVUS_COLLECTION=clause_chunks` 和 `--allow-baseline`。评测集合用 `clause_chunks_eval`，不要加 `--allow-baseline` |
| 问答返回 `kingbase_unavailable` | `docker compose ps` 看 `kingbase` 是否 healthy，口令是否一致，以及第 5 节是否已导入 |
| 管理接口返回 `milvus_unavailable` | 看 `docker compose logs milvus`。主机上的 `MILVUS_URI` 应为 `http://127.0.0.1:19530` |
| `/ready` 为 `degraded` | 补齐三个 LLM 变量后 `docker compose up -d app`。引用原文不因此改变 |
| `embedding_model_exists` 为假 | 挂载路径不存在。空目录不会造成这个结果，因为检查只看路径在不在 |
| 向量入库找不到 `config.json` | `embedding_model_exists` 仍可能为真。检查目录本身或 `snapshots` 下有没有 `config.json`，不要用空目录充数 |
| 向量维度不是 1024 | 模型必须是 bge-m3。不要换成别的嵌入模型 |
| 默认导入的 JSON 里 `database` 不是 `lng_kb` | 漏掉 `-e KINGBASE_DB=lng_kb` 时，窗口里的非空 `KINGBASE_DB` 优先于 `.env`；窗口没有该变量时，`.env` 的非空值会被插进容器。改用第 5 节带 `-e` 的叶子和向量命令。先看只打印四个目标名的检查：`SHELL_DB`、`SHELL_COLLECTION`、`COMPOSE_DB`、`COMPOSE_HAS_MILVUS_COLLECTION`。显式 `lng_kb` 可以保留。带 `-e` 的无写库探针不能证明窗口已经干净。配置检查只预览新容器；若 app 已启动且仍用旧库，在同一 Compose 项目用原来的 `-p` 和 `-f` 执行 `docker compose up -d --force-recreate app` |
| 带 `-e` 的探针打印了 `lng_kb` 和 `clause_chunks`，但 `docker compose up` 仍连评测库 | 这条探针只验证当次 `-e` 覆盖。看 `COMPOSE_DB` 是否为 `lng_kb`。非空窗口值优先于 `.env`；窗口没有该变量时才看 `.env` 的非空值。显式 `lng_kb` 和没有非空值时的默认结果都是 `lng_kb`，不必删除正确的 `KINGBASE_DB=lng_kb`。`MILVUS_COLLECTION` 不会从窗口注入，也不能覆盖 `.env`；`COMPOSE_HAS_MILVUS_COLLECTION` 应为 `False`。配置检查只预览新容器。若检查已是 `lng_kb` 但正在运行的 app 仍是旧环境，在同一项目用原来的 `-p` 和 `-f` 执行 `docker compose up -d --force-recreate app` |
| `COMPOSE_HAS_MILVUS_COLLECTION` 为 `True` | `.env` 写了 `MILVUS_COLLECTION`，`env_file` 会把它送进新容器；窗口里的同名变量不会覆盖它。删掉该键，不要改 `compose.yaml`。与把 `KINGBASE_DB` 纠正为 `lng_kb` 一样，配置检查只预览新容器。已运行的 app 不会跟着文件更新；若需要应用新配置，在同一个 Compose 项目里用原来的 `-p` 和 `-f` 执行 `docker compose up -d --force-recreate app`，不要重建别的项目 |
| `JSONL doc_id 与 manifest 不一致` | 评分一次只接受一份资料。按第 8 节把每一对 jsonl 和 manifest 分开运行 |
| 工作台发送失败，但 `curl` 根路径名片正常 | 检查是否给 `A2A_PUBLIC_URL` 加了路径前缀 |
| 冒烟 T08 在 `--require-llm-plan` 下退出 1 | 没有可用模型时这是预期。去掉该参数后，`rule_fallback` 可以通过本地冒烟 |
| 同时启动了两套 Milvus | 停用其中一套入口。根目录 Compose 和 `deploy/milvus-standalone.yml` 不要一起占用 `19530` |
| `Copy-Item` 提示目标文件已存在 | `.env` 已在。不要加 `-Force` 覆盖，按第 3 节手工合并 |
| 主机导入报缺少 `psycopg` | 执行 `uv sync --extra runtime --extra dev`。只装 `dev` extra 不够 |
| `docker compose down` 之后 Attu 还在 | 使用 `docker compose --profile view down` |
| 评测库条数是 105，而这十份资料应是 903 | 跑过 `import_lng_kb_eval.ps1`，它会把 `lng_kb_eval` 覆盖成基线。按第 5 节从 `导入文件lng_kb_eval` 重新转换并导入，不要再用这个包装脚本 |
| 向量 `added` 是 105，KingbaseES 却是 903 | `load_milvus_vectors.py` 默认读 105 条基线。传入第 5 节合成的十份 `leaves.jsonl`，并让 `KINGBASE_DB` 保持 `lng_kb_eval` |

口令或 API Key 出现在终端、日志、镜像或文档里时，在本机更换，并检查 `.env` 和 `docker compose config` 的输出。不要把真实值贴到聊天或提交里。

## 10. 真实大脑联调还缺什么

本地工作台、`/brain`、`scripts\run_brain_a2a.py` 和 `scripts\verify_brain_a2a.py` 都是本机模拟。它们不能代替真实智能大脑。

真实联调至少要同时满足：

- 大脑所在网络能访问名片 `supportedInterfaces[].url`。只监听 `127.0.0.1` 时，另一台机器访问不到。
- 大脑按名片发送 `A2A-Version: 1.0`。配置了 `A2A_BEARER_TOKEN` 时，请求带 `Authorization: Bearer <同一个令牌>`，名片里才会声明 Bearer。
- 下发的 data Part 使用 `lng.station.worker.input/v1`，知识问答的 `contract.intent` 为 `knowledge_qa`，`step_input.mode` 为 `answer`。
- `LLM_BASE_URL`、`LLM_MODEL`、`LLM_API_KEY` 可用，并且 `L2_PLANNER_PROVIDER`、`L2_PLANNER_MODEL` 指向这套模型。这样计划的 `plan_source` 才能是 `llm`。只打开 `L2_PLANNER_ENABLED` 和 `L2_EXECUTOR_ENABLED` 并不自动产生模型计划。
- 大脑侧完成技能注册、节点 6 的任务下发和节点 7 的结果接收。这些不在本仓库里。
- 本体仍是空适配器。现场设备、岗位和真实本体不在本次启动范围内。

没有上述条件时，本地冒烟即使退出 `0`，也只说明当前服务和模拟客户端的契约。它不是真实大脑验收，也不是真实模型验收。
