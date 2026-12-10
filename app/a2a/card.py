"""Assemble the public agent card. The bearer token is never copied into it."""

from __future__ import annotations

from app.a2a.models import JSON_MEDIA_TYPE, AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from app.config import Settings

CARD_CACHE_CONTROL = "no-store"
_DEFAULT_PUBLIC_URL = "http://127.0.0.1:8000"


def build_agent_card(settings: Settings) -> AgentCard:
    url = settings.a2a_public_url.strip().rstrip("/") or _DEFAULT_PUBLIC_URL
    card = AgentCard(
        name="安全经验知识库",
        description=(
            "回答 LNG 接收站的安全作业规定、风险概念和事故案例，提供原文及出处。"
            "用户问动火审批、受限空间、能量隔离、逸散性泄漏、风险分级或设备检修规定时，交给它。"
            "能力限于安全知识问答，现场应急办理、实时数据查询、设备控制和 DCS 写入由场站流程负责。"
        ),
        version="0.1.0",
        supportedInterfaces=[
            AgentInterface(url=url, protocolBinding="HTTP+JSON", protocolVersion="1.0")
        ],
        capabilities=AgentCapabilities(),
        defaultInputModes=[JSON_MEDIA_TYPE],
        defaultOutputModes=[JSON_MEDIA_TYPE],
        skills=[
            AgentSkill(
                id="safety_experience_kb",
                name="安全经验知识问答",
                description="供大脑探活，能力为安全知识文字问答",
                tags=["knowledge_qa", "safety"],
                inputModes=[JSON_MEDIA_TYPE],
                outputModes=[JSON_MEDIA_TYPE],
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
