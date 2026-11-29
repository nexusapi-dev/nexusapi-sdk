"""Sync (NexusClient) и async (AsyncNexusClient) клиенты NexusAPI.

Публичный API одинаков, методы идентичны по сигнатурам — отличается только
блокирующий vs `await`. Дизайн вдохновлён OpenAI/Stripe-стилем:
`client.<resource>.<verb>(...)`. Без магии и метапрограммирования.

Ресурсы:
- нативный API: `videos`, `images`, `tasks`, `models` (`POST /generate`,
  `GET /tasks/{id}`, `GET /public/models`);
- OpenAI-совместимый `/v1`: `chat.completions` (в том числе SSE-стрим) и
  `v1.models`, `v1.images`, `v1.videos`. `client.v1.chat` — тот же объект,
  что и `client.chat`.

Reliability:
- **Retries on 5xx + 429 + network errors** — до `max_retries` (дефолт 2) с
  экспоненциальным backoff (0.5s, 1s, 2s + jitter).
- **Auto Idempotency-Key** — на каждом POST автоматически генерируется UUID v4
  (если клиент не передал свой). Гарантирует что retry не создаст дубль задачи
  и второго списания. Исключение — стрим чата: ключ уходит только если его
  передали явно, а повтор делается только когда запрос не дошёл до сервера.

Sync пример:
    from nexusapi import NexusClient
    with NexusClient(api_key="...") as client:
        task = client.videos.create(model="veo-3-fast", prompt="a cat", duration=8)
        task.wait()
        print(task.video_url)

        reply = client.chat.completions.create(
            model="claude-sonnet-5",
            messages=[{"role": "user", "content": "Привет"}],
        )
        print(reply["choices"][0]["message"]["content"])

Async пример:
    import asyncio
    from nexusapi import AsyncNexusClient

    async def main():
        async with AsyncNexusClient(api_key="...") as client:
            task = await client.videos.create(model="veo-3-fast", prompt="a cat", duration=8)
            await task.wait()
            print(task.video_url)

    asyncio.run(main())
"""
# Код разнесён по модулям (_client, _tasks, _streaming, _http, resources/); здесь —
# прежние публичные имена, чтобы `from nexusapi.client import ...` продолжал работать.
from ._client import AsyncNexusClient, NexusClient
from ._constants import (
    DEFAULT_BASE_URL,
    DEFAULT_GENERATE_TIMEOUT,
    DEFAULT_IMAGE_POLL_INTERVAL,
    DEFAULT_IMAGE_WAIT_TIMEOUT,
    DEFAULT_LONG_REQUEST_TIMEOUT,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    DEFAULT_VIDEO_POLL_INTERVAL,
    DEFAULT_VIDEO_WAIT_TIMEOUT,
    ENV_API_KEY,
    ENV_BASE_URL,
    NOT_GIVEN,
    VERSION,
    NotGiven,
    logger,  # noqa: F401 — прежнее имя nexusapi.client.logger
)
from ._streaming import AsyncStream, Stream
from ._tasks import AsyncTask, Task
from .resources import (
    V1,
    AsyncChat,
    AsyncChatCompletions,
    AsyncImages,
    AsyncModels,
    AsyncTasks,
    AsyncV1,
    AsyncV1Images,
    AsyncV1Models,
    AsyncV1Videos,
    AsyncVideos,
    AsyncWebhooks,
    Chat,
    ChatCompletions,
    Images,
    Models,
    Tasks,
    V1Images,
    V1Models,
    V1Videos,
    Videos,
    Webhooks,
)

__all__ = [
    "DEFAULT_BASE_URL",
    "DEFAULT_GENERATE_TIMEOUT",
    "DEFAULT_IMAGE_POLL_INTERVAL",
    "DEFAULT_IMAGE_WAIT_TIMEOUT",
    "DEFAULT_LONG_REQUEST_TIMEOUT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT",
    "DEFAULT_VIDEO_POLL_INTERVAL",
    "DEFAULT_VIDEO_WAIT_TIMEOUT",
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "NOT_GIVEN",
    "V1",
    "VERSION",
    "AsyncChat",
    "AsyncChatCompletions",
    "AsyncImages",
    "AsyncModels",
    "AsyncNexusClient",
    "AsyncStream",
    "AsyncTask",
    "AsyncTasks",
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
    "NexusClient",
    "NotGiven",
    "Stream",
    "Task",
    "Tasks",
    "V1Images",
    "V1Models",
    "V1Videos",
    "Videos",
    "Webhooks",
]
