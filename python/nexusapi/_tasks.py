"""Задачи генерации: Task (sync) и AsyncTask с ожиданием результата."""
from __future__ import annotations

import asyncio
import copy
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from . import errors
from ._constants import DEFAULT_VIDEO_POLL_INTERVAL, DEFAULT_VIDEO_WAIT_TIMEOUT, logger

if TYPE_CHECKING:
    from ._client import AsyncNexusClient, NexusClient


@dataclass
class _TaskBase:
    """Общие поля + read-only properties для sync/async Task."""
    id: str
    status: str
    model: str | None = None
    result: Any | None = None
    error: str | None = None
    created_at: str | None = None

    @property
    def is_done(self) -> bool:
        return self.status in ("completed", "failed")

    def __copy__(self) -> Any:
        clone = self.__class__.__new__(self.__class__)
        clone.__dict__.update(self.__dict__)
        return clone

    def __deepcopy__(self, memo: dict[int, Any]) -> Any:
        clone = self.__class__.__new__(self.__class__)
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            # Клиент (пул соединений) не копируем — копия задачи работает через тот же.
            clone.__dict__[key] = value if key == "_client" else copy.deepcopy(value, memo)
        return clone

    def __getstate__(self) -> dict[str, Any]:
        # Без клиента: в нём HTTP-пул и ключ API. После unpickle задачу можно
        # прочитать, а для refresh()/wait() — получить заново через tasks.get().
        state = self.__dict__.copy()
        state["_client"] = None
        return state

    def _result_dict(self) -> dict[str, Any]:
        return self.result if isinstance(self.result, dict) else {}

    @property
    def video_url(self) -> str | None:
        return _str_or_none(self._result_dict().get("video_url"))

    @property
    def image_url(self) -> str | None:
        """Берёт image_urls[0] (для моделей возвращающих список) или image_url."""
        r = self._result_dict()
        urls = r.get("image_urls")
        if isinstance(urls, list) and urls:
            return _str_or_none(urls[0])
        return _str_or_none(r.get("image_url"))

    @property
    def image_urls(self) -> list[str]:
        urls = self._result_dict().get("image_urls")
        return list(urls) if isinstance(urls, list) else []

    @property
    def audio_url(self) -> str | None:
        """Берёт audio_urls[0] (Suno и др.) или audio_url."""
        r = self._result_dict()
        urls = r.get("audio_urls")
        if isinstance(urls, list) and urls:
            return _str_or_none(urls[0])
        return _str_or_none(r.get("audio_url"))

    @property
    def audio_urls(self) -> list[str]:
        urls = self._result_dict().get("audio_urls")
        return list(urls) if isinstance(urls, list) else []

    def _timeout_error(self, timeout: float) -> errors.TimeoutError:
        err = errors.TimeoutError(
            f"Task {self.id} did not complete within {timeout}s "
            f"(last status: {self.status}); it is still running — wait for it again, "
            f"do not create a new one",
            response_body={"task_id": self.id, "last_status": self.status},
        )
        err.task_id, err.task = self.id, self
        return err

    def _failed_error(self) -> errors.TaskFailedError:
        err = errors.TaskFailedError(
            f"Task {self.id} failed: {self.error or 'unknown error'}",
            response_body={"task_id": self.id, "error": self.error},
        )
        err.task_id, err.task = self.id, self
        return err


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _is_transient(e: errors.NexusError) -> bool:
    """Ошибка опроса, которую стоит переждать, а не прерывать ожидание задачи."""
    if isinstance(e, errors.NetworkError):
        return True
    return e.status_code is not None and (e.status_code == 429 or e.status_code >= 500)


@dataclass
class Task(_TaskBase):
    """Sync Task. Возвращается всеми create/generate-методами NexusClient."""

    # Приватная ссылка на клиент для refresh()/wait(). field(compare=False)
    # чтобы dataclass __eq__ не учитывал client при сравнении тасков.
    _client: NexusClient | None = field(default=None, repr=False, compare=False)

    def refresh(self) -> Task:
        """Перезапрашивает статус. Возвращает self для chain'инга."""
        if self._client is None:
            raise errors.NexusError("Task is not bound to a client — cannot refresh")
        fresh = self._client.tasks.get(self.id)
        self.status = fresh.status
        self.result = fresh.result
        self.error = fresh.error
        self.created_at = fresh.created_at or self.created_at
        self.model = fresh.model or self.model
        return self

    def wait(
        self,
        timeout: float = DEFAULT_VIDEO_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_VIDEO_POLL_INTERVAL,
    ) -> Task:
        """Блокируется до завершения задачи.

        Временные ошибки опроса (сеть, 429, 5xx) пережидает до дедлайна.

        Raises:
            NexusTimeoutError: задача не завершилась за `timeout` секунд; она
                продолжает идти — `.task` можно дождаться ещё раз.
            TaskFailedError: задача завершилась со status='failed'.
        """
        deadline = time.monotonic() + timeout
        while not self.is_done:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise self._timeout_error(timeout)
            time.sleep(min(poll_interval, remaining))
            try:
                self.refresh()
            except errors.NexusError as e:
                if not _is_transient(e) or time.monotonic() >= deadline:
                    e.task_id, e.task = self.id, self
                    raise
                logger.info("Polling task %s failed (%s), will retry", self.id, e)
        if self.status == "failed":
            raise self._failed_error()
        return self


@dataclass
class AsyncTask(_TaskBase):
    """Async Task. Возвращается всеми create/generate-методами AsyncNexusClient.

    Идентичен Task по полям/properties, но `refresh()` и `wait()` — async.
    """

    _client: AsyncNexusClient | None = field(default=None, repr=False, compare=False)

    async def refresh(self) -> AsyncTask:
        if self._client is None:
            raise errors.NexusError("Task is not bound to a client — cannot refresh")
        fresh = await self._client.tasks.get(self.id)
        self.status = fresh.status
        self.result = fresh.result
        self.error = fresh.error
        self.created_at = fresh.created_at or self.created_at
        self.model = fresh.model or self.model
        return self

    async def wait(
        self,
        timeout: float = DEFAULT_VIDEO_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_VIDEO_POLL_INTERVAL,
    ) -> AsyncTask:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not self.is_done:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise self._timeout_error(timeout)
            await asyncio.sleep(min(poll_interval, remaining))
            try:
                await self.refresh()
            except errors.NexusError as e:
                if not _is_transient(e) or loop.time() >= deadline:
                    e.task_id, e.task = self.id, self
                    raise
                logger.info("Polling task %s failed (%s), will retry", self.id, e)
        if self.status == "failed":
            raise self._failed_error()
        return self


def _build_generate_params(
    *,
    model: str,
    prompt: str,
    duration: int | None = None,
    aspect_ratio: str | None = None,
    extras: dict[str, Any],
) -> dict[str, Any]:
    """Собирает params для POST /generate из именованных + extras kwargs."""
    params: dict[str, Any] = {"model_name": model, "prompt": prompt}
    if duration is not None:
        params["duration"] = duration
    if aspect_ratio is not None:
        params["aspect_ratio"] = aspect_ratio
    # extras — все native-параметры (webhook_url, negative_prompt, image_url, ...).
    # Фильтруем None чтобы не слать "image_url": null если юзер просто не передал.
    for k, v in extras.items():
        if v is not None:
            params[k] = v
    return params


def _task_path(task_id: str) -> str:
    if not task_id:
        raise ValueError("task_id is required")
    return f"/tasks/{quote(str(task_id), safe='')}"


def _require_task_id(data: Any, idem_key: str | None = None) -> str:
    task_id = data.get("task_id") if isinstance(data, dict) else None
    if not isinstance(task_id, str) or not task_id:
        raise errors.APIResponseValidationError(
            "Server response has no task_id",
            response_body=data, idempotency_key=idem_key,
        )
    return task_id


def _task_kwargs(data: Any) -> dict[str, Any]:
    """Поля Task из ответа GET /tasks/{id}."""
    task_id = _require_task_id(data)
    status = data.get("status")
    if not isinstance(status, str):
        raise errors.APIResponseValidationError(
            "Server response has no task status", response_body=data,
        )
    return {
        "id": task_id, "status": status, "model": None,
        "result": data.get("result"), "error": data.get("error"),
        "created_at": data.get("created_at"),
    }
