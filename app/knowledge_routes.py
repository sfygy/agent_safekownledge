"""Knowledge, leaf, Milvus admin, and ingest routes.

``app.main`` includes this router after the health routes. The admin
dependency reads ``app.main.settings`` at call time, so replacing that object
after the app is built still takes effect.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.a2a.auth import check_bearer_auth
from app.config import MAX_QUESTION_LENGTH

router = APIRouter()


def _require_admin_auth(request: Request) -> None:
    """Protect ingest and admin routes; fail closed outside APP_ENV=local."""

    from app import main

    settings = main.settings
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


class MilvusSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    collection: str = "clause_chunks"
    limit: int = Field(default=5, ge=1, le=20)


class IngestRequest(BaseModel):
    leaves_path: str | None = None
    review_path: str | None = None
    manifest_path: str | None = None


@router.get("/v1/kb/leaves/{leaf_id}")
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


@router.get("/v1/admin/milvus/collections", dependencies=[Depends(_require_admin_auth)])
def milvus_collections() -> dict[str, object]:
    from fastapi.responses import JSONResponse

    from app.milvus_admin import list_collections

    try:
        return list_collections()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "failed", "error": "milvus_unavailable"})


@router.get("/v1/admin/milvus/collections/{name}/sample", dependencies=[Depends(_require_admin_auth)])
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


@router.post("/v1/admin/milvus/search", dependencies=[Depends(_require_admin_auth)])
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


@router.post("/v1/knowledge/search")
def knowledge_search(request: KnowledgeSearchRequest) -> dict[str, object]:
    from app.retrieval import search_leaves

    return search_leaves(request.query, limit=request.limit)


@router.post("/v1/knowledge/query")
def knowledge_query(request: KnowledgeQueryRequest) -> dict[str, object]:
    from fastapi.responses import JSONResponse

    from app.conclude import configured_conclude
    from app.query import answer_question

    result = answer_question(request.query, limit=request.limit, conclude=configured_conclude())
    if result["status"] == "failed":
        return JSONResponse(status_code=503, content=result)
    return result


@router.post("/v1/kb/ingest", dependencies=[Depends(_require_admin_auth)])
def kb_ingest(request: IngestRequest | None = None) -> dict[str, object]:
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse

    from app.ingest import DEFAULT_LEAVES, DEFAULT_MANIFEST, DEFAULT_REVIEW, PROJECT_ROOT, ingest_reviewed

    payload = request or IngestRequest()

    def resolve(value: str | None, default: Any) -> Any:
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
