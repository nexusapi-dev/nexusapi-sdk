"""Base resource classes and request body building."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .._client import AsyncNexusClient, NexusClient


def _build_body(required: dict[str, Any], optional: dict[str, Any]) -> dict[str, Any]:
    """Body of a /v1 request: required fields + optional ones that are not None."""
    body = dict(required)
    for k, v in optional.items():
        if v is not None:
            body[k] = v
    return body


class _Resource:
    """Shared base class for resources: gives access to the client."""
    def __init__(self, client: NexusClient):
        self._client = client


class _AsyncResource:
    def __init__(self, client: AsyncNexusClient):
        self._client = client
