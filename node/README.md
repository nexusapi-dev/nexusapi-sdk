# NexusAPI Node.js SDK

The official Node.js / TypeScript SDK for [NexusAPI](https://docs.nexusapi.dev):
one API for video and image generation (Kling, Seedance, Wan, Nano-Banana,
Midjourney and more) and for text models (Claude, GPT) through an
OpenAI-compatible `/v1`.

> Документация на русском — [docs.nexusapi.dev/sdks](https://docs.nexusapi.dev/sdks/).

## Installation

```bash
npm install nexusapi-sdk
```

Requires **Node.js 20+** (uses the built-in `fetch` and WebCrypto). No
dependencies. Works with both `import` and `require` (ESM and CommonJS builds),
and in Deno, Bun and edge runtimes.

Create an API key at [panel.nexusapi.dev](https://panel.nexusapi.dev). The
simplest way to use it is the `NEXUSAPI_API_KEY` environment variable, so the
key never appears in your code.

> The npm package is `nexusapi-sdk` (the name `nexusapi` is taken by another
> project). The Python SDK is `pip install nexusapi-sdk`.

## Quickstart

```ts
import { NexusClient } from "nexusapi-sdk";

const client = new NexusClient(); // key from NEXUSAPI_API_KEY (or { apiKey: "..." })

// Image: generate() polls the task until the result is ready
const img = await client.images.generate({
  model: "nano-banana",
  prompt: "Minimalist coffee shop logo",
  aspect_ratio: "1:1",
});
console.log(img.imageUrl);
// → https://nexusapi-s3.../result.png

// Video: create() returns a Task, wait for it separately
const task = await client.videos.create({
  model: "kling-v4",
  prompt: "A cat playing the piano",
  duration: 5,
  aspect_ratio: "16:9",
});
console.log(`Task ${task.id}, status=${task.status}`);

// Poll until the task finishes (up to 10 minutes)
await task.wait();
console.log(task.videoUrl);
```

## Text models: `chat.completions`

`POST /v1/chat/completions` in the OpenAI format.

```ts
const reply = await client.chat.completions.create({
  model: "claude-sonnet-5",
  messages: [
    { role: "system", content: "Answer briefly." },
    { role: "user", content: "What is idempotency?" },
  ],
  max_tokens: 500,
});
console.log(reply.choices[0].message.content);
console.log(reply.usage); // prompt_tokens, completion_tokens, ...
```

Any OpenAI API field (`temperature`, `tools`, `tool_choice`,
`response_format`, `reasoning_effort`, ...) goes in the same object. Models:
`client.v1.models.list()` or
[docs.nexusapi.dev/models/llm](https://docs.nexusapi.dev/models/llm/).

### Streaming (SSE)

```ts
const stream = await client.chat.completions.create({
  model: "claude-sonnet-5",
  messages: [{ role: "user", content: "Tell me a story" }],
  stream: true,
});
for await (const chunk of stream) {
  process.stdout.write(chunk.choices[0]?.delta?.content ?? "");
}
```

If you only need the result, call `await stream.text()` (the whole text) or
`await stream.finalCompletion()` (a regular `chat.completion` with the text,
tool calls and `usage`). Both read the rest of the stream themselves. You can
also print the reply in a loop and take the result afterwards: chunks already
read are included, and a second call returns the same value. If the stream
ended with an error, the helpers throw it again.

`break` out of the loop or `stream.abort()` closes the connection; after that
the helpers return whatever arrived so far (`finish_reason` is `null`). If the
model could not finish the reply, the server sends an error inside the stream
and the SDK throws `StreamError`; a connection dropped mid-stream throws
`NetworkError`. Cancel a regular (non-stream) request with
`signal: AbortSignal`.

### Vision

```ts
const reply = await client.chat.completions.create({
  model: "gpt-6-sol",
  messages: [{
    role: "user",
    content: [
      { type: "text", text: "What is in this image?" },
      { type: "image_url", image_url: { url: "https://example.com/image.jpg" } },
    ],
  }],
});
```

## OpenAI-compatible images and video: `client.v1`

The native `client.images` and `client.videos` use `POST /generate`. The same
models are available in the OpenAI Images / Videos format through `client.v1`:

```ts
// Models available to your key (GET /v1/models, requires a key)
const ids = (await client.v1.models.list()).map((m) => m.id);

// Image: the server waits for the result (up to 180 s, Seedream Pro up to 540 s)
const img = await client.v1.images.generate({ model: "nano-banana", prompt: "A cat", size: "1024x1024" });
console.log(img.data[0].url);

// Video: create() returns the video object right away, then wait for it
let video = await client.v1.videos.create({ model: "kling-v4", prompt: "A cat", seconds: 5 });
video = await client.v1.videos.wait(video, 600_000); // or retrieve(video.id)
console.log(video.url);
```

`client.v1.chat` is the same object as `client.chat`.

## Client options

```ts
const client = new NexusClient({
  apiKey: "...",                        // default: NEXUSAPI_API_KEY
  baseUrl: "https://nexusapi.dev",      // default: NEXUSAPI_BASE_URL
  timeoutMs: 60_000,
  maxRetries: 2,                        // retries on 429/5xx/network errors
  defaultHeaders: { "X-Team": "media" },
  fetch: customFetch,                   // proxy, undici Agent, tests
});

// One-off options: a copy of the client
await client.withOptions({ maxRetries: 0, defaultHeaders: { "X-Trace": "abc" } }).tasks.get(taskId);

// Or per-call options: the second argument of resource methods
// (task.wait / v1.videos.wait take { timeoutMs, pollIntervalMs, signal })
await client.videos.create(
  { model: "kling-v4", prompt: "…", duration: 5 },
  { signal: controller.signal, timeoutMs: 120_000, maxRetries: 1, headers: { "X-Trace": "abc" } },
);
```

The client `timeoutMs` limits a single attempt (including reading the
response); for `POST /generate` it is at least 120 s, for chat and `v1.images`
at least 600 s. A per-call `timeoutMs` limits the whole call, retries included.
Without it, `v1.images.generate` can wait longer than 180 s when it retries a
504 (up to ~9 minutes); limit it with `timeoutMs` or `maxRetries`.

Pass your own idempotency key in the params (`idempotencyKey`) or as the
`Idempotency-Key` header of the call; the SDK uses it for every retry.

> **ESM and CommonJS.** The package ships both builds. If one process loads it
> through both `import` and `require`, you get two copies of the classes, and
> `instanceof` against the other copy's class returns `false`. Stick to one way
> of importing or check `err.name`.

## Webhooks and signature verification

Pass `webhook_url` when you create a task. When the task finishes, NexusAPI
sends a POST with the body `{ task_id, status, result, error }` and a signature
in the `X-Nexus-Timestamp` / `X-Nexus-Signature` headers. Verify the signature
against the **raw** request body:

```ts
import express from "express";
import { NexusClient, WebhookVerificationError } from "nexusapi-sdk";

const client = new NexusClient();
const app = express();

app.post("/nexus-callback", express.raw({ type: "application/json" }), async (req, res) => {
  try {
    const event = await client.webhooks.unwrap(req.body, req.headers);
    if (event.status === "completed") await saveResult(event.task_id, event.result);
    res.sendStatus(200);
  } catch (e) {
    if (e instanceof WebhookVerificationError) return res.sendStatus(400);
    throw e;
  }
});
```

`client.webhooks.unwrap` derives the signing secret from the client's API key.
If the service that receives webhooks should not know the API key, fetch the
secret once (`await client.webhooks.secret()` → `whsec_…`) and verify with it:

```ts
import { unwrapWebhook } from "nexusapi-sdk";

const event = await unwrapWebhook(rawBody, request.headers, process.env.NEXUS_WEBHOOK_SECRET!);
```

Signatures older than 5 minutes are rejected (change it with
`toleranceSeconds`), so an intercepted request cannot be replayed.

After an API key change, webhooks of tasks created with the old key still come
signed with the old key's secret. Save that secret before you revoke the old
key (`client.webhooks.secret()` with the old key, or
`webhookSecretFromApiKey(oldKey)`), and accept both secrets until those tasks
are done:

```ts
const event = await unwrapWebhook(rawBody, request.headers, [NEW_SECRET, OLD_SECRET]);
// or: client.webhooks.unwrap(rawBody, request.headers, { secret: [NEW_SECRET, OLD_SECRET] })
```

## Features

- **Automatic retries** on 5xx, 429 and network errors: up to 3 attempts by
  default, with exponential backoff (0.5 s, 1 s, 2 s + jitter). Honors
  `Retry-After` (seconds, HTTP date, `retry-after-ms`) up to 60 s. If the
  server asks to wait longer (for example, a 503 while a model is switched off
  for a few minutes; nothing is charged), the SDK does not retry and throws the
  error at once, with `retryAfterMs`. Configure with `maxRetries: N` in the
  client options. `signal` cancels the pause between retries.
- **Automatic Idempotency-Key**: every POST gets an `sdk-<uuid4>` key unless you pass your
  own (8–256 printable ASCII characters). The server binds generations
  (`/generate`, `/v1/images`, `/v1/videos`) to the key, so a retry with the same
  key after a 5xx, a timeout or a dropped connection returns the same task and
  is not charged twice. If a retry gets 409 "the first request is still
  running", the SDK waits up to 2 minutes for its response.
- **What to do after an error.** Errors of POST requests carry
  `idempotencyKey`; errors with a server response carry `requestId`.
  - Generations: retry with the same `idempotencyKey`, not a new one, and the
    server returns the same task. A 504 from `v1.images.generate` carries
    `taskId`, so you can wait for the task with
    `(await client.tasks.get(err.taskId)).wait()`.
  - Chat: the server stores a successful response under the key, and also a
    424 `upstream_outcome_unknown`: the request reached the model, but no
    complete answer came back, and nothing is charged. A retry with the same key
    returns the stored response and does not call the model again; to try again
    after a 424, call with a new `idempotencyKey` (or without one: the SDK makes a
    new key). The SDK retries chat 429, 502, 503 and 504 itself, only within the
    first 14 minutes of the call, while the server holds the key lock. It does
    not retry a chat 500: it can come after the model was called, and a retry
    would call it again.
  - A chat stream cannot be retried: the server does not store it.
  - Include `requestId` when you contact support; it finds the request in the
    logs.
- **Timeouts**: see "Client options". The client timeout is per attempt; a
  per-call `timeoutMs` covers the whole call. A timeout throws `APITimeoutError`.
- **Waiting for tasks**: `task.wait()` and `client.v1.videos.wait()` ride out
  transient polling errors (network, 429, 5xx) and accept
  `{ timeoutMs, pollIntervalMs, signal }`. If time runs out, the task keeps
  running: `TaskTimeoutError` carries `.taskId` and `.task`, so wait for it again
  instead of creating a new one. `images.generate` waits up to 600 s by default.
- **The key stays out of logs**: `console.log(client)` and
  `JSON.stringify(task)` do not show the API key.
- **The Node fetch limit**: the built-in `fetch` waits at most 300 s for
  response headers (`APITimeoutError`). For generations that can take longer
  (Seedream Pro, for example) use the native `client.images.generate` (it polls
  the task) or a chat stream, or pass your own `fetch` with an undici
  `Agent({ headersTimeout: 0 })`.
- **Every native parameter** (`webhook_url`, `negative_prompt`, `image_urls`,
  `cfg_scale`, `video_urls` / `audio_urls` for Seedance and Wan, `template_key`
  for templates, and so on) goes straight into `create()` / `generate()` as a
  regular field; each model's parameters are listed at
  [docs.nexusapi.dev/models](https://docs.nexusapi.dev/models/).
- **Typed errors**, all subclasses of `NexusError`:
  - `APIStatusError` for any HTTP error response, with subclasses
    `ValidationError` (400/422), `AuthenticationError` (401), `BillingError`
    (402), `PermissionError` (403), `NotFoundError` (404), `ConflictError`
    (409), `RateLimitError` (429), `InternalServerError` (5xx);
  - `NetworkError` (no response, the reason is in `.cause`) and its subclass
    `APITimeoutError`;
  - `APIResponseValidationError`, `StreamError`, `TaskTimeoutError`,
    `TaskFailedError`, `WebhookVerificationError`.

  Fields: `status`, `headers`, `responseBody`, `requestId`, `code` (for
  `TaskFailedError`, the reason code), `type`, `param`, `idempotencyKey`,
  `retryAfterMs` (the `Retry-After` header, ms), and `taskId` for task errors.
- **TypeScript-first**: full types for every method, checked with
  arethetypeswrong for both `import` and `require`.
- **Zero dependencies**: only the built-in `fetch` and WebCrypto.

## Examples

### Webhook instead of polling

```ts
const task = await client.videos.create({
  model: "kling-v4",
  prompt: "...",
  duration: 5,
  webhook_url: "https://your-app.com/nexus-callback",
});
// No .wait(): NexusAPI sends a signed POST when the video is ready
return task.id;  // store it in your DB and wait for the callback
```

See "Webhooks and signature verification" for checking the signature.

### Video from reference images (Seedance 2.5)

```ts
const video = await client.videos.create({
  model: "seedance-2.5",
  prompt: "The character from the reference walks along the beach at sunset",
  duration: 5,
  image_urls: ["https://your-bucket.s3.../character.jpg"],
});
await video.wait();
console.log(video.videoUrl);
```

Seedance 2.5 has no first or last frame: images are references (`image_urls`,
up to 30), and `start_image_url` / `end_image_url` are rejected with 422.

### Video from a template

A template fixes the prompt, the source video and the settings; you swap in
your images. Reading templates is free, and the request is sent without
your API key.

```ts
for (const t of await client.templates.list()) {
  console.log(t.key, t.name, t.slots); // slots: what each image is for, in order
}

const template = await client.templates.get("<key from the list>");
const task = await client.videos.create({
  model: template.defaults.model_name,
  template_key: template.key,
  image_urls: myImages, // exactly template.image_count HTTPS URLs, in slot order
});
await task.wait();
```

Do not pass `prompt`: the template sets it, as well as the duration, the
aspect ratio and the source video.

### Image editing (Nano-Banana Pro)

```ts
const edited = await client.images.generate({
  model: "nano-banana-pro",
  prompt: "Make the sky more dramatic",
  image_urls: ["https://your-bucket.s3.../photo.jpg"],
});
console.log(edited.imageUrl);
```

### Reading the result

```ts
const task = await client.videos.create({ ... });
await task.wait();
console.log(task.videoUrl);       // video models
console.log(task.imageUrl);       // image models (the first of imageUrls)
console.log(task.imageUrls);      // image models that return several images
console.log(task.result);         // the raw result object
```

### Error handling

```ts
import {
  APIStatusError,
  BillingError,
  NetworkError,
  RateLimitError,
  ValidationError,
} from "nexusapi-sdk";

try {
  const task = await client.videos.create({ ... });
  await task.wait();
} catch (e) {
  if (e instanceof BillingError) {
    console.error("Insufficient balance");
  } else if (e instanceof RateLimitError) {
    console.error("Key rate limit exceeded");
  } else if (e instanceof ValidationError) {
    console.error("Invalid parameters:", e.message);
  } else if (e instanceof APIStatusError) {
    console.error(`API error ${e.status}, requestId=${e.requestId}`);
  } else if (e instanceof NetworkError) {
    // retry with the same key: the server returns the same task
    console.error(`No response; retry with idempotencyKey=${e.idempotencyKey}`);
  } else {
    throw e;
  }
}
```

### Why a task failed: `errorCode`

```ts
import { REQUEST_ERROR_CODES, TaskFailedError } from "nexusapi-sdk";

try {
  const task = await client.videos.create({ model: "kling-v4", prompt: "...", duration: 5 });
  await task.wait();
} catch (e) {
  if (!(e instanceof TaskFailedError)) throw e;
  // e.code: the reason, one code for all models (ERROR_CODES);
  // e.message: "Task <id> failed: " and the text to show the user
  if (e.code && REQUEST_ERROR_CODES.has(e.code)) {
    console.error("Change the prompt or the input files:", e.message);
  } else {
    console.error("Temporary failure: try again later"); // a new call gets a new key
  }
}
```

The money for a failed task is refunded automatically. The same code is in
`task.errorCode`, in the webhook's `error_code`, in `error.code` of a `/v1`
video and of a 500 from `v1.images.generate`. The codes and what to do about
each are listed at
[docs.nexusapi.dev/concepts/errors](https://docs.nexusapi.dev/concepts/errors/).
The server may add new codes: treat an unknown one as `unmapped`
(`isKnownErrorCode(code)` tells whether this SDK version knows it). A task may
also have no code (`undefined`): tasks that failed before 13.12.2026 and tasks
failed by hand (by support) do not get one.

### Model catalog

```ts
const models = await client.models.list();
for (const m of models) {
  console.log(`${m.id}: ${m.priceRub} RUB per ${m.unit}`);
}
```

## Scripts

TypeScript scripts are in
[examples/](https://github.com/nexusapi-dev/nexusapi-sdk/tree/main/node/examples):
image and video, chat and streaming, error handling with a safe retry, a webhook
receiver. From a clone of the repository: `cd node && npm ci && npm run build`,
then `npx tsx examples/chat-stream.ts`. A check against the live API is in
[smoke/](https://github.com/nexusapi-dev/nexusapi-sdk/tree/main/smoke).

## Documentation

- [docs.nexusapi.dev](https://docs.nexusapi.dev): guides and the model catalog
- [docs.nexusapi.dev/api](https://docs.nexusapi.dev/api/): API reference
- [docs.nexusapi.dev/models](https://docs.nexusapi.dev/models/): parameters of every model

## License

MIT
