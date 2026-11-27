"""Assemble the public agent card. The bearer token is never copied into it."""

from __future__ import annotations

from app.a2a.models import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from app.config import Settings

CARD_CACHE_CONTROL = "no-store"
_DEFAULT_PUBLIC_URL = "http://127.0.0.1:8000"


def build_agent_card(settings: Settings) -> AgentCard:
    url = settings.a2a_public_url.strip().rstrip("/") or _DEFAULT_PUBLIC_URL
    card = AgentCard(
        name="安全经验知识库",
        description="检索安全经验知识，核对证据并回答知识问题",
        version="0.1.0",
        supportedInterfaces=[
            AgentInterface(url=url, protocolBinding="HTTP+JSON", protocolVersion="1.0")
        ],
        capabilities=AgentCapabilities(),
        defaultInputModes=["application/json"],
        defaultOutputModes=["application/json"],
        skills=[
            AgentSkill(
                id="safety_experience_kb",
                name="安全经验知识问答",
                description="根据问句检索现行安全条款、案例和定义，核对原文后返回答案和出处",
                tags=["knowledge_qa", "safety"],
                inputModes=["application/json"],
                outputModes=["application/json"],
            )
        ],
    )
    if settings.a2a_bearer_token:
        card = card.model_copy(
            update={
                "securitySchemes": {
                    "bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}
                },
                "securityRequirements": [{"schemes": {"bearer": {"list": []}}}],
            }
        )
    return card
