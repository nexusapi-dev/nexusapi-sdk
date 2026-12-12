# NexusAPI Python SDK

The official Python SDK for [NexusAPI](https://docs.nexusapi.dev): one API for
video and image generation (Kling, Seedance, Wan, Nano-Banana, Midjourney and
more) and for text models (Claude, GPT) through an OpenAI-compatible `/v1`.

> Документация на русском — [docs.nexusapi.dev/sdks](https://docs.nexusapi.dev/sdks/).

## Installation

```bash
pip install nexusapi-sdk
```

Requires Python 3.10+.

> The PyPI package is `nexusapi-sdk` (the name `nexusapi` is taken by an
> unrelated project). The import is still `from nexusapi import ...`.

Create an API key at [panel.nexusapi.dev](https://panel.nexusapi.dev). The
simplest way to use it is an environment variable, so the key never appears in
your code:

```bash
export NEXUSAPI_API_KEY="..."
```

## Quickstart (sync)

```python
from nexusapi import NexusClient

with NexusClient() as client:  # key from NEXUSAPI_API_KEY (or NexusClient(api_key=...))
    # Image: generate() polls the task until the result is ready
    img = client.images.generate(
        model="nano-banana",
        prompt="Minimalist coffee shop logo",
        aspect_ratio="1:1",
    )
    print(img.image_url)
    # → https://nexusapi-s3.../result.png

    # Video: create() returns a Task, wait for it separately
    task = client.videos.create(
        model="kling-v4",
        prompt="A cat playing the piano",
        duration=5,
        aspect_ratio="16:9",
    )
    task.wait(timeout=600)
    print(task.video_url)
```

## Quickstart (async: FastAPI, aiohttp, asyncio)

```python
import asyncio
from nexusapi import AsyncNexusClient

async def main():
    async with AsyncNexusClient() as client:
        task = await client.videos.create(
            model="kling-v4",
            prompt="A cat playing the piano",
            duration=5,
        )
        await task.wait()
        print(task.video_url)

asyncio.run(main())
```

The async client has the same methods as the sync one; only `await` differs.

## Text models: `chat.completions`

`POST /v1/chat/completions` in the OpenAI format. The response is a `dict` with
the same shape as the OpenAI API response.

```python
reply = client.chat.completions.create(
    model="claude-sonnet-5",
    messages=[
        {"role": "system", "content": "Answer briefly."},
        {"role": "user", "content": "What is idempotency?"},
    ],
    max_tokens=500,
)
print(reply["choices"][0]["message"]["content"])
print(reply["usage"])  # prompt_tokens, completion_tokens, ...
```

Any OpenAI API field (`temperature`, `tools`, `tool_choice`,
`response_format`, `reasoning_effort`, ...) is passed as a keyword argument.
Models: `client.v1.models.list()` or
[docs.nexusapi.dev/models/llm](https://docs.nexusapi.dev/models/llm/).

### Streaming (SSE)

```python
with client.chat.completions.create(
    model="claude-sonnet-5",
    messages=[{"role": "user", "content": "Tell me a story"}],
    stream=True,
) as stream:
    for chunk in stream:
        if chunk["choices"]:
            print(chunk["choices"][0]["delta"].get("content") or "", end="", flush=True)
```

If you only need the result, call `stream.text()` (the whole text) or
`stream.final_completion()` (a regular `chat.completion` with the text, tool
calls and `usage`). Both read the rest of the stream themselves. You can also
print the reply in a loop and take the result afterwards: chunks already read
are included, and a second call returns the same value. After `close()` you
get whatever arrived so far (`finish_reason` is `None`); if the stream ended
with an error, the helpers raise it again.

```python
stream = client.chat.completions.create(model="claude-sonnet-5", messages=[...], stream=True)
reply = stream.final_completion()
print(reply["choices"][0]["message"]["content"], reply.get("usage"))
```

Async: `stream = await client.chat.completions.create(..., stream=True)`, then
`async for chunk in stream` or `await stream.text()`. If the model could not
finish the reply, the server sends an error inside the stream and the SDK raises
`StreamError`; a connection dropped mid-stream raises `NetworkError`.

### Vision

```python
reply = client.chat.completions.create(
    model="gpt-6-sol",
    messages=[{"role": "user", "content": [
        {"type": "text", "text": "What is in this image?"},
        {"type": "image_url", "image_url": {"url": "https://example.com/image.jpg"}},
    ]}],
)
```

## OpenAI-compatible images and video: `client.v1`

The native `client.images` and `client.videos` use `POST /generate`. The same
models are available in the OpenAI Images / Videos format through `client.v1`:

```python
# Models available to your key (GET /v1/models, requires a key)
ids = [m["id"] for m in client.v1.models.list()]

# Image: the server waits for the result (up to 180 s, Seedream Pro up to 540 s)
img = client.v1.images.generate(model="nano-banana", prompt="A cat", size="1024x1024")
print(img["data"][0]["url"])

# Video: create() returns the video object right away, then wait for it
video = client.v1.videos.create(model="kling-v4", prompt="A cat", seconds=5)
video = client.v1.videos.wait(video, timeout=600)   # or retrieve(video["id"])
print(video["url"])
```

`client.v1.chat` is the same object as `client.chat`.

## Client options

```python
import httpx
from nexusapi import NexusClient

client = NexusClient(
    api_key="...",                       # default: NEXUSAPI_API_KEY
    base_url="https://nexusapi.dev",     # default: NEXUSAPI_BASE_URL
    timeout=60,                          # seconds or httpx.Timeout
    max_retries=2,                       # retries on 429/5xx/network errors
    default_headers={"X-Team": "media"}, # headers sent with every request
    http_client=httpx.Client(proxy="http://proxy:3128"),  # proxy, TLS, limits (proxy= needs httpx 0.26+)
)

# One-off options: a copy of the client that shares the connection pool
client.with_options(timeout=10, max_retries=0).tasks.get(task_id)
```

The SDK does not close an `http_client` you pass in; whoever created it closes
it. Timeouts and retries still come from the SDK options.

The client `timeout=` applies to a single attempt. An explicit `timeout=` on
`chat.completions.create` and `v1.images.generate` limits the whole call,
retries included. Without it, `v1.images.generate` can wait longer than 180 s
when it retries a 504 (up to ~9 minutes, longer for Seedream Pro); limit it with
`timeout=` or `max_retries`.

## Webhooks and signature verification

Pass `webhook_url` when you create a task. When the task finishes, NexusAPI
sends a POST with the body `{"task_id", "status", "result", "error"}` and a
signature in the `X-Nexus-Timestamp` / `X-Nexus-Signature` headers. Verify the
signature against the **raw** request body:

```python
from fastapi import FastAPI, HTTPException, Request
from nexusapi import NexusClient, WebhookVerificationError

app = FastAPI()
client = NexusClient()

@app.post("/nexus-callback")
async def nexus_callback(request: Request):
    body = await request.body()  # raw bytes, not request.json()
    try:
        event = client.webhooks.unwrap(body, request.headers)
    except WebhookVerificationError:
        raise HTTPException(400, "bad signature")
    if event["status"] == "completed":
        save_result(event["task_id"], event["result"])
    return {"ok": True}
```

`client.webhooks.unwrap` derives the signing secret from the client's API key.
If the service that receives webhooks should not know the API key, fetch the
secret once (`client.webhooks.secret()` → `whsec_…`) and verify with it:

```python
from nexusapi import webhooks

event = webhooks.unwrap(body, request.headers, secret=WEBHOOK_SECRET)
```

Signatures older than 5 minutes are rejected (change it with `tolerance=`), so
an intercepted request cannot be replayed.

After an API key change, webhooks of tasks created with the old key still come
signed with the old key's secret. Save that secret before you revoke the old
key (`client.webhooks.secret()` with the old key, or
`webhooks.secret_from_api_key(old_key)`), and accept both secrets until those
tasks are done:

```python
event = webhooks.unwrap(body, request.headers, secret=[NEW_SECRET, OLD_SECRET])
```

## Features

- **Sync (`NexusClient`) and async (`AsyncNexusClient`)** with the same API:
  use it in scripts or inside FastAPI/aiohttp without blocking the event loop.
- **Automatic retries** on 5xx, 429 and network errors: up to 3 attempts by
  default, with exponential backoff (0.5 s, 1 s, 2 s + jitter). Honors
  `Retry-After` (seconds, HTTP date, `retry-after-ms`) up to 60 s. If the
  server asks to wait longer (for example, a 503 while a model is switched off
  for a few minutes; nothing is charged), the SDK does not retry and raises the
  error at once, with `retry_after` in seconds. Configure with `max_retries=N`.
  Retries are logged to the `nexusapi` logger at INFO level.
- **Automatic Idempotency-Key**: every POST gets an `sdk-<uuid4>` key unless you pass your
  own (8–256 characters). The server binds generations (`/generate`,
  `/v1/images`, `/v1/videos`) to the key, so a retry with the same key after a
  5xx, a timeout or a dropped connection returns the same task and is not
  charged twice. If a retry gets 409 "the first request is still running", the
  SDK waits up to 2 minutes for its response.
- **What to do after an error.** Errors of POST requests carry
  `idempotency_key`; errors with a server response carry `request_id`.
  - Generations: retry with the same `idempotency_key`, not a new one, and the
    server returns the same task. A 504 from `v1.images.generate` carries
    `task_id`, so you can wait for the task with
    `client.tasks.get(err.task_id).wait()`.
  - Chat: the server stores a successful response under the key, and also a
    424 `upstream_outcome_unknown`: the request reached the model, but no
    complete answer came back, and nothing is charged. A retry with the same key
    returns the stored response and does not call the model again; to try again
    after a 424, call with a new `idempotency_key` (or without one: the SDK makes a
    new key). The SDK retries chat 429, 502, 503 and 504 itself, only within the
    first 14 minutes of the call, while the server holds the key lock. It does
    not retry a chat 500: it can come after the model was called, and a retry
    would call it again.
  - A chat stream cannot be retried: the server does not store it.
  - Include `request_id` when you contact support; it finds the request in the
    logs.
- **Long requests**: `POST /generate` waits at least 120 s for a response (some
  models validate input files before answering); `chat.completions` and
  `v1.images.generate` wait at least 600 s (the `timeout=` argument).
- **Waiting for tasks**: `task.wait()` and `client.v1.videos.wait()` ride out
  transient polling errors (network, 429, 5xx). If time runs out, the task keeps
  running: `NexusTimeoutError` carries `.task_id` and `.task`, so wait for it
  again instead of creating a new one. `images.generate` waits up to 600 s by
  default.
- **Every native parameter** goes through `**kwargs`: `webhook_url`,
  `negative_prompt`, `image_urls`, `cfg_scale`, `video_urls` / `audio_urls`
  for Seedance and Wan, `template_key` for templates, and so on. Pass them
  straight to `create()` / `generate()`; each model's parameters are listed at
  [docs.nexusapi.dev/models](https://docs.nexusapi.dev/models/).
- **Typed errors**, all subclasses of `NexusError`:
  - `APIStatusError` for any HTTP error response, with subclasses
    `ValidationError` (400/422), `AuthenticationError` (401), `BillingError`
    (402), `NexusPermissionError` (403), `NotFoundError` (404), `ConflictError`
    (409), `RateLimitError` (429), `InternalServerError` (5xx);
  - `NetworkError` (no response) and its subclass `APITimeoutError`;
  - `APIResponseValidationError` (the response is not JSON or lacks a field),
    `StreamError` (an error inside a stream), `NexusTimeoutError` (gave up
    waiting for a task), `TaskFailedError` (the task failed),
    `WebhookVerificationError`.

  Fields: `status_code`, `headers`, `response_body`, `request_id`, `code`
  (for `TaskFailedError`, the reason code), `type`, `param`, `idempotency_key`,
  `retry_after` (seconds from the `Retry-After` header), and `task_id` for task
  errors.
- **Types**: responses are described in `nexusapi.types` (TypedDicts such as
  `ChatCompletion`, `Video`, `ImagesResponse`); the package passes
  `mypy --strict`. At runtime they are plain dicts.
- **Context manager**: `with NexusClient(...) as c:` /
  `async with AsyncNexusClient(...) as c:` closes the HTTP connection pool.

## Examples

### Webhook instead of polling

```python
task = client.videos.create(
    model="kling-v4",
    prompt="...",
    duration=5,
    webhook_url="https://your-app.com/nexus-callback",
)
# No .wait(): NexusAPI sends a signed POST when the video is ready
return task.id  # store it in your DB and wait for the callback
```

See "Webhooks and signature verification" for checking the signature.

### Video from reference images (Seedance 2.5)

```python
video = client.videos.create(
    model="seedance-2.5",
    prompt="The character from the reference walks along the beach at sunset",
    duration=5,
    image_urls=["https://your-bucket.s3.../character.jpg"],
).wait(timeout=600)
print(video.video_url)
```

Seedance 2.5 has no first or last frame: images are references (`image_urls`,
up to 30), and `start_image_url` / `end_image_url` are rejected with 422.

### Video from a template

A template fixes the prompt, the source video and the settings; you swap in
your images. Reading templates is free, and the request is sent without
your API key.

```python
for t in client.templates.list():
    print(t["key"], t["name"], t["slots"])  # slots: what each image is for, in order

template = client.templates.get("<key from the list>")
task = client.videos.create(
    model=template["defaults"]["model_name"],
    template_key=template["key"],
    image_urls=my_images,  # exactly template["image_count"] HTTPS URLs, in slot order
).wait()
```

Do not pass `prompt`: the template sets it, as well as the duration, the
aspect ratio and the source video.

### Image editing (Nano-Banana Pro)

```python
edited = client.images.generate(
    model="nano-banana-pro",
    prompt="Make the sky more dramatic",
    image_urls=["https://your-bucket.s3.../photo.jpg"],
)
print(edited.image_url)
```

### Reading the result

```python
task = client.videos.create(...).wait()
print(task.video_url)        # video models
print(task.image_url)        # image models (the first of image_urls)
print(task.image_urls)       # image models that return several images
print(task.result)           # the raw result dict
```

### Error handling

```python
from nexusapi import APIStatusError, BillingError, NetworkError, RateLimitError, ValidationError

try:
    task = client.videos.create(model="kling-v4", prompt="...", duration=5).wait()
except BillingError:
    print("Insufficient balance: top up your account")
except RateLimitError:
    print("Key rate limit exceeded: wait a minute")
except ValidationError as e:
    print(f"Invalid parameters: {e}")
except APIStatusError as e:
    print(f"API error {e.status_code}, request_id={e.request_id}")
except NetworkError as e:
    # retry with the same key: the server returns the same task
    print(f"No response; retry with idempotency_key={e.idempotency_key}")
```

### Why a task failed: `error_code`

```python
from nexusapi import REQUEST_ERROR_CODES, TaskFailedError

try:
    task = client.videos.create(model="kling-v4", prompt="...", duration=5).wait()
except TaskFailedError as e:
    # e.code: the reason, one code for all models (nexusapi.ERROR_CODES);
    # e.message: "Task <id> failed: " and the text to show the user
    if e.code in REQUEST_ERROR_CODES:
        print("Change the prompt or the input files:", e.message)
    else:
        print("Temporary failure: try again later")  # a new call gets a new key
```

The money for a failed task is refunded automatically. The same code is in
`task.error_code`, in the webhook's `error_code`, in `error.code` of a `/v1`
video and of a 500 from `v1.images.generate`. The codes and what to do about
each are listed at
[docs.nexusapi.dev/concepts/errors](https://docs.nexusapi.dev/concepts/errors/).
The server may add new codes: treat an unknown one as `unmapped`. A task may
also have no code (`None`): tasks that failed before 13.12.2026 and tasks
failed by hand (by support) do not get one.

### Model catalog

```python
models = client.models.list()
for m in models:
    print(f"{m['id']}: {m['priceRub']} RUB per {m['unit']}")
```

## Scripts

Ready-to-run scripts are in
[examples/](https://github.com/nexusapi-dev/nexusapi-sdk/tree/main/python/examples):
image and video, chat and streaming, error handling with a safe retry, a webhook
receiver, concurrent requests. A check against the live API is in
[smoke/](https://github.com/nexusapi-dev/nexusapi-sdk/tree/main/smoke).

## Documentation

- [docs.nexusapi.dev](https://docs.nexusapi.dev): guides and the model catalog
- [docs.nexusapi.dev/api](https://docs.nexusapi.dev/api/): API reference
- [docs.nexusapi.dev/models](https://docs.nexusapi.dev/models/): parameters of every model

## License

MIT
