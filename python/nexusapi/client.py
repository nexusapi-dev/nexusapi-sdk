"""Sync (NexusClient) and async (AsyncNexusClient) NexusAPI clients.

The public API is the same and the method signatures are identical; the only
difference is blocking vs `await`. The design is inspired by the OpenAI/Stripe
style: `client.<resource>.<verb>(...)`. No magic and no metaprogramming.

Resources:
- native API: `videos`, `images`, `tasks`, `models` (`POST /generate`,
  `GET /tasks/{id}`, `GET /public/models`);
- OpenAI-compatible `/v1`: `chat.completions` (including the SSE stream) and
  `v1.models`, `v1.images`, `v1.videos`. `client.v1.chat` is the same object
  as `client.chat`.

Reliability:
- **Retries on 5xx + 429 + network errors**: up to `max_retries` (default 2) with
  exponential backoff (0.5s, 1s, 2s + jitter).
- **Auto Idempotency-Key**: a UUID v4 is generated automatically for every POST
  (unless the caller passed their own). It guarantees that a retry does not
  create a duplicate task or a second charge. The exception is the chat stream:
  the key is sent only if passed explicitly, and a retry happens only when the
  request did not reach the server.

Sync example:
    from nexusapi import NexusClient
    with NexusClient(api_key="...") as client:
        task = client.videos.create(model="kling-v4", prompt="a cat", duration=5)
        task.wait()
        print(task.video_url)

        reply = client.chat.completions.create(
            model="claude-sonnet-5",
            messages=[{"role": "user", "content": "Hi!"}],
        )
        print(reply["choices"][0]["message"]["content"])

Async example:
    import asyncio
    from nexusapi import AsyncNexusClient

    async def main():
        async with AsyncNexusClient(api_key="...") as client:
            task = await client.videos.create(model="kling-v4", prompt="a cat", duration=5)
            await task.wait()
            print(task.video_url)

    asyncio.run(main())
"""
# The code is split into modules (_client, _tasks, _streaming, _http, resources/); this
# module keeps the old public names so `from nexusapi.client import ...` keeps working.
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
    logger,  # noqa: F401 — the old name nexusapi.client.logger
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
