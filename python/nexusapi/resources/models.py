"""`client.models`: публичный каталог моделей GET /public/models."""
from __future__ import annotations

from ..types import (
    ModelInfo,
)
from ._base import _AsyncResource, _Resource


class Models(_Resource):
    def list(self) -> list[ModelInfo]:
        """Возвращает каталог моделей с ценами. Использует публичный
        /public/models (без ключа). Список в OpenAI-формате — client.v1.models.list()."""
        data = self._client._request("GET", "/public/models", auth=False)
        return list(data or [])


class AsyncModels(_AsyncResource):
    async def list(self) -> list[ModelInfo]:
        data = await self._client._request("GET", "/public/models", auth=False)
        return list(data or [])
