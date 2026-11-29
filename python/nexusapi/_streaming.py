"""Chat SSE stream: event parsing, assembling the final response, Stream and AsyncStream."""
from __future__ import annotations

import copy
import json as _json
import re
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator, Mapping
from typing import Any, cast

import httpx

from . import errors
from .types import (
    ChatCompletion,
    ChatCompletionChunk,
)

_LINE_BREAK = re.compile(r"\r\n|\r|\n")


class _SSEDecoder:
    """Parses a text stream into the payloads of SSE `data:` events.

    Our own parser instead of `iter_lines()`, so as not to depend on how different
    httpx versions yield empty lines (and an empty line is an event boundary).
    """

    def __init__(self) -> None:
        self._pending = ""
        self._data: list[str] = []

    def feed(self, chunk: str) -> list[str]:
        text = self._pending + chunk
        # A trailing '\r' may be the first half of '\r\n': wait for the next piece.
        hold_cr = text.endswith("\r")
        if hold_cr:
            text = text[:-1]
        lines = _LINE_BREAK.split(text)
        self._pending = lines.pop() + ("\r" if hold_cr else "")
        events: list[str] = []
        for line in lines:
            event = self._line(line)
            if event is not None:
                events.append(event)
        return events

    def flush(self) -> list[str]:
        events: list[str] = []
        if self._pending:
            event = self._line(self._pending.rstrip("\r"))
            self._pending = ""
            if event is not None:
                events.append(event)
        if self._data:
            events.append("\n".join(self._data))
            self._data = []
        return events

    def _line(self, line: str) -> str | None:
        if line == "":
            if not self._data:
                return None
            event = "\n".join(self._data)
            self._data = []
            return event
        if line.startswith(":"):
            return None  # comment / keep-alive
        name, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if name == "data":
            self._data.append(value)
        return None


_STREAM_DONE = object()


def _decode_stream_event(payload: str) -> Any:
    """`[DONE]` → _STREAM_DONE; JSON chunk → dict; error inside the stream → StreamError."""
    if payload.strip() == "[DONE]":
        return _STREAM_DONE
    try:
        event = _json.loads(payload)
    except ValueError as e:
        raise errors.StreamError(
            f"Malformed stream event: {payload[:200]!r}", response_body=payload,
        ) from e
    if isinstance(event, dict) and isinstance(event.get("error"), dict):
        raise errors.StreamError(
            event["error"].get("message") or "Stream error", response_body=event,
        )
    return event


_UNSET = object()


def _choice_index(value: Any) -> int:
    return value if type(value) is int and value >= 0 else 0


def _merge_fragment(target: dict[str, Any], fragment: Mapping[str, Any]) -> None:
    """Merges a delta the same way the server does: strings are appended (except
    `role`, `id`, `type`, which are replaced), dicts are merged, lists are extended,
    everything else is replaced. `None` does not overwrite a value already received."""
    for key, value in fragment.items():
        if value is None:
            target.setdefault(key, None)
            continue
        old = target.get(key)
        if isinstance(value, str):
            if key in ("role", "id", "type"):
                target[key] = value
            else:
                target[key] = (old if isinstance(old, str) else "") + value
        elif isinstance(value, Mapping):
            if not isinstance(old, dict):
                old = target[key] = {}
            _merge_fragment(old, value)
        elif isinstance(value, list):
            if not isinstance(old, list):
                old = target[key] = []
            old.extend(copy.deepcopy(value))
        else:
            target[key] = copy.deepcopy(value)


class _ChunkAccumulator:
    """Assembles `chat.completion.chunk` chunks into one `chat.completion` response
    by the same rules the server uses for a regular response: text, reasoning,
    refusal, logprobs and tool calls (their pieces are joined by `index`),
    finish_reason and usage. Unknown fields are not lost."""

    def __init__(self) -> None:
        self.result: dict[str, Any] = {"object": "chat.completion"}
        self.choices: dict[int, dict[str, Any]] = {}
        self.tools: dict[int, dict[int, dict[str, Any]]] = {}

    def add(self, chunk: Any) -> None:
        if not isinstance(chunk, Mapping):
            return
        for key, value in chunk.items():
            if key not in ("object", "choices", "usage"):
                self.result[key] = copy.deepcopy(value)
        if chunk.get("usage") is not None:
            self.result["usage"] = copy.deepcopy(chunk["usage"])
        for choice in chunk.get("choices") or []:
            if not isinstance(choice, Mapping):
                continue
            index = _choice_index(choice.get("index"))
            target = self.choices.setdefault(index, {
                "index": index, "message": {"role": "assistant", "content": None}, "finish_reason": None,
            })
            raw_delta = choice.get("delta")
            delta = dict(raw_delta) if isinstance(raw_delta, Mapping) else {}
            fragments = delta.pop("tool_calls", None)
            _merge_fragment(target["message"], delta)
            if isinstance(fragments, list):
                tools = self.tools.setdefault(index, {})
                for tool in fragments:
                    if isinstance(tool, Mapping):
                        slot = tools.setdefault(_choice_index(tool.get("index")), {})
                        _merge_fragment(slot, {k: v for k, v in tool.items() if k != "index"})
            if choice.get("finish_reason") is not None:
                target["finish_reason"] = choice["finish_reason"]
            logprobs = choice.get("logprobs", _UNSET)
            if isinstance(logprobs, Mapping):
                if not isinstance(target.get("logprobs"), dict):
                    target["logprobs"] = {}
                _merge_fragment(target["logprobs"], logprobs)
            elif logprobs is not _UNSET:
                target.setdefault("logprobs", None)
            for key, value in choice.items():
                if key not in ("index", "delta", "finish_reason", "logprobs"):
                    target[key] = copy.deepcopy(value)

    def text(self) -> str:
        choice = self.choices.get(0)
        content = choice["message"].get("content") if choice else None
        return content if isinstance(content, str) else ""

    def completion(self) -> ChatCompletion:
        result = copy.deepcopy(self.result)
        choices: list[dict[str, Any]] = []
        for index in sorted(self.choices):
            choice = copy.deepcopy(self.choices[index])
            if index in self.tools:
                choice["message"]["tool_calls"] = [
                    copy.deepcopy(tool) for _, tool in sorted(self.tools[index].items())
                ]
            choices.append(choice)
        result["choices"] = choices
        return cast(ChatCompletion, result)


class Stream:
    """SSE stream of `chat.completion.chunk`. Iterates over dict chunks.

        with client.chat.completions.create(..., stream=True) as stream:
            for chunk in stream:
                delta = chunk["choices"][0]["delta"] if chunk["choices"] else {}
                print(delta.get("content") or "", end="")

    The connection is closed when the stream is read to the end, on leaving `with`
    or on `close()`. A dropped connection mid-stream raises NetworkError (no retry);
    an error the server sends inside the stream raises StreamError.

    `text()` and `final_completion()` include chunks already read in a loop
    and read the rest; a second call returns the same result.
    After `close()` they return what has arrived so far (`finish_reason` is None).
    """

    def __init__(self, response: httpx.Response):
        self.response = response
        self._accumulator = _ChunkAccumulator()
        self._error: Exception | None = None
        self._iterator = self._iter_events()

    def _iter_events(self) -> Generator[ChatCompletionChunk, None, None]:
        decoder = _SSEDecoder()
        try:
            try:
                for chunk in self.response.iter_text():
                    for payload in decoder.feed(chunk):
                        event = _decode_stream_event(payload)
                        if event is _STREAM_DONE:
                            return
                        self._accumulator.add(event)
                        yield event
                for payload in decoder.flush():
                    event = _decode_stream_event(payload)
                    if event is _STREAM_DONE:
                        return
                    self._accumulator.add(event)
                    yield event
            except httpx.TransportError as e:
                cls = errors.APITimeoutError if isinstance(e, httpx.TimeoutException) else errors.NetworkError
                raise cls(f"Stream interrupted: {e}") from e
        except Exception as e:
            self._error = e
            raise
        finally:
            self.response.close()

    def __iter__(self) -> Iterator[ChatCompletionChunk]:
        return self._iterator

    def __next__(self) -> ChatCompletionChunk:
        return next(self._iterator)

    def _drain(self) -> _ChunkAccumulator:
        for _ in self._iterator:
            pass
        if self._error is not None:
            raise self._error
        return self._accumulator

    def text(self) -> str:
        """Reads the rest of the stream and returns the whole reply text (first choice)."""
        return self._drain().text()

    def final_completion(self) -> ChatCompletion:
        """Reads the rest of the stream and assembles a regular `chat.completion` response:
        text, tool calls, finish_reason and usage (if the server sent it)."""
        return self._drain().completion()

    def close(self) -> None:
        try:
            self._iterator.close()
        except ValueError:  # the generator is currently running in another thread
            pass
        self.response.close()

    def __enter__(self) -> Stream:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


class AsyncStream:
    """Async version of Stream: `async for chunk in stream`; the `text()` and
    `final_completion()` helpers work the same way as in Stream."""

    def __init__(self, response: httpx.Response):
        self.response = response
        self._accumulator = _ChunkAccumulator()
        self._error: Exception | None = None
        self._iterator = self._iter_events()

    async def _iter_events(self) -> AsyncGenerator[ChatCompletionChunk, None]:
        decoder = _SSEDecoder()
        try:
            try:
                async for chunk in self.response.aiter_text():
                    for payload in decoder.feed(chunk):
                        event = _decode_stream_event(payload)
                        if event is _STREAM_DONE:
                            return
                        self._accumulator.add(event)
                        yield event
                for payload in decoder.flush():
                    event = _decode_stream_event(payload)
                    if event is _STREAM_DONE:
                        return
                    self._accumulator.add(event)
                    yield event
            except httpx.TransportError as e:
                cls = errors.APITimeoutError if isinstance(e, httpx.TimeoutException) else errors.NetworkError
                raise cls(f"Stream interrupted: {e}") from e
        except Exception as e:
            self._error = e
            raise
        finally:
            await self.response.aclose()

    def __aiter__(self) -> AsyncIterator[ChatCompletionChunk]:
        return self._iterator

    async def __anext__(self) -> ChatCompletionChunk:
        return await self._iterator.__anext__()

    async def _drain(self) -> _ChunkAccumulator:
        async for _ in self._iterator:
            pass
        if self._error is not None:
            raise self._error
        return self._accumulator

    async def text(self) -> str:
        """Reads the rest of the stream and returns the whole reply text (first choice)."""
        return (await self._drain()).text()

    async def final_completion(self) -> ChatCompletion:
        """Reads the rest of the stream and assembles a regular `chat.completion` response."""
        return (await self._drain()).completion()

    async def close(self) -> None:
        try:
            await self._iterator.aclose()
        except RuntimeError:  # the generator is currently running in another asyncio task
            pass
        await self.response.aclose()

    async def __aenter__(self) -> AsyncStream:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()
