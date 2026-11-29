"""`client.chat.completions`: OpenAI-compatible chat, regular response and SSE stream."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, cast, overload

from .._constants import _CHAT_RETRY_STATUSES, _CHAT_RETRY_WINDOW, _SAFE_RETRY_STATUSES
from .._http import _deadline, _generate_idempotency_key, _validate_idempotency_key
from .._streaming import AsyncStream, Stream
from ..types import (
    ChatCompletion,
)
from ._base import _AsyncResource, _build_body, _Resource

if TYPE_CHECKING:
    from .._client import AsyncNexusClient, NexusClient


class ChatCompletions(_Resource):
    """POST /v1/chat/completions: text models (Claude, GPT) in the OpenAI format."""

    @overload
    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: Literal[False] = False,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion: ...

    @overload
    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: Literal[True],
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> Stream: ...

    @overload
    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: bool,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion | Stream: ...

    def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: bool = False,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion | Stream:
        """The model's reply. Without stream, a dict in the OpenAI `chat.completion` format
        (`reply["choices"][0]["message"]["content"]`, `reply["usage"]`).
        With `stream=True`, a Stream of `chat.completion.chunk` chunks.

        Args:
            model: for example "claude-sonnet-5", "gpt-6-luna". For the list, see
                client.v1.models.list() or docs.nexusapi.dev/models/llm.
            messages: OpenAI Chat Completions messages (including image_url
                blocks for models with Vision).
            stream: True for an SSE stream.
            idempotency_key: without a stream the SDK generates the key itself. A
                retry with the same key returns the saved response (a successful
                one, or 424 if the outcome at the model is unknown) and does not
                call the model again. For a stream the key is sent only if passed
                explicitly.
            timeout: read timeout for the response, s. At least 600 by default.
            **extras: max_tokens, temperature, tools, tool_choice,
                response_format, reasoning_effort and other OpenAI API fields,
                passed as is.
        """
        body = _build_body({"model": model, "messages": messages}, extras)
        read_timeout = self._client._long_timeout(timeout)
        deadline = _deadline(timeout)
        if stream:
            body["stream"] = True
            headers = {"Accept": "text/event-stream"}
            if idempotency_key:
                _validate_idempotency_key(idempotency_key)
                headers["Idempotency-Key"] = idempotency_key
            resp = self._client._send(
                "POST", "/v1/chat/completions", json=body, extra_headers=headers,
                timeout=read_timeout, retry_statuses=_SAFE_RETRY_STATUSES, stream=True,
                deadline=deadline,
            )
            return Stream(resp)
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(ChatCompletion | Stream, self._client._request(
            "POST", "/v1/chat/completions", json=body, extra_headers=headers,
            timeout=read_timeout, retry_statuses=_CHAT_RETRY_STATUSES,
            deadline=deadline, retry_window=_CHAT_RETRY_WINDOW,
        ))


class Chat:
    def __init__(self, client: NexusClient):
        self.completions = ChatCompletions(client)


class AsyncChatCompletions(_AsyncResource):
    """Async version of ChatCompletions: the same contract, with `await` and `async for`."""

    @overload
    async def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: Literal[False] = False,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion: ...

    @overload
    async def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: Literal[True],
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> AsyncStream: ...

    @overload
    async def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: bool,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion | AsyncStream: ...

    async def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        stream: bool = False,
        idempotency_key: str | None = None,
        timeout: float | None = None,
        **extras: Any,
    ) -> ChatCompletion | AsyncStream:
        body = _build_body({"model": model, "messages": messages}, extras)
        read_timeout = self._client._long_timeout(timeout)
        deadline = _deadline(timeout)
        if stream:
            body["stream"] = True
            headers = {"Accept": "text/event-stream"}
            if idempotency_key:
                _validate_idempotency_key(idempotency_key)
                headers["Idempotency-Key"] = idempotency_key
            resp = await self._client._send(
                "POST", "/v1/chat/completions", json=body, extra_headers=headers,
                timeout=read_timeout, retry_statuses=_SAFE_RETRY_STATUSES, stream=True,
                deadline=deadline,
            )
            return AsyncStream(resp)
        headers = {"Idempotency-Key": _generate_idempotency_key(idempotency_key)}
        return cast(ChatCompletion | AsyncStream, await self._client._request(
            "POST", "/v1/chat/completions", json=body, extra_headers=headers,
            timeout=read_timeout, retry_statuses=_CHAT_RETRY_STATUSES,
            deadline=deadline, retry_window=_CHAT_RETRY_WINDOW,
        ))


class AsyncChat:
    def __init__(self, client: AsyncNexusClient):
        self.completions = AsyncChatCompletions(client)
