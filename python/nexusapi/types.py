"""API response types (TypedDict).

At runtime these are plain dicts: `reply["choices"][0]["message"]["content"]`
works as before, while mypy / pyright know the fields. All TypedDicts are declared with
`total=False`: the server may omit an optional field and may add new ones, so code
should not rely on the full set of keys.
"""
from __future__ import annotations

from typing import Any, Literal, TypedDict

# ============================================================
# Chat: POST /v1/chat/completions
# ============================================================


class ChatCompletionMessage(TypedDict, total=False):
    role: str
    content: str | None
    tool_calls: list[Any]
    reasoning_content: str | None


class ChatCompletionChoice(TypedDict, total=False):
    index: int
    message: ChatCompletionMessage
    finish_reason: str | None


class CompletionUsage(TypedDict, total=False):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    prompt_tokens_details: dict[str, Any]
    completion_tokens_details: dict[str, Any]


class ChatCompletion(TypedDict, total=False):
    id: str
    object: Literal["chat.completion"]
    created: int
    model: str
    choices: list[ChatCompletionChoice]
    usage: CompletionUsage
    system_fingerprint: str | None


class ChatCompletionChunkDelta(TypedDict, total=False):
    role: str
    content: str | None
    tool_calls: list[Any]
    reasoning_content: str | None


class ChatCompletionChunkChoice(TypedDict, total=False):
    index: int
    delta: ChatCompletionChunkDelta
    finish_reason: str | None


class ChatCompletionChunk(TypedDict, total=False):
    id: str
    object: Literal["chat.completion.chunk"]
    created: int
    model: str
    choices: list[ChatCompletionChunkChoice]
    usage: CompletionUsage | None


# ============================================================
# /v1/models, /v1/images/generations, /v1/videos
# ============================================================


class OpenAIModel(TypedDict, total=False):
    id: str
    object: Literal["model"]
    created: int
    owned_by: str


class ImageData(TypedDict, total=False):
    url: str
    revised_prompt: str
    b64_json: str


class ImagesResponse(TypedDict, total=False):
    created: int
    data: list[ImageData]


class VideoError(TypedDict, total=False):
    message: str
    type: str
    #: Reason code, see nexusapi.ERROR_CODES (an unknown one: as "unmapped");
    #: None if the server gave none (videos that failed before 13.12.2026).
    code: str | None


class Video(TypedDict, total=False):
    id: str
    object: Literal["video"]
    model: str
    status: Literal["queued", "in_progress", "completed", "failed"]
    progress: int
    created_at: int
    completed_at: int | None
    size: str | None
    seconds: str | None
    quality: str | None
    error: VideoError | None
    #: URL of the finished video (when status = "completed").
    url: str | None


# ============================================================
# Catalog GET /public/models
# ============================================================


class PricingOption(TypedDict, total=False):
    id: str
    label: str
    priceRub: float
    unit: Literal["sec", "shot", "request", "token"]
    resolution: str
    duration: int
    mode: str
    hasVideoReference: bool
    referenceRequired: bool
    billingBasis: str
    minimumOutputMultiplier: float
    extendModel: str
    sourceResolution: str
    includedInputImages: int


class ModelInfo(TypedDict, total=False):
    id: str
    name: str
    provider: str
    kind: Literal["video", "image", "audio", "llm"]
    unit: Literal["sec", "shot", "request", "token"]
    priceRub: float
    pricingOptions: list[PricingOption]
    inputPriceRubPerMTokens: float
    outputPriceRubPerMTokens: float
    cacheReadPriceRubPerMTokens: float
    cacheCreationPriceRubPerMTokens: float
    supportsVision: bool
    defaultPricingOptionId: str
    billingBasis: str
    longContextPricing: dict[str, Any]


# ============================================================
# Templates GET /public/templates
# ============================================================


class TemplateDefaults(TypedDict, total=False):
    """Parameters the template sets. `prompt` is not shown: the key selects it."""

    model_name: str
    mode: str
    duration: int
    resolution: str
    aspect_ratio: str
    generate_audio: bool
    video_urls: list[str]
    image_urls: list[str]
    audio_urls: list[str]


class TemplateInfo(TypedDict, total=False):
    """A ready-made video template."""

    key: str
    name: str
    description: str
    source_id: str
    image_count: int
    slots: list[str]
    defaults: TemplateDefaults
    preview_url: str


# ============================================================
# Webhooks
# ============================================================


class WebhookEvent(TypedDict, total=False):
    """Body of the webhook sent when a task finishes."""

    task_id: str
    status: Literal["completed", "failed"]
    result: Any
    error: str | None
    #: Reason code for status="failed", one of nexusapi.ERROR_CODES (an unknown
    #: one: as "unmapped"); None otherwise.
    error_code: str | None


class WebhookSecret(TypedDict, total=False):
    """Response of GET /webhooks/secret."""

    secret: str
    algorithm: str
    signature_header: str
    timestamp_header: str


__all__ = [
    "ChatCompletion",
    "ChatCompletionChoice",
    "ChatCompletionChunk",
    "ChatCompletionChunkChoice",
    "ChatCompletionChunkDelta",
    "ChatCompletionMessage",
    "CompletionUsage",
    "ImageData",
    "ImagesResponse",
    "ModelInfo",
    "OpenAIModel",
    "PricingOption",
    "TemplateDefaults",
    "TemplateInfo",
    "Video",
    "VideoError",
    "WebhookEvent",
    "WebhookSecret",
]
