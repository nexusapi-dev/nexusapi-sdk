"""`client.templates`: ready-made video templates, GET /public/templates."""
from __future__ import annotations

from typing import cast
from urllib.parse import quote

from ..types import TemplateInfo
from ._base import _AsyncResource, _Resource


def _template_path(key: str) -> str:
    if not key:
        raise ValueError("template key is required")
    return f"/public/templates/{quote(str(key), safe='')}"


class Templates(_Resource):
    """Ready-made video templates (the request is sent without the API key).

    A template fixes the prompt, the source video and the settings; you only
    swap in your images. Run one with
    `client.videos.create(model=template["defaults"]["model_name"],
    template_key=template["key"], image_urls=[...])` and no `prompt`: pass exactly
    `template["image_count"]` HTTPS URLs, in the order of `template["slots"]`.
    """

    def list(self) -> list[TemplateInfo]:
        """GET /public/templates: all templates."""
        data = self._client._request("GET", "/public/templates", auth=False)
        return list(data or [])

    def get(self, key: str) -> TemplateInfo:
        """GET /public/templates/{key}: one template. A key of an earlier version
        of the template also works; the response has the current key.

        Raises:
            NotFoundError: there is no such template.
        """
        return cast(TemplateInfo, self._client._request("GET", _template_path(key), auth=False))


class AsyncTemplates(_AsyncResource):
    async def list(self) -> list[TemplateInfo]:
        data = await self._client._request("GET", "/public/templates", auth=False)
        return list(data or [])

    async def get(self, key: str) -> TemplateInfo:
        return cast(
            TemplateInfo, await self._client._request("GET", _template_path(key), auth=False),
        )
