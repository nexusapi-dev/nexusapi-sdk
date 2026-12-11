"""`client.webhooks`: the webhook signing secret."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import webhooks as _webhooks
from .._http import _require_secret
from ..types import (
    WebhookEvent,
)
from ._base import _AsyncResource, _Resource


class _WebhooksMixin:
    _client: Any

    def _secrets(self, secret: _webhooks.Secrets | None) -> _webhooks.Secrets:
        """The passed secret(s); without them, the secret of this client's key."""
        if secret is None or secret == "":
            return _webhooks.secret_from_api_key(self._client._api_key)
        return secret


class Webhooks(_WebhooksMixin, _Resource):
    """Webhook signatures: the secret and verification of incoming requests.

    If the service receiving webhooks knows the API key, the simplest option is
    `client.webhooks.unwrap(body, headers)`: the secret is derived from the client's key.
    A service without the key uses `nexusapi.webhooks.unwrap(body, headers, secret=...)`
    with the secret from `client.webhooks.secret()`.
    """

    def secret(self) -> str:
        """GET /webhooks/secret: the `whsec_…` secret for tasks of this key."""
        data = self._client._request("GET", "/webhooks/secret")
        return _require_secret(data)

    def unwrap(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: _webhooks.Secrets | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> WebhookEvent:
        """Verifies the webhook signature and returns the event. `payload` is the raw
        request body. Without `secret`, the secret of this client's key is used;
        `secret` may be a list (after an API key change: the new and the old secret).

        Raises:
            WebhookVerificationError: the signature check failed.
        """
        return _webhooks.unwrap(
            payload, headers, self._secrets(secret),
            tolerance=tolerance,
        )

    def verify_signature(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: _webhooks.Secrets | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> None:
        """Only verifies the signature (does not parse the body). See unwrap()."""
        _webhooks.verify_signature(
            payload, headers, self._secrets(secret),
            tolerance=tolerance,
        )


class AsyncWebhooks(_WebhooksMixin, _AsyncResource):
    """Async version of Webhooks: secret() is a coroutine, signature verification is
    synchronous (it is pure computation without network access)."""

    async def secret(self) -> str:
        data = await self._client._request("GET", "/webhooks/secret")
        return _require_secret(data)

    def unwrap(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: _webhooks.Secrets | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> WebhookEvent:
        return _webhooks.unwrap(
            payload, headers, self._secrets(secret),
            tolerance=tolerance,
        )

    def verify_signature(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: _webhooks.Secrets | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> None:
        _webhooks.verify_signature(
            payload, headers, self._secrets(secret),
            tolerance=tolerance,
        )
