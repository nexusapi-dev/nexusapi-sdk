"""Generation tasks: Task (sync) and AsyncTask, with waiting for the result."""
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
    """Shared fields + read-only properties for the sync/async Task."""
    id: str
    status: str
    model: str | None = None
    result: Any | None = None
    error: str | None = None
    created_at: str | None = None
    #: Why the task failed, one code for all models (see nexusapi.ERROR_CODES);
    #: None if it did not fail or the server gave no code (tasks that failed
    #: before 13.12.2026, tasks failed by hand). Keyword-only: positional
    #: arguments of Task stay as they were.
    error_code: str | None = field(default=None, kw_only=True)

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
            # The client (connection pool) is not copied: the task copy uses the same one.
            clone.__dict__[key] = value if key == "_client" else copy.deepcopy(value, memo)
        return clone

    def __getstate__(self) -> dict[str, Any]:
        # Without the client: it holds the HTTP pool and the API key. After unpickling
        # the task can be read; for refresh()/wait() fetch it again with tasks.get().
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
        """Takes image_urls[0] (for models that return a list) or image_url."""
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
        """Takes audio_urls[0] (Suno and others) or audio_url."""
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
            response_body={"task_id": self.id, "error": self.error, "error_code": self.error_code},
        )
        err.task_id, err.task, err.code = self.id, self, self.error_code
        return err


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _is_transient(e: errors.NexusError) -> bool:
    """A polling error worth waiting out instead of aborting the wait for the task."""
    if isinstance(e, errors.NetworkError):
        return True
    return e.status_code is not None and (e.status_code == 429 or e.status_code >= 500)


@dataclass
class Task(_TaskBase):
    """Sync Task. Returned by all create/generate methods of NexusClient."""

    # Private reference to the client for refresh()/wait(). field(compare=False)
    # so that the dataclass __eq__ ignores the client when comparing tasks.
    _client: NexusClient | None = field(default=None, repr=False, compare=False)

    def refresh(self) -> Task:
        """Fetches the status again. Returns self for chaining."""
        if self._client is None:
            raise errors.NexusError("Task is not bound to a client — cannot refresh")
        fresh = self._client.tasks.get(self.id)
        self.status = fresh.status
        self.result = fresh.result
        self.error = fresh.error
        self.error_code = fresh.error_code
        self.created_at = fresh.created_at or self.created_at
        self.model = fresh.model or self.model
        return self

    def wait(
        self,
        timeout: float = DEFAULT_VIDEO_WAIT_TIMEOUT,
        poll_interval: float = DEFAULT_VIDEO_POLL_INTERVAL,
    ) -> Task:
        """Blocks until the task finishes.

        Waits out transient polling errors (network, 429, 5xx) until the deadline.

        Raises:
            NexusTimeoutError: the task did not finish within `timeout` seconds; it
                keeps running, and you can wait for `.task` again.
            TaskFailedError: the task finished with status='failed'.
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
    """Async Task. Returned by all create/generate methods of AsyncNexusClient.

    Same fields/properties as Task, but `refresh()` and `wait()` are async.
    """

    _client: AsyncNexusClient | None = field(default=None, repr=False, compare=False)

    async def refresh(self) -> AsyncTask:
        if self._client is None:
            raise errors.NexusError("Task is not bound to a client — cannot refresh")
        fresh = await self._client.tasks.get(self.id)
        self.status = fresh.status
        self.result = fresh.result
        self.error = fresh.error
        self.error_code = fresh.error_code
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
    prompt: str | None,
    duration: int | None = None,
    aspect_ratio: str | None = None,
    extras: dict[str, Any],
) -> dict[str, Any]:
    """Builds params for POST /generate from the named + extras kwargs."""
    params: dict[str, Any] = {"model_name": model}
    # A template (template_key) sets the prompt itself: the field must be absent.
    if prompt is not None:
        params["prompt"] = prompt
    if duration is not None:
        params["duration"] = duration
    if aspect_ratio is not None:
        params["aspect_ratio"] = aspect_ratio
    # extras are all the native parameters (webhook_url, negative_prompt, image_url, ...).
    # Filter out None so as not to send "image_url": null when the user just didn't pass it.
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
    """Task fields from a GET /tasks/{id} response."""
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
        "error_code": _str_or_none(data.get("error_code")),
    }
