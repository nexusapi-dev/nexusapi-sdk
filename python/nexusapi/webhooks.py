"""NexusAPI webhook signature verification.

Each webhook arrives with the headers::

    X-Nexus-Timestamp: 1764288000
    X-Nexus-Signature: v1=<hex HMAC-SHA256(secret, "{timestamp}.{raw body}")>

The secret is `whsec_…`: `client.webhooks.secret()` (GET /webhooks/secret) returns it,
and it is also derived from the API key the task was created with. The key cannot be
recovered from the secret, so a service that only receives webhooks needs just the
secret.

Example (FastAPI)::

    from nexusapi import webhooks

    @app.post("/nexus-callback")
    async def callback(request: Request):
        body = await request.body()  # the raw bytes, not request.json()
        try:
            event = webhooks.unwrap(body, request.headers, secret=WEBHOOK_SECRET)
        except webhooks.WebhookVerificationError:
            raise HTTPException(400)
        ...

The signature and timestamp protect against forged and replayed requests;
you can still double-check the task result with `client.tasks.get`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import time
from collections.abc import Mapping
from typing import Any, cast

from .errors import WebhookVerificationError
from .types import WebhookEvent

SIGNATURE_HEADER = "X-Nexus-Signature"
TIMESTAMP_HEADER = "X-Nexus-Timestamp"
SIGNATURE_VERSION = "v1"
SECRET_PREFIX = "whsec_"
#: Allowed clock difference between the sender and the receiver, s.
DEFAULT_TOLERANCE = 300

_DERIVATION_LABEL = b"nexus-webhook-signing-v1"

Payload = bytes | bytearray | str


def secret_from_api_key(api_key: str) -> str:
    """The webhook signing secret for tasks of this API key (without a request to the API).

    The same one GET /webhooks/secret returns.
    """
    if not api_key:
        raise ValueError("api_key is required")
    digest = hmac.new(api_key.encode("utf-8"), _DERIVATION_LABEL, hashlib.sha256).hexdigest()
    return SECRET_PREFIX + digest


def _header(headers: Mapping[str, Any], name: str) -> str | None:
    """Case-insensitive header value (dict, Starlette, Werkzeug, httpx…)."""
    value = headers.get(name)
    if value is None:
        lower = name.lower()
        for key, item in headers.items():
            if isinstance(key, str) and key.lower() == lower:
                value = item
                break
    if isinstance(value, (list, tuple)):
        value = ",".join(str(v) for v in value)
    return None if value is None else str(value)


def _payload_bytes(payload: Payload) -> bytes:
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return bytes(payload)


def verify_signature(
    payload: Payload,
    headers: Mapping[str, Any],
    secret: str,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
    now: float | None = None,
) -> None:
    """Verifies the webhook signature. Returns nothing; on failure raises
    WebhookVerificationError.

    Args:
        payload: the raw request body (bytes), exactly as received, without
            re-serializing the JSON.
        headers: the request headers (any mapping, case does not matter).
        secret: the `whsec_…` secret.
        tolerance: by how many seconds the timestamp may differ from the current
            time. 0 or less: do not check the time (not recommended).
    """
    if not secret:
        raise WebhookVerificationError("Webhook secret is empty")
    timestamp_raw = _header(headers, TIMESTAMP_HEADER)
    signature_raw = _header(headers, SIGNATURE_HEADER)
    if not timestamp_raw or not signature_raw:
        raise WebhookVerificationError(
            f"Missing {TIMESTAMP_HEADER} or {SIGNATURE_HEADER} header"
        )
    try:
        timestamp = int(timestamp_raw.strip())
    except ValueError as e:
        raise WebhookVerificationError(f"Invalid {TIMESTAMP_HEADER} header") from e
    if math.isnan(tolerance):
        raise ValueError("tolerance must be a number of seconds")
    if tolerance > 0:
        current = time.time() if now is None else now
        if abs(current - timestamp) > tolerance:
            raise WebhookVerificationError(
                f"Webhook timestamp is outside the tolerance of {tolerance:g}s"
            )
    signed = str(timestamp).encode("ascii") + b"." + _payload_bytes(payload)
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    for part in signature_raw.split(","):
        version, _, value = part.strip().partition("=")
        value = value.strip()
        # compare_digest on str accepts only ASCII; other characters just mean a wrong signature.
        if version == SIGNATURE_VERSION and value.isascii() and hmac.compare_digest(value, expected):
            return
    raise WebhookVerificationError("Webhook signature does not match")


def unwrap(
    payload: Payload,
    headers: Mapping[str, Any],
    secret: str,
    *,
    tolerance: float = DEFAULT_TOLERANCE,
) -> WebhookEvent:
    """Verifies the signature and returns the event (`task_id`, `status`, `result`, `error`).

    Raises:
        WebhookVerificationError: the signature check failed or the body is not a JSON object.
    """
    verify_signature(payload, headers, secret, tolerance=tolerance)
    try:
        event = json.loads(_payload_bytes(payload))
    except ValueError as e:
        raise WebhookVerificationError("Webhook body is not valid JSON") from e
    if not isinstance(event, dict):
        raise WebhookVerificationError("Webhook body is not a JSON object")
    return cast(WebhookEvent, event)


__all__ = [
    "DEFAULT_TOLERANCE",
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "WebhookVerificationError",
    "secret_from_api_key",
    "unwrap",
    "verify_signature",
]
