"""`client.videos`: videos via POST /generate."""
from __future__ import annotations

from typing import Any

from .._http import _generate_idempotency_key
from .._tasks import AsyncTask, Task, _build_generate_params, _require_task_id
from ._base import _AsyncResource, _Resource


class Videos(_Resource):
    """Videos are always generated asynchronously: create() → Task → task.wait()."""

    def create(
        self,
        *,
        model: str,
        prompt: str | None = None,
        duration: int | None = None,
        aspect_ratio: str | None = None,
        idempotency_key: str | None = None,
        **extras: Any,
    ) -> Task:
        """Creates a video task. Returns a Task with status pending.

        Args:
            model: Model ID (for example, "kling-v4"). See client.models.list().
            prompt: Text description. Required by the models, except a run from a
                template: `template_key=` (see client.templates.list()) sets the
                prompt, so leave it out.
            duration: Duration in seconds. None means the model default.
            aspect_ratio: "16:9" / "9:16" / "1:1" / etc. None means the model default.
            idempotency_key: Optional. If passed, a retry with the same key
                returns the same task_id without a second charge. If None, the SDK
                generates a UUID itself, and retries after a failure stay safe.
                See docs.nexusapi.dev/concepts/idempotency.
            **extras: Any native model parameters (webhook_url, negative_prompt,
                image_url for image-to-video, template_key and image_urls for a
                template, etc.), passed straight to the API.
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
        prompt: str | None = None,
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
