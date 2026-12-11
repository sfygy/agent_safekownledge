"""Assemble the public agent card from ``app/configs/agent_card.yaml``.

The bearer token is never copied into the card.
"""

from __future__ import annotations

from app.a2a.models import JSON_MEDIA_TYPE, AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from app.config import Settings
from app.configs.loader import load_agent_card_config

CARD_CACHE_CONTROL = load_agent_card_config().cache_control


def build_agent_card(settings: Settings) -> AgentCard:
    config = load_agent_card_config()
    url = settings.a2a_public_url.strip().rstrip("/") or config.default_public_url
    card = AgentCard(
        name=config.name,
        description=config.description,
        version=config.version,
        supportedInterfaces=[
            AgentInterface(url=url, protocolBinding="HTTP+JSON", protocolVersion="1.0")
        ],
        capabilities=AgentCapabilities(),
        defaultInputModes=[JSON_MEDIA_TYPE],
        defaultOutputModes=[JSON_MEDIA_TYPE],
        skills=[
            AgentSkill(
                id=skill.id,
                name=skill.name,
                description=skill.description,
                tags=list(skill.tags),
                inputModes=[JSON_MEDIA_TYPE],
                outputModes=[JSON_MEDIA_TYPE],
            )
            for skill in config.skills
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
