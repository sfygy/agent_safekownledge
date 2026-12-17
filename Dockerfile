# =============================================================================
# export-agent 服务镜像(测试环境 CI 日常只构建这一个)
#
# FROM 依赖基础镜像(Dockerfile.deps 的产出),构建只做两件事:
#   1. 补齐依赖:按同一份 uv.lock 重装一遍——基础镜像里已存在的直接
#      跳过(秒级完成、不联网),只下载真正新增的小依赖;改代码不触发
#      任何下载
#   2. COPY 源码 + 页面 + 基线数据
#
# 项目正式运行不用 Docker:服务直接 python 起,中间件独立部署。
# 本镜像只给测试环境 CI 构建与联调用,部署清单见 lng-safety-kb.yaml。
#
#   docker build -f Dockerfile -t registry.example.com/export-agent:latest .
#   docker run  --rm -p 8000:8000 registry.example.com/export-agent:latest
# =============================================================================
# syntax=docker/dockerfile:1
FROM registry.example.com/lng/lng-deps:py312

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10 \
    PYTHONPATH=/app \
    UV_SYSTEM_PYTHON=1 \
    UV_LINK_MODE=copy \
    BGE_MODEL_PATH=/models/bge-m3

WORKDIR /app

# 补齐依赖:与 Dockerfile.deps 同一份清单;已装即跳过,只装新增项
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv <<EOF
set -eux
uv export --frozen --extra runtime --no-dev --no-emit-project --no-emit-package torch --output-file /tmp/requirements.txt
python - <<'PY'
from pathlib import Path

source = Path("/tmp/requirements.txt").read_text(encoding="utf-8")
kept: list[str] = []
skip = False
for line in source.splitlines(keepends=True):
    stripped = line.strip()
    is_header = bool(stripped) and not stripped.startswith(("#", "--")) and not line[:1].isspace()
    if is_header:
        name = stripped.split("==", 1)[0].split("[", 1)[0].split(";", 1)[0].strip().lower()
        skip = name in {"torch", "triton"} or name.startswith(("nvidia-", "cuda-"))
    if not skip:
        kept.append(line)
Path("/tmp/requirements.cpu.txt").write_text("".join(kept), encoding="utf-8")
PY
uv pip install --system --no-deps --index-url "$PIP_INDEX_URL" -r /tmp/requirements.cpu.txt
uv pip install --system --no-deps "torch==2.15.0" --index-url "$TORCH_CPU_INDEX_URL"
python -c "import importlib.metadata as m, sys; bad=sorted(d.metadata['Name'] for d in m.distributions() if d.metadata['Name'].lower().startswith(('nvidia-', 'cuda-')) or d.metadata['Name'].lower()=='triton'); sys.exit(0 if not bad else 'GPU packages installed: ' + ', '.join(bad))"
EOF

# 源码 + 脚本 + SQL + 工作台页面 + 基线数据(app/configs 随 app 一起进镜像)
COPY app ./app
COPY scripts ./scripts
COPY sql ./sql
COPY web ./web
COPY tests ./tests
COPY docs ./docs
# 只带基线 105 条叶子;十份评测资料不进镜像,由评测流程在库侧准备
COPY artifacts/phase2/leaves.jsonl artifacts/phase2/leaf_manifest.json ./artifacts/phase2/
COPY .env.example ./.env.example

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app \
    && chown -R app:app /app

USER app

EXPOSE 8000

# slim 基础镜像没有 curl/wget,用标准库探活
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=10 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"]

# 一期单进程:多个 worker 共用任务库时,启动回收会把对方正在执行的任务写成失败
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
