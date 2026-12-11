"""HTTP errors, retries and response parsing shared by the sync and async clients."""
from __future__ import annotations

import email.utils
import json as _json
import math
import random
import time
import uuid
import warnings
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import errors
from ._constants import (
    _MAX_ERROR_MESSAGE,
    _MAX_RETRY_AFTER,
    _NOT_SENT_ERRORS,
    DEFAULT_LONG_REQUEST_TIMEOUT,
    logger,
)


def _backoff_delay(attempt: int) -> float:
    """Exponential backoff with jitter. attempt starts at 0.

    0 → 0.5..0.625s, 1 → 1..1.25s, 2 → 2..2.5s, 3+ → 4..5s (jitter up to +25%).
    """
    base: float = min(4.0, 0.5 * (2 ** attempt))
    return base * random.uniform(1.0, 1.25)


def _truncate(text: str, limit: int = _MAX_ERROR_MESSAGE) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _error_message(body: Any, text: str, status_code: int) -> str:
    """Error message from a response body of any shape, at most 500 characters."""
    message: Any = None
    if isinstance(body, dict):
        err = body.get("error")
        detail = body.get("detail")
        if isinstance(err, dict):
            message = err.get("message")
        elif isinstance(err, str):
            message = err
        if not message and isinstance(detail, str):
            message = detail
        elif not message and isinstance(detail, list) and detail:
            first = detail[0]
            if isinstance(first, dict):
                # Pydantic validation: [{"loc": [...], "msg": ...}]
                loc = ".".join(str(x) for x in (first.get("loc") or [])[1:]) or "request"
                message = f"{loc}: {first.get('msg') or 'invalid'}"
            else:
                message = str(first)
        elif not message and isinstance(detail, dict):
            message = detail.get("message") or detail.get("msg") or _json.dumps(
                detail, ensure_ascii=False,
            )
    elif text:
        message = text
    return _truncate(str(message)) if message else f"HTTP {status_code}"


def _parse_error(resp: httpx.Response) -> tuple[str, type[errors.APIStatusError], Any]:
    """Parses a response → (message, exception_class, response_body).

    Used by _status_error for both the sync and async clients: the status to
    exception mapping and the message extraction are the same.
    """
    text = ""
    try:
        text = resp.text
    except Exception:  # noqa: BLE001 — broken encoding: the message will be "HTTP <code>"
        text = ""
    body: Any = None
    try:
        body = _json.loads(text) if text else None
    except ValueError:
        body = _truncate(text, 2000) if text else None
    message = _error_message(body, text, resp.status_code)

    cls_map: dict[int, type[errors.APIStatusError]] = {
        400: errors.ValidationError,
        401: errors.AuthenticationError,
        402: errors.BillingError,
        403: errors.PermissionError,
        404: errors.NotFoundError,
        409: errors.ConflictError,
        422: errors.ValidationError,
        429: errors.RateLimitError,
    }
    cls = cls_map.get(resp.status_code)
    if cls is None:
        cls = errors.InternalServerError if resp.status_code >= 500 else errors.APIStatusError
    return message, cls, body


def _parse_retry_after(headers: Mapping[str, str]) -> float | None:
    """Retry-After in seconds: `retry-after-ms`, `retry-after` (seconds or an
    HTTP date). None if the header is missing or the value is unusable (negative,
    not a number, infinite)."""
    value: float | None = None
    raw_ms = headers.get("retry-after-ms")
    raw = headers.get("retry-after")
    try:
        if raw_ms:
            value = float(raw_ms) / 1000.0
        elif raw:
            try:
                value = float(raw)
            except ValueError:
                when = email.utils.parsedate_to_datetime(raw)
                value = when.timestamp() - time.time()
    except (TypeError, ValueError, OverflowError):
        return None
    if value is None or not math.isfinite(value) or value < 0:
        return None
    return value


class _RetryBudget:
    """When a retry is still allowed: the number of attempts, the call's overall
    deadline (an explicit method timeout) and the retry window (chat)."""

    def __init__(
        self, max_retries: int, deadline: float | None, retry_window: float | None,
    ) -> None:
        self.max_retries = max_retries
        self.deadline = deadline
        self.window_end = time.monotonic() + retry_window if retry_window is not None else None
        self.attempt = 0
        self.conflict_attempt = 0
        self.conflict_deadline: float | None = None

    def allows(self, delay: float) -> bool:
        """The retry goes out in `delay` seconds: the retry itself, not just the
        decision to make it, must fall within the retry window and the overall
        deadline."""
        now = time.monotonic()
        if self.window_end is not None and now + delay >= self.window_end:
            return False
        return self.deadline is None or now + delay < self.deadline

    def can_retry(self, delay: float) -> bool:
        return self.attempt < self.max_retries and self.allows(delay)

    def attempt_timeout(self, timeout: Any) -> Any:
        """The attempt timeout, cut down to what is left of the overall deadline."""
        if self.deadline is None:
            return timeout
        remaining = max(0.001, self.deadline - time.monotonic())
        if isinstance(timeout, httpx.Timeout):
            return httpx.Timeout(
                connect=_min_opt(timeout.connect, remaining),
                read=_min_opt(timeout.read, remaining),
                write=_min_opt(timeout.write, remaining),
                pool=_min_opt(timeout.pool, remaining),
            )
        return remaining if timeout is None else min(float(timeout), remaining)


def _min_opt(value: float | None, cap: float) -> float:
    return cap if value is None else min(value, cap)


def _deadline(timeout: float | None) -> float | None:
    return time.monotonic() + timeout if timeout is not None else None


def _set_header(headers: dict[str, str], name: str, value: str) -> None:
    """Sets a header case-insensitively: `authorization` and `Authorization` are
    one header, otherwise httpx would send both."""
    lower = name.lower()
    for key in [k for k in headers if k.lower() == lower]:
        del headers[key]
    headers[name] = value


def _get_header(headers: Mapping[str, str], name: str) -> str | None:
    lower = name.lower()
    for key, value in headers.items():
        if key.lower() == lower:
            return value
    return None


def _retry_delay(resp: httpx.Response, attempt: int) -> float | None:
    """Delay before a retry: Retry-After, or backoff if there is none. None: the
    server asks to wait longer than _MAX_RETRY_AFTER, so there is no retry."""
    retry_after = _parse_retry_after(resp.headers)
    if retry_after is None:
        return _backoff_delay(attempt)
    return retry_after if retry_after <= _MAX_RETRY_AFTER else None


def _generate_idempotency_key(user_key: str | None) -> str:
    """Returns user_key if given, otherwise generates `sdk-<uuid4>`.

    The `sdk-` prefix tells apart in logs a key generated by the client from
    one passed by the user.
    """
    if user_key:
        _validate_idempotency_key(user_key)
        return user_key
    return f"sdk-{uuid.uuid4()}"


def _validate_idempotency_key(key: str) -> None:
    """The server accepts keys of 8–256 characters; check before sending."""
    if not 8 <= len(key) <= 256:
        raise ValueError("idempotency_key must be 8-256 characters long")


def _retryable_transport_error(e: Exception, retry_sent_errors: bool) -> bool:
    if not isinstance(e, (httpx.NetworkError, httpx.TimeoutException)):
        return False  # protocol/proxy/invalid URL: a retry won't help
    return retry_sent_errors or isinstance(e, _NOT_SENT_ERRORS)


def _log_retry(
    method: str, path: str, attempt: int, max_retries: int, delay: float, reason: str,
) -> None:
    logger.info(
        "%s on %s %s (attempt %d of %d), retrying in %.2fs",
        reason, method, path, attempt + 1, max_retries + 1, delay,
    )


def _network_error(
    e: Exception, attempt: int, idem_key: str | None, stream: bool,
) -> errors.NetworkError:
    reason = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
    if isinstance(e, _NOT_SENT_ERRORS):
        message = f"Could not connect after {attempt + 1} attempts: {reason}"
    else:
        message = f"Network error after {attempt + 1} attempts: {reason}"
        if stream:
            message += (
                ". The request may have reached the server; a streamed response "
                "cannot be replayed"
            )
        elif idem_key:
            message += (
                f". The request may still be running on the server: repeat it with "
                f"idempotency_key={idem_key!r}, not a new key — the server returns the "
                f"result of the first request instead of starting a new one"
            )
    cls = errors.APITimeoutError if isinstance(e, httpx.TimeoutException) else errors.NetworkError
    return cls(message, idempotency_key=idem_key)


def _status_error(resp: httpx.Response, idem_key: str | None) -> errors.APIStatusError:
    message, cls, body = _parse_error(resp)
    err = cls(
        message, status_code=resp.status_code, response_body=body,
        idempotency_key=idem_key, headers=dict(resp.headers),
        request_id=resp.headers.get("x-request-id"),
    )
    err.retry_after = _parse_retry_after(resp.headers)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        detail = body["error"]
        for name in ("code", "type", "param"):
            value = detail.get(name)
            if isinstance(value, str):
                setattr(err, name, value)
        # 504 from /v1/images: the task is running and will be charged; this is its id.
        task_id = detail.get("task_id")
        if isinstance(task_id, str) and task_id:
            err.task_id = task_id
    return err


def _require_secret(data: Any) -> str:
    secret = data.get("secret") if isinstance(data, dict) else None
    if not isinstance(secret, str) or not secret:
        raise errors.APIResponseValidationError(
            "Server response has no webhook secret", response_body=data,
        )
    return secret


def _decode_json(resp: httpx.Response, idem_key: str | None) -> Any:
    if resp.status_code == 204 or not resp.content:
        return None
    try:
        return resp.json()
    except ValueError as e:
        raise errors.APIResponseValidationError(
            f"Invalid JSON in HTTP {resp.status_code} response",
            status_code=resp.status_code, response_body=_truncate(resp.text, 2000),
            idempotency_key=idem_key, headers=dict(resp.headers),
            request_id=resp.headers.get("x-request-id"),
        ) from e


def _normalize_base_url(base_url: str) -> str:
    url = base_url.rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"base_url must be an http(s) URL, got {base_url!r}")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
        warnings.warn(
            f"base_url should not end with /v1 (the SDK adds it where needed); "
            f"using {url!r}",
            UserWarning,
            stacklevel=3,
        )
    return url


def _long_timeout(
    client_timeout: Any,
    timeout: float | None,
    minimum: float = DEFAULT_LONG_REQUEST_TIMEOUT,
) -> httpx.Timeout:
    """Timeout for long requests: read is `timeout` or at least `minimum`,
    connect is the client's regular timeout."""
    if isinstance(client_timeout, httpx.Timeout):
        connect, base = client_timeout.connect, client_timeout.read
    else:
        connect = base = client_timeout
    if timeout is not None:
        read = timeout
    elif base is None:
        read = None  # the client has no timeout: leave it that way
    else:
        read = max(base, minimum)
    if connect is not None and read is not None:
        connect = min(connect, read)
    return httpx.Timeout(read, connect=connect)
