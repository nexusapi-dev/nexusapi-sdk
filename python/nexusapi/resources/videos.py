"""`client.videos`: видео через POST /generate."""
from __future__ import annotations

from typing import Any

from .._http import _generate_idempotency_key
from .._tasks import AsyncTask, Task, _build_generate_params, _require_task_id
from ._base import _AsyncResource, _Resource


class Videos(_Resource):
    """Видео — async-only по UX (на сервере): create() → Task → task.wait()."""

    def create(
        self,
        *,
        model: str,
        prompt: str,
        duration: int | None = None,
        aspect_ratio: str | None = None,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> Task:
        """Создаёт видео-задачу. Возвращает Task в статусе pending.

        Args:
            model: ID модели (например, "veo-3-fast"). См. client.models.list().
            prompt: Текстовое описание.
            duration: Длительность в секундах. None — дефолт модели.
            aspect_ratio: "16:9" / "9:16" / "1:1" / etc. None — дефолт модели.
            idempotency_key: Опционально. Если передан — retry с тем же ключом
                вернёт тот же task_id без второго списания. Если None — SDK
                сам сгенерит UUID, и retry в случае сбоя останутся безопасны.
                См. docs.nexusapi.dev/concepts/idempotency.
            **extras: Любые native-параметры модели (webhook_url, negative_prompt,
                image_url для image-to-video, и т.д.) — передаются прямо в API.
        """
        params = _build_generate_params(
            model=model, prompt=prompt, duration=duration,
            aspect_ratio=aspect_ratio, extras=extras,
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        data = self._client._request(
            "POST", "/generate", json={"params": params}, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        )
        return Task(
            id=_require_task_id(data, headers["Idempotency-Key"]),
            status="pending",
            model=model,
            _client=self._client,
        )


class AsyncVideos(_AsyncResource):
    async def create(
        self,
        *,
        model: str,
        prompt: str,
        duration: int | None = None,
        aspect_ratio: str | None = None,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> AsyncTask:
        params = _build_generate_params(
            model=model, prompt=prompt, duration=duration,
            aspect_ratio=aspect_ratio, extras=extras,
        )
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        data = await self._client._request(
            "POST", "/generate", json={"params": params}, extra_headers=headers,
            timeout=self._client._generate_timeout(),
        )
        return AsyncTask(
            id=_require_task_id(data, headers["Idempotency-Key"]),
            status="pending",
            model=model,
            _client=self._client,
        )
