# NexusAPI SDKs

Official client libraries for [NexusAPI](https://docs.nexusapi.dev), one API for
video and image generation (Kling, Seedance, Wan, Nano-Banana, Midjourney and
more) and for text models (Claude, GPT).

> Документация на русском — [docs.nexusapi.dev/sdks](https://docs.nexusapi.dev/sdks/).

[![CI](https://github.com/nexusapi-dev/nexusapi-sdk/actions/workflows/ci.yml/badge.svg)](https://github.com/nexusapi-dev/nexusapi-sdk/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

| Language | Package | Directory | Install |
|---|---|---|---|
| Python 3.10+ | [![PyPI](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fpypi.org%2Fpypi%2Fnexusapi-sdk%2Fjson&query=%24.info.version&prefix=v&label=pypi)](https://pypi.org/project/nexusapi-sdk/) | [`python/`](python/) | `pip install nexusapi-sdk` |
| Node.js 20+ / TypeScript | [![npm](https://img.shields.io/npm/v/nexusapi-sdk)](https://www.npmjs.com/package/nexusapi-sdk) | [`node/`](node/) | `npm install nexusapi-sdk` |

Both SDKs support:

- the native API (`POST /generate`, `GET /tasks/{id}`, `GET /public/models`,
  `GET /public/templates`): `client.videos.create(...)`,
  `client.images.generate(...)`, `task.wait()`, `client.templates.list()`;
- the OpenAI-compatible `/v1`: `client.chat.completions.create(...)` (including
  SSE streaming), `client.v1.models.list()`, `client.v1.images.generate(...)`,
  `client.v1.videos.create(...)` / `retrieve` / `wait`;
- retries on 429/5xx/network errors with an automatic `Idempotency-Key`, so a
  retry never creates a second task or a second charge;
- webhook signature verification (`client.webhooks.unwrap`), also with several
  secrets after an API key change;
- typed errors with `request_id` (`BillingError`, `RateLimitError`,
  `ValidationError`, ...) and typed responses; a failed task carries its
  reason code (`error_code`), the same for all models;
- configuration through the `NEXUSAPI_API_KEY` / `NEXUSAPI_BASE_URL`
  environment variables.

```python
from nexusapi import NexusClient

with NexusClient() as client:  # key from NEXUSAPI_API_KEY
    reply = client.chat.completions.create(
        model="claude-sonnet-5",
        messages=[{"role": "user", "content": "Hi!"}],
    )
    print(reply["choices"][0]["message"]["content"])
```

```ts
import { NexusClient } from "nexusapi-sdk";

const client = new NexusClient(); // key from NEXUSAPI_API_KEY
const task = await client.videos.create({ model: "kling-v4", prompt: "A cat playing the piano", duration: 5 });
await task.wait();
console.log(task.videoUrl);
```

Create an API key at [panel.nexusapi.dev](https://panel.nexusapi.dev). Each
package README has the details and more examples.

## Documentation

- [docs.nexusapi.dev/sdks](https://docs.nexusapi.dev/sdks/): the SDKs
- [docs.nexusapi.dev/openai-compat](https://docs.nexusapi.dev/openai-compat/): the OpenAI-compatible `/v1`
- [docs.nexusapi.dev/models](https://docs.nexusapi.dev/models/): models and their parameters
- [docs.nexusapi.dev/api](https://docs.nexusapi.dev/api/): API reference
- [CHANGELOG.md](CHANGELOG.md): release history

## Development

```bash
# Python
cd python && python -m pip install -e ".[test]" && python -m pytest
pip install "ruff==0.17.6" && ruff check .   # lint, from the repository root

# Node
cd node && npm ci && npm test
```

The tests never touch the network: HTTP is mocked. A check against the live
API is in [smoke/](smoke/README.md). Examples: [python/examples](python/examples),
[node/examples](node/examples). Releasing is described in
[RELEASING.md](RELEASING.md), reporting vulnerabilities in
[SECURITY.md](SECURITY.md).

The Python client is split into modules: `_client.py` (the clients and request
sending), `resources/` (`videos`, `images`, `chat`, `v1`, ...), `_tasks.py`
(`Task` and waiting), `_streaming.py` (SSE), `_http.py` (errors and retries).
`nexusapi.client` keeps the old import paths working.

## Supported versions

| | Supported | Tested in CI |
|---|---|---|
| Python | 3.10+ | 3.10–3.14 |
| Node.js | 20+ (ESM and CommonJS) | 20, 22, 24, 26 |

A runtime version is dropped in the next minor SDK release after its community
support ends (Python 3.10 and Node 20 are the next candidates). Security fixes
are released for the latest minor version.

## License

[MIT](LICENSE)
