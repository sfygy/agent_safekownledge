"""FastAPI entry point for the first implementation stage."""

from __future__ import annotations

import html
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.a2a.auth import check_bearer_auth
from app.a2a.router import mount_a2a, mount_prefix
from app.agent_invoke import AgentInvokeRequest, invoke_agent
from app.config import MAX_QUESTION_LENGTH, load_settings

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_CONSOLE_CONFIG_MARKER = "<!-- a2a-ui-config -->"


def a2a_console_html(public_url: str) -> str:
    """Render the workbench with the A2A mount prefix it must call.

    The page is served from the site root, while the five A2A routes live under
    the path in ``A2A_PUBLIC_URL``. Injecting the prefix keeps the card, the
    health check, Send, Stream, and Get on the same deployment base.
    """

    config = html.escape(
        json.dumps({"a2aBase": mount_prefix(public_url)}, ensure_ascii=False),
        quote=True,
    )
    meta = f'<meta name="a2a-ui-config" content="{config}">'
    template = (WEB_DIR / "a2a.html").read_text(encoding="utf-8")
    return template.replace(_CONSOLE_CONFIG_MARKER, meta)


settings = load_settings()


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Close the task store this process opened.

    A store passed into ``mount_a2a(..., store=)`` is not recorded here, so
    tests keep that connection after the app shuts down.
    """

    yield
    owned = getattr(application.state, "a2a_owned_store", None)
    if owned is not None:
        owned.close()


app = FastAPI(title="LNG 安全经验知识库", version="0.1.0", lifespan=lifespan)
# 一期只跑一个进程。多个 worker 共用这个库时，启动回收会把对方正在执行的任务写成失败。
mount_a2a(app, settings)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


@app.get("/ready")
def ready() -> dict[str, object]:
    return {
        "status": "ready" if settings.llm_configured else "degraded",
        "llm_configured": settings.llm_configured,
        "embedding_model_exists": settings.embedding_configured,
        "kingbase_configured": bool(settings.kingbase_url),
        "milvus_configured": bool(settings.milvus_uri),
        "ontology_adapter": "empty",
        "ontology_remote": False,
    }


def _require_admin_auth(request: Request) -> None:
    """Protect ingest and admin routes; fail closed outside APP_ENV=local."""

    token = settings.admin_bearer_token or settings.a2a_bearer_token
    auth_state = check_bearer_auth(
        request.headers.get("authorization"),
        token,
        app_env=settings.app_env,
    )
    if auth_state == "misconfigured":
        raise HTTPException(
            status_code=503,
            detail="非 local 环境未配置管理鉴权令牌（ADMIN_BEARER_TOKEN 或 A2A_BEARER_TOKEN）",
        )
    if auth_state == "unauthenticated":
        raise HTTPException(status_code=401, detail="管理接口鉴权失败")


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    limit: int = Field(default=5, ge=1, le=20)


class KnowledgeQueryRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    limit: int = Field(default=5, ge=1, le=5)


@app.get("/v1/kb/leaves/{leaf_id}")
def kb_leaf(leaf_id: str) -> dict[str, object]:
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from app.retrieval import get_current_leaf

    try:
        leaf = get_current_leaf(leaf_id)
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "failed", "error": "kingbase_unavailable"},
        )
    if leaf is None:
        raise HTTPException(status_code=404, detail="现行叶子不存在")
    return leaf


class MilvusSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    collection: str = "clause_chunks"
    limit: int = Field(default=5, ge=1, le=20)


@app.get("/v1/admin/milvus/collections", dependencies=[Depends(_require_admin_auth)])
def milvus_collections() -> dict[str, object]:
    from fastapi.responses import JSONResponse

    from app.milvus_admin import list_collections

    try:
        return list_collections()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "failed", "error": "milvus_unavailable"})


@app.get("/v1/admin/milvus/collections/{name}/sample", dependencies=[Depends(_require_admin_auth)])
def milvus_sample(name: str, limit: int = 5) -> dict[str, object]:
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from app.milvus_admin import sample_collection

    bounded = min(max(limit, 1), 20)
    try:
        sample = sample_collection(name, limit=bounded)
    except Exception:
        return JSONResponse(status_code=503, content={"status": "failed", "error": "milvus_unavailable"})
    if sample is None:
        raise HTTPException(status_code=404, detail="集合不存在")
    return sample


@app.post("/v1/admin/milvus/search", dependencies=[Depends(_require_admin_auth)])
def milvus_search(request: MilvusSearchRequest) -> dict[str, object]:
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from app.milvus_admin import search_collection

    if len(request.query.strip()) < 2:
        raise HTTPException(status_code=400, detail="问句至少两个字")
    try:
        result = search_collection(request.collection, request.query, limit=request.limit)
    except Exception:
        return JSONResponse(status_code=503, content={"status": "failed", "error": "milvus_unavailable"})
    if result is None:
        raise HTTPException(status_code=404, detail="集合不存在")
    return result


@app.post("/v1/knowledge/search")
def knowledge_search(request: KnowledgeSearchRequest) -> dict[str, object]:
    from app.retrieval import search_leaves

    return search_leaves(request.query, limit=request.limit)


@app.post("/v1/knowledge/query")
def knowledge_query(request: KnowledgeQueryRequest) -> dict[str, object]:
    from fastapi.responses import JSONResponse

    from app.conclude import configured_conclude
    from app.query import answer_question

    result = answer_question(request.query, limit=request.limit, conclude=configured_conclude())
    if result["status"] == "failed":
        return JSONResponse(status_code=503, content=result)
    return result


@app.post("/v1/agent/safety_experience_kb/invoke")
def safety_experience_invoke(request: AgentInvokeRequest) -> dict[str, object]:
    from fastapi.responses import JSONResponse

    result = invoke_agent(request)
    if result["status"] == "failed":
        return JSONResponse(status_code=503, content=result)
    return result


class IngestRequest(BaseModel):
    leaves_path: str | None = None
    review_path: str | None = None
    manifest_path: str | None = None


@app.post("/v1/kb/ingest", dependencies=[Depends(_require_admin_auth)])
def kb_ingest(request: IngestRequest | None = None) -> dict[str, object]:
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from app.ingest import DEFAULT_LEAVES, DEFAULT_MANIFEST, DEFAULT_REVIEW, PROJECT_ROOT, ingest_reviewed

    payload = request or IngestRequest()

    def resolve(value: str | None, default):
        if not value:
            return default
        return PROJECT_ROOT / value

    try:
        return ingest_reviewed(
            resolve(payload.leaves_path, DEFAULT_LEAVES),
            resolve(payload.review_path, DEFAULT_REVIEW),
            resolve(payload.manifest_path, DEFAULT_MANIFEST),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        return JSONResponse(status_code=503, content={"status": "failed", "error": "ingest_failed"})


class BrainPages(StaticFiles):
    """Serve the brain simulator at /brain without requiring index.html."""

    async def get_response(self, path: str, scope):
        if path in {"", "."}:
            path = "brain.html"
        return await super().get_response(path, scope)


@app.get("/a2a")
def a2a_console() -> HTMLResponse:
    """Serve the A2A request and response workbench."""

    return HTMLResponse(a2a_console_html(settings.a2a_public_url))


app.mount("/brain", BrainPages(directory=str(WEB_DIR), html=True), name="brain")
