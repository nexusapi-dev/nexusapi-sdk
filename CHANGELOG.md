# Changelog

The Python (`nexusapi-sdk` on PyPI) and Node (`nexusapi-sdk` on npm) SDKs are
released together with the same version numbers. [SemVer](https://semver.org/).

## 0.7.0 — 2026-12-13

Backward compatible with 0.6.x.

Added:

- The reason a task failed, one code for all models (the API returns it since
  13.12.2026): `Task.error_code` (Node: `task.errorCode`), `error_code` in the
  webhook event, `TaskFailedError.code` from `task.wait()` and
  `v1.videos.wait()`. A 500 from `v1.images.generate` already had it in
  `code`.
- `ERROR_CODES` (the codes this version knows) and `REQUEST_ERROR_CODES` (the
  cause is in the request: moderation, copyright, the input file or link, the
  parameters; change the request before trying again). The code is a string,
  not a closed enum: the server may add new codes, treat an unknown one as
  `unmapped`. Node also exports `isKnownErrorCode(code)` and the types
  `ErrorCode` and `KnownErrorCode`.
- `TaskFailedError.response_body` (Node: `responseBody`) has `error_code`.

## 0.6.0 — 2026-12-11

Backward compatible with 0.5.x: existing calls work without changes. One
behavior change: a long `Retry-After` is no longer retried (see "Changed").

Added:

- Video templates: `client.templates.list()` and `client.templates.get(key)`
  (`GET /public/templates`, free, sent without the API key) with the
  `TemplateInfo` type. A
  template fixes the prompt, the source video and the settings; run one with
  `videos.create(model=..., template_key=..., image_urls=[...])`.
- `prompt` is optional in `videos.create` and `v1.videos.create` (in Node,
  `prompt?: string`), so a run from a template works: the server rejects any
  `prompt` other than the template's own, which it does not disclose. When
  `prompt` is not passed, the SDK does not send the field.
- Webhooks: `secret` accepts several secrets, `secret=[NEW, OLD]` (Node:
  `[NEW, OLD]` or `{ secret: [NEW, OLD] }`); the signature must match any one.
  After an API key change, webhooks of tasks created with the old key still
  come signed with the old key's secret.
- Errors have `retry_after` (Python, seconds) / `retryAfterMs` (Node): the
  response's `Retry-After`.

Changed:

- A retryable response whose `Retry-After` is longer than 60 s is not
  retried: the error is raised at once with `retry_after` / `retryAfterMs`.
  The server answers so, for example, with a 503 when a model is switched off
  and more than a minute of the pause (up to 5 minutes) is left; nothing is
  charged. Before, the SDK ignored such a
  header and retried within a couple of seconds, which failed the same way.
  A `Retry-After` up to 60 s is waited out as before.
- README: the Seedance 2.5 example uses reference images (`image_urls`);
  `start_image_url` is rejected for that model. New sections: video templates
  and webhooks after an API key change.
- Docstrings: `input_reference` of `v1.videos.create` (Seedance 2.0 and 2.5
  take reference images, a model without a first frame answers 400), unknown
  `/v1/videos` parameters are rejected before any charge (400
  `unknown_parameter`, or 422 for models with a strict schema);
  `POST /generate` can take about 100 s to respond.
- The smoke test also checks the template list (free).

## 0.5.2 — 2026-11-30

No changes to the public API; upgrading from 0.5.1 needs no code changes.

Changed:

- Chat retries 503 (with the same idempotency key, within the chat retry
  window). The server now answers 503 only when the request did not reach the
  model provider or the provider rejected it, so nothing is charged and the
  retry is safe. When the request reached the provider and no complete answer
  came back, the server answers 424 `upstream_outcome_unknown` and stores it
  under the key; the SDK does not retry it.
- The descriptions of chat retries (README, errors, the `idempotency_key` /
  `idempotencyKey` parameter) match the server: it stores a successful chat
  response and a 424; a retry after a 500 may call the model again. The README
  says the automatic key is `sdk-<uuid4>` (it said UUID v4).
- Code comments and docstrings are in English, including the JSDoc in the
  published `.d.ts` files that IDEs show on hover. The code itself is
  unchanged.

## 0.5.1 — 2026-11-29

No changes to the public API; upgrading from 0.5.0 needs no code changes.

Changed:

- Python: `client.py` (2,226 lines) is split into modules: `_client.py` (the
  clients and request sending), `resources/` (`videos`, `images`, `chat`, `v1`
  and the other resources), `_tasks.py`, `_streaming.py`, `_http.py`. Imports
  `from nexusapi import ...` and `from nexusapi.client import ...` work as
  before.
- The repository and package READMEs are in English; the Russian
  documentation is at [docs.nexusapi.dev/sdks](https://docs.nexusapi.dev/sdks/).
- README, examples and docstrings use `kling-v4` instead of `veo-3-fast`,
  which is no longer in the catalog. Examples the API would reject are fixed:
  image-to-video now uses Seedance with `start_image_url`, image editing
  passes `image_urls`.
- CI lints the Python code with ruff (pinned version, settings in
  `ruff.toml`); annotations use the Python 3.10 syntax (`X | None`).
- The CHANGELOG and RELEASING.md are in English.
- The publishing workflows use current versions of the GitHub Actions
  (checkout 7, setup-python 7, setup-node 7, upload-artifact 7,
  download-artifact 8).

## 0.5.0 — 2026-11-28

Added (backward compatible with 0.4.0):

- Chat stream helpers: `stream.text()` returns the whole reply text;
  `stream.final_completion()` / `stream.finalCompletion()` returns a regular
  `chat.completion` response, assembled by the same rules the server uses for
  a regular response: text, reasoning, refusal, logprobs, tool calls
  (arguments joined from chunks), `finish_reason` and `usage`. They include
  chunks already read in a loop; a second call returns the same result; a
  stream error is raised again.
- Examples: `python/examples/` and `node/examples/` (image and video, chat and
  streaming, error handling with a retry by key, receiving webhooks,
  concurrent requests). CI type-checks them.
- A smoke test against the live API: `smoke/` (free checks, and paid ones for
  about 1 ₽ with `--paid`).
- GitHub Releases are created automatically on publishing, with notes from
  the CHANGELOG and the package files.
- The webhook examples withstand truncated and slow requests and limit the
  body size.

Changed:

- The server now holds the Idempotency-Key lock for 15 minutes (was 10), so
  the chat retry window is extended to 14 minutes (was 9).

Fixed:

- A chat retry could go out after the window closed: only the time of the
  decision was checked, not the pause before the retry (Retry-After up to
  60 s). Now the retry itself has to fall inside the window.
- Node: call deadlines and the retry window use a monotonic clock
  (`performance.now()`), so changing the system time does not shift them.

## 0.4.0 — 2026-11-28

### Migrating from 0.3.x

- **Python ≥ 3.10, Node.js ≥ 20.** Python 3.9 and Node 18 are no longer
  supported (community support for both has ended).
- **Python, types:** `/v1` and `models.list()` responses are described with
  TypedDict (`nexusapi.types`). At runtime they are the same dicts, but
  mypy/pyright now report an error when you:
  - pass a response where `dict[str, Any]` / `list[dict[str, Any]]` is
    expected;
  - use `[...]` on a field that is not in the TypedDict (`.get()` works);
  - write `url: str = video["url"]`: the field is `Optional[str]`.

  Use the types from `nexusapi.types`, `Mapping[str, Any]` or `.get()`.
- **`api_key=""`** is an error, as before; the key from `NEXUSAPI_API_KEY` is
  used only when `api_key` is not passed (None).
- **Retries:** the server now binds the Idempotency-Key to the task, so the
  SDK retries with the same key what it did not retry before: 502/503/504 and
  dropped connections for `v1.images.generate`, 502/504 and dropped
  connections for chat (only in the first 9 minutes of the call). This does
  not charge the balance twice. Chat no longer retries 503: such a retry sent
  the request to the paid model provider again. 500 is not retried for chat
  and `v1.images`.
- **Timeouts:** an explicit `timeout=` / `timeoutMs` on a method is now the
  total limit for the call, retries included; the client timeout applies to
  a single attempt.
- The error hierarchy is extended but compatible: everything is still a
  `NexusError`, and HTTP errors are now also `APIStatusError`.

### Added

- The API key and base URL from the `NEXUSAPI_API_KEY` and
  `NEXUSAPI_BASE_URL` environment variables: `NexusClient()` with no
  arguments.
- `default_headers` / `defaultHeaders`; Python: `http_client=` (your own
  httpx client: proxies, TLS, limits).
- `with_options(...)` / `withOptions(...)`: a copy of the client with a
  different timeout, number of retries and headers. Node: a second argument
  `{ signal, timeoutMs, maxRetries, headers }` on every method.
- Errors: `APIStatusError` (the base of HTTP errors), `InternalServerError`
  (5xx), `APITimeoutError` (a subclass of `NetworkError`),
  `WebhookVerificationError`; the fields `request_id` / `requestId` (from
  `X-Request-Id`), `code`, `type`, `param`; on a 504 from `/v1/images`,
  `task_id` / `taskId` of the task that is still running.
- Webhooks: verification of the `X-Nexus-Signature` signature (HMAC-SHA256 +
  timestamp): `client.webhooks.unwrap(body, headers)`,
  `client.webhooks.secret()`, and the standalone functions
  `nexusapi.webhooks.unwrap/verify_signature` (Python) and
  `unwrapWebhook/verifyWebhookSignature/webhookSecretFromApiKey` (Node).
- Python: response types in `nexusapi.types`, the package passes
  `mypy --strict`; `Task` can be pickled (without the client); the
  User-Agent includes the Python version.
- Node: ESM and CommonJS builds (`require("nexusapi-sdk")`), checked with
  arethetypeswrong and publint; works in browsers and edge runtimes without
  `node:` imports; the User-Agent includes the Node version.

## 0.3.1 — 2026-11-28

Reliability fixes from an audit; the 0.3.0 public interface is unchanged.

Money and tasks:
- If the SDK's own retry gets a 409 "the first request with this key is still
  running", the SDK waits for its saved response (up to 2 minutes) instead of
  raising `ConflictError`. Before, a slow `POST /generate` could leave the
  user with a paid task and no task_id.
- `POST /generate` and `/v1/videos` wait at least 120 s for a response (some
  models check input files for up to 90 s before responding), not 60.
- `images.generate` waits up to 600 s by default (Seedream Pro takes up to
  540 s).
- `task.wait()` and `v1.videos.wait()` ride out temporary polling errors
  (network, 429, 5xx); waiting errors carry `task_id`/`task` (`taskId`/`task`
  in Node), so the task can be awaited instead of created again.
- Error messages no longer promise a safe retry where the server does not
  save the response (5xx, chat streaming).

Reliability:
- Retry-After: seconds, an HTTP date and `retry-after-ms`; negative,
  infinite and over-60-s values are ignored (before, Python crashed on `-1`,
  and `3600` meant an hour of waiting).
- A response that is not JSON (for example, a proxy's HTML page) or has no
  `task_id` raises the new `APIResponseValidationError` instead of
  `JSONDecodeError` / `KeyError` / `SyntaxError`.
- Error parsing does not crash on non-standard bodies, the message is cut to
  500 characters; errors have `headers`.
- The task id is escaped in the URL (`tasks.get`).
- Checks before sending: the `idempotency_key` length (8–256), `base_url`
  must be http(s); a `base_url` ending in `/v1` is fixed with a warning.
- Python: `with NexusClient(...) as c` is typed; retries are logged at INFO;
  task properties do not crash on a non-dict result; `audio_url`/`audio_urls`.
- Node: `timeoutMs` and `signal` cover reading the response body and the
  pauses between retries; the API key is hidden from
  `console.log`/`util.inspect`; `JSON.stringify(task)` works; `NetworkError`
  has `cause`; the idempotency key needs no static `node:crypto` (builds for
  browsers and edge runtimes); `signal` no longer ends up in the request body
  of `v1.images`/`v1.videos`; `task.wait({ timeoutMs, pollIntervalMs, signal })`;
  `audioUrl`/`audioUrls`.

Release process:
- Publishing runs the full CI and checks that the tag is on `main`; building
  the npm package is separated from the job that has publishing rights;
  Actions are pinned by SHA.
- Python: the license in the PEP 639 format, `httpx < 1`, the 3.14
  classifier.

## 0.3.0

Added (backward compatible with 0.2.0):

- `client.chat.completions.create(...)`: `POST /v1/chat/completions`, the
  response in the OpenAI format; `stream=True` / `stream: true` gives an SSE
  stream of chunks (`Stream` / `AsyncStream` in Python, `Stream` in Node).
- `client.v1`: the OpenAI-compatible endpoints `v1.models.list()`
  (`GET /v1/models`), `v1.images.generate(...)` (`POST /v1/images/generations`),
  `v1.videos.create(...)`, `v1.videos.retrieve(id)`, `v1.videos.wait(video)`.
  `client.v1.chat` is the same object as `client.chat`.
- The errors `ConflictError` (409: a request with this `Idempotency-Key` is
  still running) and `StreamError` (an error sent by the server inside the
  stream).
- Python: a `py.typed` file; Node: exports of `VERSION` and of the chat and
  `/v1` types.

Changed:

- Chat and `v1.images.generate` wait at least 600 s for a response
  (configurable with `timeout=` / `timeoutMs`); connecting uses the regular
  client timeout.
- For these long requests, 500/502/504 responses are not retried: the task
  on the server may already have started, and a retry would pay for it a
  second time. 429 and 503 are retried as before.
- Chat streaming: `Idempotency-Key` is sent only when passed explicitly; a
  retry happens only if the request did not reach the server. Long requests
  (chat, `v1.images.generate`) are not retried either after a dropped
  connection on a request already sent: `NetworkError` carries
  `idempotency_key` / `idempotencyKey`, and a retry with it returns the result
  without a second charge.
- All errors have the request's `idempotency_key` / `idempotencyKey`.
- Node: the idempotency key is generated with `node:crypto`, not the global
  `crypto`, which Node 18 enables only behind a flag.
- Node: the text of a non-JSON error response (for example, from a proxy) is
  included in the exception message. Python: `httpx.RemoteProtocolError` and
  other transport errors are wrapped in `NetworkError`.
- Node: the `ModelInfo` type describes the current catalog
  (`kind: "llm" | "audio"`, per-token prices, `pricingOptions`), `TaskStatus`
  includes `"queued"`; an empty successful response body no longer breaks JSON
  parsing.

## 0.2.0

- Python: the async client `AsyncNexusClient`.
- Retries on 429/5xx/network errors with exponential backoff and
  `Retry-After`.
- An automatic `Idempotency-Key` (`sdk-<uuid>`) for every POST.
- Tests with mocks.

## 0.1.0

- First release: `videos.create`, `images.generate`, `tasks.get`,
  `models.list`, `Task.wait()`.
