"""`client.images`: изображения через POST /generate с ожиданием результата."""
from __future__ import annotations

from typing import Any

from .._constants import DEFAULT_IMAGE_POLL_INTERVAL, DEFAULT_IMAGE_WAIT_TIMEOUT
from .._http import _generate_idempotency_key
from .._tasks import AsyncTask, Task, _build_generate_params, _require_task_id
from ._base import _AsyncResource, _Resource


class Images(_Resource):
    """Изображения. По умолчанию generate() ждёт завершения; wait=False вернёт
    Task в pending для ручного polling'а."""

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        aspect_ratio: str | None = None,
        wait: bool = True,
        timeout: float = DEFAULT_IMAGE_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_IMAGE_POLL_INTERVAL,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> Task:
        """Создаёт image-задачу и (по умолчанию) ждёт завершения."""
        params = _build_generate_params(
            model=model, prompt=prompt, aspect_ratio=aspect_ratio, extras=extras,
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        data = self._client._request(
            "POST", "/generate", json={"params": params}, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        )
        task = Task(
            id=_require_task_id(data, headers["Idempotency-Key"]),
            status="pending", model=model, _client=self._client,
        )
        if wait:
            task.wait(timeout=timeout, poll_interval=poll_interval)
        return task


class AsyncImages(_AsyncResource):
    async def generate(
        self,
        *,
        model: str,
        prompt: str,
        aspect_ratio: str | None = None,
        wait: bool = True,
        timeout: float = DEFAULT_IMAGE_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_IMAGE_POLL_INTERVAL,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> AsyncTask:
        params = _build_generate_params(
            model=model, prompt=prompt, aspect_ratio=aspect_ratio, extras=extras,
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        data = await self._client._request(
            "POST", "/generate", json={"params": params}, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        )
        task = AsyncTask(
            id=_require_task_id(data, headers["Idempotency-Key"]),
            status="pending", model=model, _client=self._client,
        )
        if wait:
            await task.wait(timeout=timeout, poll_interval=poll_interval)
        return task
