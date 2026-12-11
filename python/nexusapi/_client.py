"""NexusClient and AsyncNexusClient: settings, sending requests and retries."""
from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Mapping
from typing import Any

import httpx

from . import errors
from ._constants import (
    _CONFLICT_WAIT_BUDGET,
    _RETRYABLE_STATUSES,
    _USER_AGENT,
    DEFAULT_BASE_URL,
    DEFAULT_GENERATE_TIMEOUT,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT,
    ENV_API_KEY,
    ENV_BASE_URL,
    NOT_GIVEN,
    NotGiven,
    logger,
)
from ._http import (
    _backoff_delay,
    _decode_json,
    _get_header,
    _log_retry,
    _long_timeout,
    _network_error,
    _normalize_base_url,
    _retry_delay,
    _retryable_transport_error,
    _RetryBudget,
    _set_header,
    _status_error,
)
from .resources.chat import AsyncChat, Chat
from .resources.images import AsyncImages, Images
from .resources.models import AsyncModels, Models
from .resources.tasks import AsyncTasks, Tasks
from .resources.templates import AsyncTemplates, Templates
from .resources.v1 import V1, AsyncV1
from .resources.videos import AsyncVideos, Videos
from .resources.webhooks import AsyncWebhooks, Webhooks


class _ClientBase:
    """Settings shared by the sync and async clients."""

    _api_key: str
    _base_url: str
    _timeout: float | httpx.Timeout
    _max_retries: int
    _default_headers: dict[str, str]

    def _configure(
        self,
        api_key: str | None,
        base_url: str | None,
        timeout: float | httpx.Timeout,
        max_retries: int,
        default_headers: Mapping[str, str] | None,
    ) -> None:
        if api_key is None:
            api_key = os.environ.get(ENV_API_KEY) or None
        if not api_key:
            raise errors.AuthenticationError(
                f"api_key is required: pass api_key=... or set the {ENV_API_KEY} environment variable"
            )
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self._api_key = api_key
        self._base_url = _normalize_base_url(
            base_url or os.environ.get(ENV_BASE_URL) or DEFAULT_BASE_URL
        )
        self._timeout = timeout
        self._max_retries = max_retries
        self._default_headers = dict(default_headers or {})

    def _merged_headers(
        self, default_headers: Mapping[str, str] | NotGiven,
    ) -> dict[str, str]:
        merged = dict(self._default_headers)
        if not isinstance(default_headers, NotGiven):
            for name, value in default_headers.items():
                _set_header(merged, name, value)
        return merged

    def _headers(self, auth: bool, extra_headers: Mapping[str, str] | None) -> dict[str, str]:
        # Order matters: user headers do not override the API key or the
        # request's Idempotency-Key.
        headers: dict[str, str] = {}
        _set_header(headers, "User-Agent", _USER_AGENT)
        for name, value in self._default_headers.items():
            _set_header(headers, name, value)
        if auth:
            _set_header(headers, "Authorization", f"Bearer {self._api_key}")
        for name, value in (extra_headers or {}).items():
            _set_header(headers, name, value)
        return headers

    def __repr__(self) -> str:
        # No API key: repr ends up in logs.
        return f"{type(self).__name__}(base_url={self._base_url!r})"


class NexusClient(_ClientBase):
    """Main sync NexusAPI client.

    Args:
        api_key: Bearer token (panel.nexusapi.dev → API keys). If not passed,
            taken from the NEXUSAPI_API_KEY environment variable.
        base_url: API URL. Defaults to NEXUSAPI_BASE_URL or https://nexusapi.dev.
        timeout: HTTP request timeout, s (or httpx.Timeout). Default 60. The read
            timeout is at least 120 s for POST /generate and at least 600 s for
            chat and /v1/images/generations.
        max_retries: How many times to retry on 5xx/429/network errors.
            Default 2 (that is, up to 3 attempts in total). 0 disables retries.
        default_headers: Headers for every request.
        http_client: Your own httpx.Client (proxy, TLS, connection limits). The
            SDK does not close it; timeout and retries come from the SDK settings.

    One-off settings go through a copy: `client.with_options(timeout=5).tasks.get(id)`.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        default_headers: Mapping[str, str] | None = None,
        http_client: httpx.Client | None = None,
        # For tests: allows replacing the transport (httpx.MockTransport).
        transport: httpx.BaseTransport | None = None,
    ):
        if http_client is not None and transport is not None:
            raise ValueError("pass either http_client or transport, not both")
        self._configure(api_key, base_url, timeout, max_retries, default_headers)
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(timeout=timeout, transport=transport)
        self.videos = Videos(self)
        self.images = Images(self)
        self.tasks = Tasks(self)
        self.models = Models(self)
        self.templates = Templates(self)
        self.chat = Chat(self)
        self.v1 = V1(self, self.chat)
        self.webhooks = Webhooks(self)

    def with_options(
        self,
        *,
        timeout: float | httpx.Timeout | NotGiven = NOT_GIVEN,
        max_retries: int | NotGiven = NOT_GIVEN,
        default_headers: Mapping[str, str] | NotGiven = NOT_GIVEN,
    ) -> NexusClient:
        """A copy of the client with other settings on the same connection pool:
        `client.with_options(timeout=10, max_retries=0).videos.create(...)`.
        Headers are added to the current ones. The copy does not need closing."""
        return NexusClient(
            self._api_key,
            base_url=self._base_url,
            timeout=self._timeout if isinstance(timeout, NotGiven) else timeout,
            max_retries=self._max_retries if isinstance(max_retries, NotGiven) else max_retries,
            default_headers=self._merged_headers(default_headers),
            http_client=self._http,
        )

    def _long_timeout(self, timeout: float | None) -> httpx.Timeout:
        return _long_timeout(self._timeout, timeout)

    def _generate_timeout(self) -> httpx.Timeout:
        return _long_timeout(self._timeout, None, minimum=DEFAULT_GENERATE_TIMEOUT)

    def _send(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        extra_headers: Mapping[str, str] | None = None,
        timeout: Any = None,
        retry_statuses: frozenset[int] = _RETRYABLE_STATUSES,
        stream: bool = False,
        retry_sent_errors: bool | None = None,
        deadline: float | None = None,
        retry_window: float | None = None,
    ) -> httpx.Response:
        """Sends the request with retries; returns a successful httpx.Response.

        stream=True: the body is not read (Stream reads it), and a network error
        is retried only if the request was definitely not sent (_NOT_SENT_ERRORS).
        retry_sent_errors=False applies the same rule to a regular request (long
        /v1 requests); defaults to False for a stream and True for everything else.
        """
        url = f"{self._base_url}{path}"
        headers = self._headers(auth, extra_headers)
        idem_key = _get_header(headers, "Idempotency-Key")
        if retry_sent_errors is None:
            retry_sent_errors = not stream

        budget = _RetryBudget(self._max_retries, deadline, retry_window)
        while True:
            request = self._http.build_request(
                method, url, json=json, params=params, headers=headers,
                timeout=budget.attempt_timeout(timeout if timeout is not None else self._timeout),
            )
            try:
                resp = self._http.send(request, stream=stream)
            except httpx.TransportError as e:
                delay = _backoff_delay(budget.attempt)
                if _retryable_transport_error(e, retry_sent_errors) and budget.can_retry(delay):
                    _log_retry(method, path, budget.attempt, self._max_retries, delay, type(e).__name__)
                    time.sleep(delay)
                    budget.attempt += 1
                    continue
                raise _network_error(e, budget.attempt, idem_key, stream) from e

            if resp.status_code in retry_statuses:
                status_delay = _retry_delay(resp, budget.attempt)
                if status_delay is not None and budget.can_retry(status_delay):
                    resp.close()
                    _log_retry(method, path, budget.attempt, self._max_retries, status_delay, f"HTTP {resp.status_code}")
                    time.sleep(status_delay)
                    budget.attempt += 1
                    continue

            # 409 after the SDK's own retry: the first request with this key is
            # still running on the server. Wait for its stored response instead of giving up.
            if resp.status_code == 409 and idem_key and budget.attempt > 0 and not stream:
                now = time.monotonic()
                if budget.conflict_deadline is None:
                    budget.conflict_deadline = now + _CONFLICT_WAIT_BUDGET
                delay = min(_backoff_delay(budget.conflict_attempt), 5.0, budget.conflict_deadline - now)
                if now < budget.conflict_deadline and budget.allows(delay):
                    resp.close()
                    _log_retry(method, path, budget.attempt, self._max_retries, delay, "HTTP 409 (in progress)")
                    time.sleep(delay)
                    budget.conflict_attempt += 1
                    continue

            if not resp.is_success:
                if stream:
                    try:
                        resp.read()
                    finally:
                        resp.close()
                raise _status_error(resp, idem_key)
            logger.debug(
                "%s %s -> %d (request_id=%s)", method, path, resp.status_code,
                resp.headers.get("x-request-id"),
            )
            return resp

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        extra_headers: Mapping[str, str] | None = None,
        timeout: Any = None,
        retry_statuses: frozenset[int] = _RETRYABLE_STATUSES,
        retry_sent_errors: bool = True,
        deadline: float | None = None,
        retry_window: float | None = None,
    ) -> Any:
        resp = self._send(
            method, path, json=json, params=params, auth=auth,
            extra_headers=extra_headers, timeout=timeout,
            retry_statuses=retry_statuses, retry_sent_errors=retry_sent_errors,
            deadline=deadline, retry_window=retry_window,
        )
        return _decode_json(resp, _get_header(extra_headers or {}, "Idempotency-Key"))

    def close(self) -> None:
        """Closes the connection pool (if the SDK created it rather than receiving it)."""
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> NexusClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class AsyncNexusClient(_ClientBase):
    """Main async NexusAPI client.

    Usage:

        async with AsyncNexusClient() as client:  # API key from NEXUSAPI_API_KEY
            task = await client.videos.create(model="kling-v4", prompt="...")
            await task.wait()
            print(task.video_url)

    All methods are coroutines. The constructor parameters and the public API are
    identical to the sync NexusClient; `http_client` is an httpx.AsyncClient.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str | None = None,
        timeout: float | httpx.Timeout = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        default_headers: Mapping[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if http_client is not None and transport is not None:
            raise ValueError("pass either http_client or transport, not both")
        self._configure(api_key, base_url, timeout, max_retries, default_headers)
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout, transport=transport)
        self.videos = AsyncVideos(self)
        self.images = AsyncImages(self)
        self.tasks = AsyncTasks(self)
        self.models = AsyncModels(self)
        self.templates = AsyncTemplates(self)
        self.chat = AsyncChat(self)
        self.v1 = AsyncV1(self, self.chat)
        self.webhooks = AsyncWebhooks(self)

    def with_options(
        self,
        *,
        timeout: float | httpx.Timeout | NotGiven = NOT_GIVEN,
        max_retries: int | NotGiven = NOT_GIVEN,
        default_headers: Mapping[str, str] | NotGiven = NOT_GIVEN,
    ) -> AsyncNexusClient:
        """A copy of the client with other settings on the same connection pool."""
        return AsyncNexusClient(
            self._api_key,
            base_url=self._base_url,
            timeout=self._timeout if isinstance(timeout, NotGiven) else timeout,
            max_retries=self._max_retries if isinstance(max_retries, NotGiven) else max_retries,
            default_headers=self._merged_headers(default_headers),
            http_client=self._http,
        )

    def _long_timeout(self, timeout: float | None) -> httpx.Timeout:
        return _long_timeout(self._timeout, timeout)

    def _generate_timeout(self) -> httpx.Timeout:
        return _long_timeout(self._timeout, None, minimum=DEFAULT_GENERATE_TIMEOUT)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        extra_headers: Mapping[str, str] | None = None,
        timeout: Any = None,
        retry_statuses: frozenset[int] = _RETRYABLE_STATUSES,
        stream: bool = False,
        retry_sent_errors: bool | None = None,
        deadline: float | None = None,
        retry_window: float | None = None,
    ) -> httpx.Response:
        url = f"{self._base_url}{path}"
        headers = self._headers(auth, extra_headers)
        idem_key = _get_header(headers, "Idempotency-Key")
        if retry_sent_errors is None:
            retry_sent_errors = not stream

        budget = _RetryBudget(self._max_retries, deadline, retry_window)
        while True:
            request = self._http.build_request(
                method, url, json=json, params=params, headers=headers,
                timeout=budget.attempt_timeout(timeout if timeout is not None else self._timeout),
            )
            try:
                resp = await self._http.send(request, stream=stream)
            except httpx.TransportError as e:
                delay = _backoff_delay(budget.attempt)
                if _retryable_transport_error(e, retry_sent_errors) and budget.can_retry(delay):
                    _log_retry(method, path, budget.attempt, self._max_retries, delay, type(e).__name__)
                    await asyncio.sleep(delay)
                    budget.attempt += 1
                    continue
                raise _network_error(e, budget.attempt, idem_key, stream) from e

            if resp.status_code in retry_statuses:
                status_delay = _retry_delay(resp, budget.attempt)
                if status_delay is not None and budget.can_retry(status_delay):
                    await resp.aclose()
                    _log_retry(method, path, budget.attempt, self._max_retries, status_delay, f"HTTP {resp.status_code}")
                    await asyncio.sleep(status_delay)
                    budget.attempt += 1
                    continue

            # 409 after the SDK's own retry: the first request with this key is
            # still running on the server. Wait for its stored response instead of giving up.
            if resp.status_code == 409 and idem_key and budget.attempt > 0 and not stream:
                now = time.monotonic()
                if budget.conflict_deadline is None:
                    budget.conflict_deadline = now + _CONFLICT_WAIT_BUDGET
                delay = min(_backoff_delay(budget.conflict_attempt), 5.0, budget.conflict_deadline - now)
                if now < budget.conflict_deadline and budget.allows(delay):
                    await resp.aclose()
                    _log_retry(method, path, budget.attempt, self._max_retries, delay, "HTTP 409 (in progress)")
                    await asyncio.sleep(delay)
                    budget.conflict_attempt += 1
                    continue

            if not resp.is_success:
                if stream:
                    try:
                        await resp.aread()
                    finally:
                        await resp.aclose()
                raise _status_error(resp, idem_key)
            logger.debug(
                "%s %s -> %d (request_id=%s)", method, path, resp.status_code,
                resp.headers.get("x-request-id"),
            )
            return resp

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        auth: bool = True,
        extra_headers: Mapping[str, str] | None = None,
        timeout: Any = None,
        retry_statuses: frozenset[int] = _RETRYABLE_STATUSES,
        retry_sent_errors: bool = True,
        deadline: float | None = None,
        retry_window: float | None = None,
    ) -> Any:
        resp = await self._send(
            method, path, json=json, params=params, auth=auth,
            extra_headers=extra_headers, timeout=timeout,
            retry_statuses=retry_statuses, retry_sent_errors=retry_sent_errors,
            deadline=deadline, retry_window=retry_window,
        )
        return _decode_json(resp, _get_header(extra_headers or {}, "Idempotency-Key"))

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> AsyncNexusClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()
