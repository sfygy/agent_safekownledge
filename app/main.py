"""FastAPI entry point for the first implementation stage."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, Field

from app.config import load_settings


settings = load_settings()
app = FastAPI(title="LNG 安全经验知识库", version="0.1.0")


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
    }


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=20)


class KnowledgeQueryRequest(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=5)


@app.post("/v1/knowledge/search")
def knowledge_search(request: KnowledgeSearchRequest) -> dict[str, object]:
    from app.retrieval import search_leaves

    return search_leaves(request.query, limit=request.limit)


@app.post("/v1/knowledge/query")
def knowledge_query(request: KnowledgeQueryRequest) -> dict[str, object]:
    from fastapi.responses import JSONResponse

    from app.query import answer_question

    result = answer_question(request.query, limit=request.limit)
    if result["status"] == "failed":
        return JSONResponse(status_code=503, content=result)
    return result
