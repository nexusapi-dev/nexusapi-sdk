"""`client.v1`: OpenAI-compatible /v1/models, /v1/images/generations and /v1/videos."""
from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote

from .. import errors
from .._constants import (
    _IMAGES_RETRY_STATUSES,
    DEFAULT_VIDEO_POLL_INTERVAL,
    DEFAULT_VIDEO_WAIT_TIMEOUT,
    logger,
)
from .._http import _deadline, _generate_idempotency_key
from .._tasks import _is_transient
from ..types import (
    ImagesResponse,
    OpenAIModel,
    Video,
)
from ._base import _AsyncResource, _build_body, _Resource
from .chat import AsyncChat, Chat

if TYPE_CHECKING:
    from .._client import AsyncNexusClient, NexusClient


def _video_id(video: str | Mapping[str, Any]) -> str:
    video_id = video.get("id") if isinstance(video, dict) else video
    if not video_id:
        raise ValueError("video id is required")
    return str(video_id)


def _video_path(video: str | Mapping[str, Any]) -> str:
    return f"/v1/videos/{quote(_video_id(video), safe='')}"


def _raise_if_video_failed(video: Mapping[str, Any]) -> None:
    if video.get("status") != "failed":
        return
    detail = video.get("error") or {}
    message = detail.get("message") if isinstance(detail, dict) else None
    code = detail.get("code") if isinstance(detail, dict) else None
    code = code if isinstance(code, str) else None
    err = errors.TaskFailedError(
        f"Video {video.get('id')} failed: {message or 'unknown error'}",
        response_body={"task_id": video.get("id"), "error": message, "error_code": code, "video": video},
    )
    err.task_id, err.task, err.code = video.get("id"), video, code
    raise err


def _video_timeout_error(current: Mapping[str, Any], timeout: float) -> errors.TimeoutError:
    err = errors.TimeoutError(
        f"Video {current.get('id')} did not complete within {timeout}s "
        f"(last status: {current.get('status')}); it is still running — wait for it "
        f"again, do not create a new one",
        response_body={"task_id": current.get("id"), "last_status": current.get("status")},
    )
    err.task_id, err.task = current.get("id"), current
    return err


_VIDEO_DONE_STATUSES = ("completed", "failed")


class V1Models(_Resource):
    def list(self) -> list[OpenAIModel]:
        """GET /v1/models: the models available to the key, in the OpenAI format
        (`{"id", "object": "model", "created", "owned_by"}`). Requires a key."""
        data = self._client._request("GET", "/v1/models")
        return list((data or {}).get("data") or [])


class V1Images(_Resource):
    def generate(
        self,
        *,
        model: str,
        prompt: str,
        size: str | None = None,
        quality: str | None = None,
        seed: int | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ImagesResponse:
        """POST /v1/images/generations, synchronous: the server waits for the finished
        image (up to 180 s, Seedream Pro up to 540 s) and returns
        `{"created": ..., "data": [{"url": ...}]}`.

        Args:
            size: "1024x1024", "1280x720", etc.; the server converts it to aspect_ratio.
            quality: for models with a choice of quality (for example, Seedream Pro).
            **extras: native model parameters (image_url, negative_prompt, ...).
        """
        body = _build_body(
            {"model": model, "prompt": prompt},
            {"size": size, "quality": quality, "seed": seed, **extras},
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(ImagesResponse, self._client._request(
            "POST", "/v1/images/generations", json=body, extra_headers=headers,
            timeout=self._client._long_timeout(timeout),
            retry_statuses=_IMAGES_RETRY_STATUSES, deadline=_deadline(timeout),
        ))


class V1Videos(_Resource):
    def create(
        self,
        *,
        model: str,
        prompt: str | None = None,
        seconds: int | str | None = None,
        size: str | None = None,
        input_reference: str | list[str] | None = None,
        seed: int | None = None,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> Video:
        """POST /v1/videos: creates a video (Sora-style) and immediately returns the object
        `{"id", "status": "queued", ...}`. To wait for it, use client.v1.videos.wait(video).

        Args:
            prompt: text description. Leave it out for a run from a template
                (`template_key=`, see client.templates.list()).
            seconds: duration, s.
            size: "1920x1080", "1080x1920", etc.
            input_reference: URL of the first frame; the server puts it into the
                model's first-frame field. For Seedance 2.0 and 2.5 these are
                reference images (image_urls): a URL or a list of up to 9. A model
                without a first frame answers 400 unsupported_parameter.
            **extras: resolution, image_urls, video_urls, audio_urls,
                webhook_url, negative_prompt and other native parameters of the
                model. A parameter the model does not have is rejected before
                any charge: 400 unknown_parameter, or 422 for models with a
                strict schema (nexus-genjutsu, for example).
        """
        body = _build_body(
            {"model": model},
            {"prompt": prompt, "seconds": seconds, "size": size,
             "input_reference": input_reference, "seed": seed, **extras},
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(Video, self._client._request(
            "POST", "/v1/videos", json=body, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        ))

    def retrieve(self, video: str | Mapping[str, Any]) -> Video:
        """GET /v1/videos/{id}. Status: queued / in_progress / completed / failed;
        a finished video has its URL in the `url` field."""
        return cast(Video, self._client._request("GET", _video_path(video)))

    def wait(
        self,
        video: str | Mapping[str, Any],
        *,
        timeout: float = DEFAULT_VIDEO_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_VIDEO_POLL_INTERVAL,
    ) -> Video:
        """Polls the video until completed. Accepts an id or the object from create().

        Waits out transient polling errors (network, 429, 5xx) until the deadline.

        Raises:
            NexusTimeoutError: the video did not finish within `timeout` seconds (it
                is still being generated; `.task_id` is its id).
            TaskFailedError: status='failed' (the money is refunded to the key).
        """
        video_id = _video_id(video)
        deadline = time.monotonic() + timeout
        current: Video = {"id": video_id}
        while True:
            try:
                current = self.retrieve(video_id)
            except errors.NexusError as e:
                if not _is_transient(e) or time.monotonic() >= deadline:
                    e.task_id = video_id
                    raise
                logger.info("Polling video %s failed (%s), will retry", video_id, e)
            else:
                if current.get("status") in _VIDEO_DONE_STATUSES:
                    _raise_if_video_failed(current)
                    return current
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _video_timeout_error(current, timeout)
            time.sleep(min(poll_interval, remaining))


class V1:
    """OpenAI-compatible /v1/* endpoints."""

    def __init__(self, client: NexusClient, chat: Chat):
        self.chat = chat
        self.models = V1Models(client)
        self.images = V1Images(client)
        self.videos = V1Videos(client)


class AsyncV1Models(_AsyncResource):
    async def list(self) -> list[OpenAIModel]:
        data = await self._client._request("GET", "/v1/models")
        return list((data or {}).get("data") or [])


class AsyncV1Images(_AsyncResource):
    async def generate(
        self,
        *,
        model: str,
        prompt: str,
        size: str | None = None,
        quality: str | None = None,
        seed: int | None = None,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ImagesResponse:
        body = _build_body(
            {"model": model, "prompt": prompt},
            {"size": size, "quality": quality, "seed": seed, **extras},
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(ImagesResponse, await self._client._request(
            "POST", "/v1/images/generations", json=body, extra_headers=headers,
            timeout=self._client._long_timeout(timeout),
            retry_statuses=_IMAGES_RETRY_STATUSES, deadline=_deadline(timeout),
        ))


class AsyncV1Videos(_AsyncResource):
    async def create(
        self,
        *,
        model: str,
        prompt: str | None = None,
        seconds: int | str | None = None,
        size: str | None = None,
        input_reference: str | list[str] | None = None,
        seed: int | None = None,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> Video:
        body = _build_body(
            {"model": model},
            {"prompt": prompt, "seconds": seconds, "size": size,
             "input_reference": input_reference, "seed": seed, **extras},
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(Video, await self._client._request(
            "POST", "/v1/videos", json=body, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        ))

    async def retrieve(self, video: str | Mapping[str, Any]) -> Video:
        return cast(Video, await self._client._request("GET", _video_path(video)))

    async def wait(
        self,
        video: str | Mapping[str, Any],
        *,
        timeout: float = DEFAULT_VIDEO_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_VIDEO_POLL_INTERVAL,
    ) -> Video:
        video_id = _video_id(video)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        current: Video = {"id": video_id}
        while True:
            try:
                current = await self.retrieve(video_id)
            except errors.NexusError as e:
                if not _is_transient(e) or loop.time() >= deadline:
                    e.task_id = video_id
                    raise
                logger.info("Polling video %s failed (%s), will retry", video_id, e)
            else:
                if current.get("status") in _VIDEO_DONE_STATUSES:
                    _raise_if_video_failed(current)
                    return current
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise _video_timeout_error(current, timeout)
            await asyncio.sleep(min(poll_interval, remaining))


class AsyncV1:
    def __init__(self, client: AsyncNexusClient, chat: AsyncChat):
        self.chat = chat
        self.models = AsyncV1Models(client)
        self.images = AsyncV1Images(client)
        self.videos = AsyncV1Videos(client)
