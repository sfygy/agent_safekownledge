# syntax=docker/dockerfile:1

FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    UV_SYSTEM_PYTHON=1 \
    UV_LINK_MODE=copy \
    UV_TORCH_BACKEND=cpu

WORKDIR /app

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update \
    && apt-get install -y --no-install-recommends libgomp1

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install uv==0.9.8

COPY docker/filter_cpu_requirements.py /tmp/filter_cpu_requirements.py
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --extra runtime --no-dev --no-emit-project --no-emit-package torch --output-file /tmp/requirements.txt \
    && python /tmp/filter_cpu_requirements.py /tmp/requirements.txt /tmp/requirements.cpu.txt \
    && uv pip install --system -r /tmp/requirements.cpu.txt \
    && uv pip install --system "torch==2.15.0" --index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple \
    && python -c "import importlib.metadata as m, sys; bad=sorted(d.metadata['Name'] for d in m.distributions() if d.metadata['Name'].lower().startswith(('nvidia-', 'cuda-')) or d.metadata['Name'].lower()=='triton'); sys.exit(0 if not bad else 'GPU packages installed: ' + ', '.join(bad))"

COPY app ./app
COPY scripts ./scripts
COPY sql ./sql
COPY web ./web
COPY tests ./tests
COPY docs ./docs
COPY 00输入 ./00输入
COPY PLAN.MD ./PLAN.MD
COPY PLAN_安全经验知识智能体独立建设调整.md ./PLAN_安全经验知识智能体独立建设调整.md
COPY artifacts/phase2/leaves.jsonl artifacts/phase2/leaf_manifest.json ./artifacts/phase2/
COPY .env.example ./.env.example

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app \
    && chown -R app:app /app

USER app

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
