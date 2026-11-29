"""`client.models`: the public model catalog, GET /public/models."""
from __future__ import annotations

from ..types import (
    ModelInfo,
)
from ._base import _AsyncResource, _Resource


class Models(_Resource):
    def list(self) -> list[ModelInfo]:
        """Returns the model catalog with prices. Uses the public /public/models
        (no key). For a list in the OpenAI format, use client.v1.models.list()."""
        data = self._client._request("GET", "/public/models", auth=False)
        return list(data or [])


class AsyncModels(_AsyncResource):
    async def list(self) -> list[ModelInfo]:
        data = await self._client._request("GET", "/public/models", auth=False)
        return list(data or [])
