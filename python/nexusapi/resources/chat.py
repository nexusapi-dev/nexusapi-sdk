"""`client.chat.completions`: OpenAI-совместимый чат, обычный ответ и SSE-стрим."""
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
    """POST /v1/chat/completions — текстовые модели (Claude, GPT) в формате OpenAI."""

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
        """Ответ модели. Без stream — dict в формате OpenAI `chat.completion`
        (`reply["choices"][0]["message"]["content"]`, `reply["usage"]`).
        С `stream=True` — Stream с чанками `chat.completion.chunk`.

        Args:
            model: например "claude-sonnet-5", "gpt-6-luna". Список —
                client.v1.models.list() или docs.nexusapi.dev/models/llm.
            messages: сообщения OpenAI Chat Completions (в т.ч. блоки
                image_url для моделей с Vision).
            stream: True — SSE-стрим.
            idempotency_key: без стрима SDK генерирует ключ сам, и повтор
                после сбоя вернёт тот же ответ без второго списания. Для
                стрима ключ уходит, только если передан явно.
            timeout: таймаут чтения ответа, с. По умолчанию не меньше 600.
            **extras: max_tokens, temperature, tools, tool_choice,
                response_format, reasoning_effort и другие поля OpenAI API —
                передаются как есть.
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
    """Async-вариант ChatCompletions: тот же контракт, `await` и `async for`."""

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
