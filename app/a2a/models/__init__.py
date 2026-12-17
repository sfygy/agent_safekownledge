"""A2A 1.0 HTTP+JSON objects.

Wire names stay on the models. Short names such as ``user`` and ``working``
are rejected. Unknown fields beside a real Part content field are ignored.
"""

from app.a2a.constants import CHANNEL_INPUT_SCHEMA, CHANNEL_OUTPUT_SCHEMA, JSON_MEDIA_TYPE
from app.a2a.models.card_models import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    SecuritySchemes,
)
from app.a2a.models.channel import ChannelFile, ChannelInput, ChannelOutput, QuoteBlock, TextBlock, TextStep
from app.a2a.models.messages import (
    InboundMessage,
    Message,
    Part,
    SendMessageConfiguration,
    SendMessageRequest,
)
from app.a2a.models.tasks import (
    Artifact,
    SendMessageResponse,
    StreamEvent,
    Task,
    TaskArtifactUpdateEvent,
    TaskStatus,
    TaskStatusUpdateEvent,
    status_message,
    wire_dump,
)

__all__ = [
    "CHANNEL_INPUT_SCHEMA",
    "CHANNEL_OUTPUT_SCHEMA",
    "JSON_MEDIA_TYPE",
    "AgentCapabilities",
    "AgentCard",
    "AgentInterface",
    "AgentSkill",
    "Artifact",
    "ChannelFile",
    "ChannelInput",
    "ChannelOutput",
    "InboundMessage",
    "Message",
    "Part",
    "SecuritySchemes",
    "SendMessageConfiguration",
    "SendMessageRequest",
    "SendMessageResponse",
    "StreamEvent",
    "Task",
    "TaskArtifactUpdateEvent",
    "TaskStatus",
    "TaskStatusUpdateEvent",
    "QuoteBlock",
    "TextBlock",
    "TextStep",
    "status_message",
    "wire_dump",
]
