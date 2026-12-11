"""0.6.0: runs from a template without a prompt, client.templates, several webhook
secrets, a long Retry-After is raised at once with retry_after."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from nexusapi import (
    AsyncNexusClient,
    InternalServerError,
    NexusClient,
    NotFoundError,
    RateLimitError,
    WebhookVerificationError,
    webhooks,
)

Handler = Callable[[httpx.Request], httpx.Response]
TEMPLATE = {
    "key": "tpl-dance-v2",
    "name": "Dance",
    "description": "",
    "source_id": "dance",
    "image_count": 2,
    "slots": ["@image1: person", "@image2: background"],
    "defaults": {
        "model_name": "nexus-genjutsu", "mode": "object_swap", "duration": 8,
        "resolution": "720p", "aspect_ratio": "9:16", "generate_audio": True,
        "video_urls": ["https://media.test/src.mp4"],
        "image_urls": ["https://media.test/a.jpg", "https://media.test/b.jpg"],
        "audio_urls": [],
    },
}


def _client(handler: Handler, **kw: Any) -> NexusClient:
    return NexusClient(api_key="k", base_url="https://api.test", transport=httpx.MockTransport(handler), **kw)


def _aclient(handler: Handler, **kw: Any) -> AsyncNexusClient:
    return AsyncNexusClient(api_key="k", base_url="https://api.test", transport=httpx.MockTransport(handler), **kw)


@pytest.fixture
def sleeps(monkeypatch):
    calls: list[float] = []
    monkeypatch.setattr(time, "sleep", lambda s: calls.append(s))

    async def fake_sleep(s):
        calls.append(s)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return calls


# ============================================================
# A run from a template: no prompt in the body
# ============================================================


def test_videos_create_from_template_sends_no_prompt():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(202, json={"task_id": "t-1"})

    task = _client(handler).videos.create(
        model="nexus-genjutsu", template_key="tpl-dance-v2",
        image_urls=["https://my.test/me.jpg", "https://my.test/bg.jpg"],
    )
    assert task.id == "t-1"
    assert bodies[0] == {"params": {
        "model_name": "nexus-genjutsu", "template_key": "tpl-dance-v2",
        "image_urls": ["https://my.test/me.jpg", "https://my.test/bg.jpg"],
    }}


def test_videos_create_with_prompt_still_sends_it():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(202, json={"task_id": "t-1"})

    _client(handler).videos.create(model="kling-v4", prompt="a cat", duration=5)
    assert bodies[0]["params"] == {"model_name": "kling-v4", "prompt": "a cat", "duration": 5}


@pytest.mark.asyncio
async def test_async_videos_create_from_template_sends_no_prompt():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(202, json={"task_id": "t-1"})

    async with _aclient(handler) as client:
        await client.videos.create(model="nexus-genjutsu", template_key="tpl-dance-v2")
    assert "prompt" not in bodies[0]["params"]


def test_v1_videos_create_from_template_sends_no_prompt():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "v-1", "status": "queued"})

    _client(handler).v1.videos.create(model="nexus-genjutsu", template_key="tpl-dance-v2")
    assert bodies[0] == {"model": "nexus-genjutsu", "template_key": "tpl-dance-v2"}


@pytest.mark.asyncio
async def test_async_v1_videos_create_from_template_sends_no_prompt():
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "v-1", "status": "queued"})

    async with _aclient(handler) as client:
        await client.v1.videos.create(model="nexus-genjutsu", template_key="tpl-dance-v2")
    assert bodies[0] == {"model": "nexus-genjutsu", "template_key": "tpl-dance-v2"}


# ============================================================
# client.templates
# ============================================================


def test_templates_list_and_get_without_key():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/public/templates":
            return httpx.Response(200, json=[TEMPLATE])
        return httpx.Response(200, json=TEMPLATE)

    client = _client(handler)
    assert client.templates.list()[0]["key"] == "tpl-dance-v2"
    template = client.templates.get("tpl dance/v2")
    assert template["image_count"] == 2
    assert template["defaults"]["model_name"] == "nexus-genjutsu"
    assert seen[1].url.raw_path == b"/public/templates/tpl%20dance%2Fv2"
    assert all("authorization" not in r.headers for r in seen)


def test_templates_get_unknown_key_raises_not_found():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Template not found"})

    with pytest.raises(NotFoundError):
        _client(handler).templates.get("nope")
    with pytest.raises(ValueError):
        _client(handler).templates.get("")


@pytest.mark.asyncio
async def test_async_templates():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/public/templates":
            return httpx.Response(200, json=[TEMPLATE])
        return httpx.Response(200, json=TEMPLATE)

    async with _aclient(handler) as client:
        assert [t["key"] for t in await client.templates.list()] == ["tpl-dance-v2"]
        assert (await client.templates.get("tpl-dance-v2"))["slots"][0] == "@image1: person"


# ============================================================
# Several webhook secrets (after an API key change)
# ============================================================


def _signed(body: bytes, secret: str) -> dict[str, str]:
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Nexus-Timestamp": str(ts), "X-Nexus-Signature": f"v1={sig}"}


BODY = json.dumps({"task_id": "t-1", "status": "completed", "result": {"video_url": "u"}}).encode()
NEW, OLD = "whsec_new", "whsec_old"


def test_webhook_accepts_any_of_several_secrets():
    for signed_with in (NEW, OLD):
        event = webhooks.unwrap(BODY, _signed(BODY, signed_with), secret=[NEW, OLD])
        assert event["task_id"] == "t-1"
        webhooks.verify_signature(BODY, _signed(BODY, signed_with), (NEW, OLD))
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.unwrap(BODY, _signed(BODY, "whsec_other"), secret=[NEW, OLD])


@pytest.mark.parametrize("secret", [[], [NEW, ""], "", None])
def test_webhook_empty_secret_is_rejected(secret):
    # None: an unset env variable, secret=os.environ.get("NEXUS_WEBHOOK_SECRET")
    with pytest.raises(WebhookVerificationError, match="empty"):
        webhooks.verify_signature(BODY, _signed(BODY, NEW), secret)


@pytest.mark.parametrize("secret", [NEW.encode(), [NEW, None], 123])
def test_webhook_secret_of_wrong_type_is_rejected(secret):
    with pytest.raises(WebhookVerificationError, match="must be a str"):
        webhooks.unwrap(BODY, _signed(BODY, NEW), secret)


def test_client_webhooks_unwrap_with_old_secret():
    client = _client(lambda r: httpx.Response(500))
    own = webhooks.secret_from_api_key("k")
    for signed_with in (own, OLD):
        event = client.webhooks.unwrap(BODY, _signed(BODY, signed_with), secret=[own, OLD])
        assert event["status"] == "completed"
    # Without secret: the secret of the client's key, as before.
    assert client.webhooks.unwrap(BODY, _signed(BODY, own))["task_id"] == "t-1"
    with pytest.raises(WebhookVerificationError):
        client.webhooks.verify_signature(BODY, _signed(BODY, OLD))


# ============================================================
# Retry-After longer than 60 s: no retry, error with retry_after
# ============================================================


def test_long_retry_after_is_raised_at_once(sleeps):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            503, headers={"retry-after": "300"},
            json={"detail": "Model is temporarily unavailable. No funds were charged; retry in about 5 min."},
        )

    with pytest.raises(InternalServerError) as excinfo:
        _client(handler).videos.create(model="m", prompt="p")
    assert calls["n"] == 1 and sleeps == []
    assert excinfo.value.status_code == 503
    assert excinfo.value.retry_after == 300.0


def test_retry_after_up_to_60s_is_waited_out(sleeps):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, headers={"retry-after": "60"})
        return httpx.Response(202, json={"task_id": "t-1"})

    assert _client(handler).videos.create(model="m", prompt="p").id == "t-1"
    assert sleeps == [60.0]


def test_retry_after_on_error_after_retries(sleeps):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "2"}, json={"detail": "slow down"})

    with pytest.raises(RateLimitError) as excinfo:
        _client(handler).tasks.get("t-1")
    assert sleeps == [2.0, 2.0]
    assert excinfo.value.retry_after == 2.0


def test_no_retry_after_header_means_none():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "Task not found"})

    with pytest.raises(NotFoundError) as excinfo:
        _client(handler).tasks.get("t-1")
    assert excinfo.value.retry_after is None


@pytest.mark.asyncio
async def test_async_long_retry_after_is_raised_at_once(sleeps):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, headers={"retry-after": "120"}, json={"detail": "busy"})

    async with _aclient(handler) as client:
        with pytest.raises(InternalServerError) as excinfo:
            await client.v1.videos.create(model="m", prompt="p")
    assert calls["n"] == 1 and sleeps == []
    assert excinfo.value.retry_after == 120.0
