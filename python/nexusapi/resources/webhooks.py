"""`client.webhooks`: секрет подписи вебхуков."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .. import webhooks as _webhooks
from .._http import _require_secret
from ..types import (
    WebhookEvent,
)
from ._base import _AsyncResource, _Resource


class Webhooks(_Resource):
    """Подпись вебхуков: секрет и проверка входящих запросов.

    Если сервис, принимающий вебхуки, знает API-ключ, проще всего
    `client.webhooks.unwrap(body, headers)`: секрет вычисляется из ключа клиента.
    Сервису без ключа — `nexusapi.webhooks.unwrap(body, headers, secret=...)`
    с секретом из `client.webhooks.secret()`.
    """

    def secret(self) -> str:
        """GET /webhooks/secret — секрет `whsec_…` для задач этого ключа."""
        data = self._client._request("GET", "/webhooks/secret")
        return _require_secret(data)

    def unwrap(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: str | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> WebhookEvent:
        """Проверяет подпись вебхука и возвращает событие. `payload` — сырое тело
        запроса. Без `secret` берётся секрет ключа этого клиента.

        Raises:
            WebhookVerificationError: подпись не прошла проверку.
        """
        return _webhooks.unwrap(
            payload, headers, secret or _webhooks.secret_from_api_key(self._client._api_key),
            tolerance=tolerance,
        )

    def verify_signature(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: str | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> None:
        """Только проверка подписи (без разбора тела). См. unwrap()."""
        _webhooks.verify_signature(
            payload, headers, secret or _webhooks.secret_from_api_key(self._client._api_key),
            tolerance=tolerance,
        )


class AsyncWebhooks(_AsyncResource):
    """Async-вариант Webhooks: secret() — корутина, проверка подписи синхронная
    (это чистые вычисления без сети)."""

    async def secret(self) -> str:
        data = await self._client._request("GET", "/webhooks/secret")
        return _require_secret(data)

    def unwrap(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: str | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> WebhookEvent:
        return _webhooks.unwrap(
            payload, headers, secret or _webhooks.secret_from_api_key(self._client._api_key),
            tolerance=tolerance,
        )

    def verify_signature(
        self,
        payload: _webhooks.Payload,
        headers: Mapping[str, Any],
        *,
        secret: str | None = None,
        tolerance: float = _webhooks.DEFAULT_TOLERANCE,
    ) -> None:
        _webhooks.verify_signature(
            payload, headers, secret or _webhooks.secret_from_api_key(self._client._api_key),
            tolerance=tolerance,
        )
