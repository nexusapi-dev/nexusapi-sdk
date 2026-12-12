"""SDK exception hierarchy.

All exceptions inherit from NexusError, so `except NexusError` catches everything.

    NexusError
    ├── APIStatusError              HTTP error response (has status_code)
    │   ├── ValidationError         400 / 422
    │   ├── AuthenticationError     401 (also no API key when creating the client)
    │   ├── BillingError            402
    │   ├── PermissionError         403 (exported as NexusPermissionError)
    │   ├── NotFoundError           404
    │   ├── ConflictError           409
    │   ├── RateLimitError          429
    │   └── InternalServerError     5xx
    ├── NetworkError                no response: connection failed or dropped
    │   └── APITimeoutError         request timeout expired
    ├── APIResponseValidationError  response in an unexpected format
    ├── StreamError                 error inside an SSE stream
    ├── TimeoutError                task.wait() gave up waiting (NexusTimeoutError)
    ├── TaskFailedError             task finished with an error
    └── WebhookVerificationError    webhook signature failed verification
"""
from collections.abc import Mapping
from typing import Any


class NexusError(Exception):
    """Base SDK exception.

    Attributes (any of them may be None):
        status_code: HTTP status of the response.
        response_body: response body (a dict if the server returned JSON).
        headers: response headers.
        request_id: X-Request-Id of the response; include it when contacting support.
        code, type, param: fields of the OpenAI-format error object (/v1). For a
            failed task (TaskFailedError, a 500 from /v1/images) `code` is the
            reason code, see ERROR_CODES.
        idempotency_key: the request's idempotency key. The server binds
            generations (/generate, /v1/images, /v1/videos) to the key: a retry
            with the same key returns the same task and does not charge a second
            time, even after a 5xx or a dropped connection. For chat the server
            stores a successful response and a 424 (the outcome at the model is
            unknown): a retry with the same key returns them and does not call
            the model again. After a 503 nothing was sent or charged; after a
            500 a retry may call the model again.
        task_id, task: the task the error refers to (waiting for a task,
            504 from /v1/images).
        retry_after: seconds from the response's Retry-After header: how long
            to wait before trying again (for example, a 503 while a model is
            switched off; nothing was charged). The SDK itself waits out at most
            60 s before a retry; if the server asks for longer, the error is
            raised at once.
    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        response_body: Any | None = None,
        idempotency_key: str | None = None,
        headers: Mapping[str, str] | None = None,
        request_id: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.response_body = response_body
        self.idempotency_key = idempotency_key
        self.headers = headers
        self.request_id = request_id
        self.code: str | None = None
        self.type: str | None = None
        self.param: str | None = None
        self.task_id: str | None = None
        self.task: Any = None
        self.retry_after: float | None = None

    def __repr__(self) -> str:
        parts = [f"message={self.message!r}", f"status_code={self.status_code!r}"]
        if self.request_id:
            parts.append(f"request_id={self.request_id!r}")
        return f"{self.__class__.__name__}({', '.join(parts)})"


class APIStatusError(NexusError):
    """The API returned an HTTP error. Subclasses are per status; other statuses
    (for example, 413 or 424) arrive as APIStatusError."""


class AuthenticationError(APIStatusError):
    """401: the API key is invalid or revoked (or missing when creating the client)."""


class PermissionError(APIStatusError):
    """403: API key restrictions (IP / allowed_models)."""


class BillingError(APIStatusError):
    """402: insufficient balance."""


class RateLimitError(APIStatusError):
    """429: the API key's rate_limit_per_min is exceeded."""


class ValidationError(APIStatusError):
    """400/422: invalid request parameters."""


class NotFoundError(APIStatusError):
    """404: task / API key / model not found."""


class ConflictError(APIStatusError):
    """409: a request with this idempotency key is still running on the server.

    If the 409 was caused by the SDK's own retry, the SDK waits up to ~2 minutes
    for the first request to finish. Retry later with the same key: the server
    returns the result of the first request.
    """


class InternalServerError(APIStatusError):
    """5xx: server-side error (after the SDK's retries)."""


class NetworkError(NexusError):
    """No response: the connection failed or was dropped, and the SDK's retries
    are exhausted. If the request may have been sent, retry with the same
    `idempotency_key`; see NexusError.idempotency_key."""


class APITimeoutError(NetworkError):
    """The request timeout expired (connecting or waiting for the response)."""


class APIResponseValidationError(NexusError):
    """The server response is in an unexpected format: not JSON (for example, a
    proxy's HTML page) or missing a required field. `.response_body` is the start
    of the response body."""


class StreamError(NexusError):
    """An error the server sent inside an SSE stream (after 200 OK).

    `.response_body` is the whole event, for example
    `{"error": {"message", "type", "code"}}`.
    """


class TimeoutError(NexusError):
    """Task.wait() passed its deadline before the task finished (client-side).

    The task keeps running: use `.task_id` / `.task` to wait for it later
    instead of creating (and paying for) a new one.
    """


class TaskFailedError(NexusError):
    """The task finished with status='failed': the provider could not generate.

    The money has already been refunded to the API key. `.code` is the reason
    code (see ERROR_CODES; None if the server gave none, e.g. for tasks that
    failed before 13.12.2026), `.response_body["error"]` the text for the
    user, `.task_id` the task.
    Codes in REQUEST_ERROR_CODES mean the cause is in the request: change it
    before trying again.
    """


#: Reason codes of a failed task: `Task.error_code`, `TaskFailedError.code`,
#: `error_code` of the webhook, `error.code` of a /v1 video and of a 500 from
#: /v1/images. One code for all models. The server may add new codes: treat an
#: unknown one as "unmapped".
ERROR_CODES: tuple[str, ...] = (
    # The cause is in the request.
    "content_moderation",
    "copyright_restricted",
    "input_download_failed",
    "input_invalid",
    "invalid_parameters",
    # The cause is in the model, the provider or the service: try again later.
    "no_media_generated",
    "provider_unavailable",
    "generation_timeout",
    "generation_failed",
    "mode_paused",
    "price_check_failed",
    "internal_error",
    "client_disconnected",
    # The provider's answer was not recognized.
    "unmapped",
)

#: Codes whose cause is in the request (moderation, copyright, the input file or
#: link, the parameters): the same request fails again, change it first. Retry
#: with a new idempotency key: the same key returns the same failed task.
REQUEST_ERROR_CODES: frozenset[str] = frozenset(ERROR_CODES[:5])


class WebhookVerificationError(NexusError):
    """The webhook signature failed verification: headers are missing, the
    signature does not match, or the request is too old. Reject such a request
    (respond with 400)."""
