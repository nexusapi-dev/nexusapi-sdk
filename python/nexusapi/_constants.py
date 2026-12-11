"""Defaults, retry status codes, version and User-Agent."""
from __future__ import annotations

import logging
import platform
from importlib.metadata import PackageNotFoundError, version

import httpx

DEFAULT_BASE_URL = "https://nexusapi.dev"
#: Environment variables the client reads the API key and API address from.
ENV_API_KEY = "NEXUSAPI_API_KEY"
ENV_BASE_URL = "NEXUSAPI_BASE_URL"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 2

# Default poll intervals for Task.wait: shorter for image models (~5-15s),
# longer for video (minutes).
DEFAULT_VIDEO_POLL_INTERVAL = 3.0
DEFAULT_IMAGE_POLL_INTERVAL = 1.5
DEFAULT_VIDEO_WAIT_TIMEOUT = 600.0  # 10 min
# Images are usually ready in 10-60 s, but Seedream Pro takes up to 540 s.
DEFAULT_IMAGE_WAIT_TIMEOUT = 600.0  # 10 min

# The server holds synchronous /v1 requests (chat, /v1/images/generations) for a
# long time: images up to 180 s (Seedream Pro up to 540 s), an LLM reply takes
# minutes. Their read timeout is at least 600 s (the API proxy limit); connecting
# uses the client's regular timeout.
DEFAULT_LONG_REQUEST_TIMEOUT = 600.0

# For some models POST /generate checks the input files before responding (up to
# about 100 s).
DEFAULT_GENERATE_TIMEOUT = 120.0

# The longest Retry-After the SDK waits out before a retry. If the server asks to
# wait longer (a model is switched off for a few minutes), a retry right away
# would fail the same way, so the error is raised at once with `retry_after`.
_MAX_RETRY_AFTER = 60.0
# How long to wait for the server to finish the first request if the SDK's own
# retry got a 409 "still running".
_CONFLICT_WAIT_BUDGET = 120.0
_MAX_ERROR_MESSAGE = 500

logger = logging.getLogger("nexusapi")

# Statuses we retry. 429 is the rate limit (give it time to clear),
# 5xx is server instability that may go away on its own.
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

# The server binds generations (/generate, /v1/images, /v1/videos) to the
# idempotency key: a retry after a 5xx or a dropped connection returns the same
# task, and after a 504 from /v1/images the retry keeps waiting for it. So we
# retry them as usual.
#
# Chat is not bound to a task. The server stores two chat responses under the key:
# a successful one, and 424 when the request reached the model provider but no
# complete answer came back (a retry with the same key gets the same 424 and is
# not sent again; 424 is not retried). 503 means the request did not reach the
# provider or the provider rejected it: nothing is charged, so a retry is safe.
# 502/504 come from the proxy while the server is still working: a retry with the
# same key gets a 409 (the SDK waits) or the stored response. A 500 may come after
# the model was called and is not stored, so we don't retry it.
_CHAT_RETRY_STATUSES = frozenset({429, 502, 503, 504})
#
# The idempotency key lock on the server lives 900 s: after that a chat retry
# could run the model a second time while the first request is still going.
# Retries and waiting on a 409 for chat happen only in the first 840 s of the
# call (leaving a margin before the lock expires).
_CHAT_RETRY_WINDOW = 840.0

# For /v1/images a 500 means the task finished with an error: a retry with the
# same key returns the same failed task. Other 5xx are retried.
_IMAGES_RETRY_STATUSES = frozenset({429, 502, 503, 504})

# The server does not store an SSE stream at all: we retry only responses that
# arrived before generation started.
_SAFE_RETRY_STATUSES = frozenset({429, 503})

# Errors where the request is guaranteed not to have reached the server. Only
# these are retried for an SSE stream: a stream cannot be resent from the middle.
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _get_version() -> str:
    """Package version from the installed metadata. Used in the User-Agent."""
    try:
        return version("nexusapi-sdk")
    except PackageNotFoundError:
        return "0.0.0+unknown"


VERSION = _get_version()
_USER_AGENT = f"nexusapi-python/{VERSION} python/{platform.python_version()}"


class NotGiven:
    """The "not given" value for with_options() (as opposed to None)."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "NOT_GIVEN"


NOT_GIVEN = NotGiven()
