# Smoke test against the live API

The SDK unit tests run against mocked responses. This test checks the
repository's current code against the real API: before a release or after
changes on the server.

```bash
export NEXUSAPI_API_KEY=...   # a key from panel.nexusapi.dev; the scripts never print it

# Python, from the repository root
pip install httpx
python smoke/python_smoke.py          # free
python smoke/python_smoke.py --paid   # + paid checks, about 1 ₽

# Node
(cd node && npm ci && npm run build)
node smoke/node_smoke.mjs
node smoke/node_smoke.mjs --paid
```

| Check | Cost |
|---|---|
| Model catalog, the key and `/v1/models` | free |
| Video templates: the list and one template by key | free |
| The webhook secret matches the one the SDK derives | free |
| 404 for an unknown task and model, the error has `request_id` | free |
| Chat `gpt-6-luna`, a regular response and a stream (`--paid`) | under 0.01 ₽ |
| Image `nano-banana`, and a retry with the same key returns the same task (`--paid`) | 0.8 ₽ |

Set `NEXUSAPI_BASE_URL` to use a different API address. Exit code 0 means all
checks passed.
