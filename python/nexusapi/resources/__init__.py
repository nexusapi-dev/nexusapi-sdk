"""Client resources: `client.videos`, `client.chat.completions`, `client.v1.images`, etc."""
from .chat import AsyncChat, AsyncChatCompletions, Chat, ChatCompletions
from .images import AsyncImages, Images
from .models import AsyncModels, Models
from .tasks import AsyncTasks, Tasks
from .templates import AsyncTemplates, Templates
from .v1 import (
    V1,
    AsyncV1,
    AsyncV1Images,
    AsyncV1Models,
    AsyncV1Videos,
    V1Images,
    V1Models,
    V1Videos,
)
from .videos import AsyncVideos, Videos
from .webhooks import AsyncWebhooks, Webhooks

__all__ = [
    "V1",
    "AsyncChat",
    "AsyncChatCompletions",
    "AsyncImages",
    "AsyncModels",
    "AsyncTasks",
    "AsyncTemplates",
    "AsyncV1",
    "AsyncV1Images",
    "AsyncV1Models",
    "AsyncV1Videos",
    "AsyncVideos",
    "AsyncWebhooks",
    "Chat",
    "ChatCompletions",
    "Images",
    "Models",
    "Tasks",
    "Templates",
    "V1Images",
    "V1Models",
    "V1Videos",
    "Videos",
    "Webhooks",
]
