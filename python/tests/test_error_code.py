"""error_code: the reason a task failed, in the task, the webhook, TaskFailedError and /v1."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import pickle
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from nexusapi import (
    ERROR_CODES,
    REQUEST_ERROR_CODES,
    AsyncNexusClient,
    InternalServerError,
    NexusClient,
    TaskFailedError,
    webhooks,
)

Handler = Callable[[httpx.Request], httpx.Response]
TEXT = ("Запрос не прошёл модерацию модели: недопустимый контент в референс-изображении №2. "
        "Средства за задание возвращены.")
FAILED = {"task_id": "t-1", "status": "failed", "result": None, "error": TEXT,
          "error_code": "content_moderation"}


def _client(handler: Handler, **kw: Any) -> NexusClient:
    return NexusClient(api_key="k", base_url="https://api.test", transport=httpx.MockTransport(handler), **kw)


def _aclient(handler: Handler, **kw: Any) -> AsyncNexusClient:
    return AsyncNexusClient(api_key="k", base_url="https://api.test", transport=httpx.MockTransport(handler), **kw)


def test_task_has_error_code_and_wait_raises_it():
    client = _client(lambda r: httpx.Response(200, json=FAILED))
    task = client.tasks.get("t-1")
    assert task.error_code == "content_moderation"
    with pytest.raises(TaskFailedError) as exc:
        task.wait()
    err = exc.value
    assert err.code == "content_moderation"
    assert err.code in REQUEST_ERROR_CODES
    assert err.response_body == {"task_id": "t-1", "error": TEXT, "error_code": "content_moderation"}
    assert err.task_id == "t-1" and err.task is task


def test_refresh_updates_error_code():
    answers = iter([{"task_id": "t-1", "status": "processing"}, FAILED])
    client = _client(lambda r: httpx.Response(200, json=next(answers)))
    task = client.tasks.get("t-1")
    assert task.error_code is None
    assert task.refresh().error_code == "content_moderation"


@pytest.mark.parametrize("value", [None, 42, {"code": "x"}])
def test_missing_or_bad_error_code_is_none(value):
    # Tasks that failed before 13.12.2026 have error_code null.
    body = {**FAILED, "error_code": value}
    client = _client(lambda r: httpx.Response(200, json=body))
    task = client.tasks.get("t-1")
    assert task.error_code is None
    with pytest.raises(TaskFailedError) as exc:
        task.wait()
    assert exc.value.code is None


def test_unknown_code_is_kept_as_is():
    client = _client(lambda r: httpx.Response(200, json={**FAILED, "error_code": "brand_new_reason"}))
    task = client.tasks.get("t-1")
    assert task.error_code == "brand_new_reason"
    assert task.error_code not in ERROR_CODES


def test_error_code_survives_copy_and_pickle():
    task = _client(lambda r: httpx.Response(200, json=FAILED)).tasks.get("t-1")
    assert copy.deepcopy(task).error_code == "content_moderation"
    assert pickle.loads(pickle.dumps(task)).error_code == "content_moderation"


@pytest.mark.asyncio
async def test_async_task_has_error_code():
    async with _aclient(lambda r: httpx.Response(200, json=FAILED)) as client:
        task = await client.tasks.get("t-1")
        assert task.error_code == "content_moderation"
        with pytest.raises(TaskFailedError) as exc:
            await task.wait()
        assert exc.value.code == "content_moderation"


def test_v1_video_failure_carries_the_code():
    video = {"id": "v-1", "object": "video", "status": "failed", "progress": 0, "created_at": 1,
             "error": {"message": TEXT, "type": "api_error", "code": "input_invalid"}}
    client = _client(lambda r: httpx.Response(200, json=video))
    with pytest.raises(TaskFailedError) as exc:
        client.v1.videos.wait("v-1")
    assert exc.value.code == "input_invalid"
    assert exc.value.response_body["error_code"] == "input_invalid"
    assert exc.value.task_id == "v-1"


def test_v1_video_failure_without_code():
    video = {"id": "v-1", "status": "failed", "error": {"message": "x", "type": "api_error", "code": None}}
    client = _client(lambda r: httpx.Response(200, json=video))
    with pytest.raises(TaskFailedError) as exc:
        client.v1.videos.wait("v-1")
    assert exc.value.code is None


def test_v1_images_500_has_code_and_task_id():
    body = {"error": {"message": TEXT, "type": "api_error", "code": "content_moderation", "task_id": "t-9"}}
    client = _client(lambda r: httpx.Response(500, json=body), max_retries=0)
    with pytest.raises(InternalServerError) as exc:
        client.v1.images.generate(model="m", prompt="p")
    assert exc.value.code == "content_moderation"
    assert exc.value.task_id == "t-9"


def test_webhook_event_has_error_code():
    body = json.dumps({"task_id": "t-1", "status": "failed", "result": None, "error": TEXT,
                       "error_code": "generation_failed"}).encode()
    ts = int(time.time())
    sig = hmac.new(b"whsec_x", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    event = webhooks.unwrap(body, {"X-Nexus-Timestamp": str(ts), "X-Nexus-Signature": f"v1={sig}"}, "whsec_x")
    assert event["error_code"] == "generation_failed"
    assert event["error_code"] not in REQUEST_ERROR_CODES


def test_positional_task_arguments_are_unchanged():
    # error_code is keyword-only: the 7th positional argument is still the client.
    from nexusapi import Task

    client = _client(lambda r: httpx.Response(200, json=FAILED))
    task = Task("t-1", "processing", "m", None, None, None, client)
    assert task.refresh().error_code == "content_moderation"
    assert Task("t-2", "failed", error_code="input_invalid").error_code == "input_invalid"


def test_known_codes():
    assert len(ERROR_CODES) == len(set(ERROR_CODES)) == 14
    assert REQUEST_ERROR_CODES == {
        "content_moderation", "copyright_restricted", "input_download_failed",
        "input_invalid", "invalid_parameters",
    }
    assert "unmapped" in ERROR_CODES
