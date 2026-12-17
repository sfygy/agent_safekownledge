"""FastAPI entry point for the first implementation stage.

This module assembles the app: settings, the A2A mount, the health routes,
the knowledge router, the agent invoke route, the workbench page, and the
brain simulator mount.
"""

from __future__ import annotations

import html
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.a2a.router import mount_a2a, mount_prefix
from app.agent_invoke import AgentInvokeRequest, invoke_agent
from app.config import load_settings
from app.db_connection import db_credentials_configured
from app.knowledge_routes import router as knowledge_router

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
        "opengauss_configured": db_credentials_configured(),
        "milvus_configured": bool(settings.milvus_uri),
        "ontology_adapter": "empty",
        "ontology_remote": False,
    }


app.include_router(knowledge_router)


@app.post("/v1/agent/safety_experience_kb/invoke")
def safety_experience_invoke(request: AgentInvokeRequest) -> dict[str, object]:
    from fastapi.responses import JSONResponse

    result = invoke_agent(request)
    if result["status"] == "failed":
        return JSONResponse(status_code=503, content=result)
    return result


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
