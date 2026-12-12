/**
 * OpenAI-compatible /v1/* endpoints: chat.completions (including the SSE stream),
 * models, images.generations, videos.
 */

import type { NexusClient, RequestOptions, WaitOptions } from "./client.js";
import { type ErrorCode, NexusError, TaskFailedError, TaskTimeoutError } from "./errors.js";
import {
  CHAT_RETRY_STATUSES,
  CHAT_RETRY_WINDOW_MS,
  clock,
  compact,
  deadlineFrom,
  getHeader,
  IMAGES_RETRY_STATUSES,
  isTransientError,
  requestTransport,
  resolveIdempotencyKey,
  SAFE_RETRY_STATUSES,
  sleep,
  validateIdempotencyKey,
} from "./internal.js";
import { Stream } from "./streaming.js";

// ============================================================
// Types: chat
// ============================================================

export interface ChatContentPart {
  type: "text" | "image_url" | string;
  text?: string;
  image_url?: { url: string; detail?: string };
  [k: string]: unknown;
}

export interface ChatMessage {
  role: "system" | "developer" | "user" | "assistant" | "tool" | string;
  content?: string | ChatContentPart[] | null;
  name?: string;
  tool_calls?: unknown[];
  tool_call_id?: string;
  [k: string]: unknown;
}

export type ReasoningEffort = "low" | "medium" | "high" | "xhigh" | "max";

export interface ChatCompletionCreateParams {
  /** For example "claude-sonnet-5", "gpt-6-luna". The list: client.v1.models.list(). */
  model: string;
  messages: ChatMessage[];
  /** true — an SSE stream, create() returns Stream<ChatCompletionChunk>. */
  stream?: boolean;
  max_tokens?: number;
  max_completion_tokens?: number;
  temperature?: number;
  top_p?: number;
  top_k?: number;
  reasoning_effort?: ReasoningEffort;
  effort?: ReasoningEffort;
  thinking?: Record<string, unknown>;
  tools?: unknown[];
  tool_choice?: unknown;
  response_format?: unknown;
  /**
   * Without a stream the SDK generates the key itself: a retry with the same key returns
   * the saved response (a successful one, or 424 if the outcome at the model is unknown)
   * and does not call the model again. For a stream the key is sent only if passed
   * explicitly.
   */
  idempotencyKey?: string;
  /** How long to wait for the response, ms. Default: at least 600000. */
  timeoutMs?: number;
  /** Cancels the request (for a stream, so does stream.abort()). */
  signal?: AbortSignal;
  /** Any other OpenAI Chat Completions fields, passed as is. */
  [extra: string]: unknown;
}

export interface ChatCompletionUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens?: number;
  [k: string]: unknown;
}

export interface ChatCompletion {
  id: string;
  object: "chat.completion";
  created?: number;
  model: string;
  choices: Array<{
    index: number;
    message: {
      role: string;
      content: string | null;
      tool_calls?: unknown[];
      [k: string]: unknown;
    };
    finish_reason: string | null;
    [k: string]: unknown;
  }>;
  usage?: ChatCompletionUsage;
  [k: string]: unknown;
}

export interface ChatCompletionChunk {
  id: string;
  object: "chat.completion.chunk";
  created?: number;
  model: string;
  choices: Array<{
    index: number;
    delta: {
      role?: string;
      content?: string | null;
      tool_calls?: unknown[];
      [k: string]: unknown;
    };
    finish_reason: string | null;
    [k: string]: unknown;
  }>;
  usage?: ChatCompletionUsage | null;
  [k: string]: unknown;
}

// ============================================================
// Types: models / images / videos
// ============================================================

export interface OpenAIModel {
  id: string;
  object: "model";
  created: number;
  owned_by: string;
}

export interface V1ImageGenerateParams {
  model: string;
  prompt: string;
  /** "1024x1024", "1280x720"… — the server converts it to aspect_ratio. */
  size?: string;
  /** For models with a choice of quality (for example, Seedream Pro). */
  quality?: string;
  seed?: number;
  idempotencyKey?: string;
  /** How long to wait for the response, ms. Default: at least 600000. */
  timeoutMs?: number;
  /** Cancels the request. */
  signal?: AbortSignal;
  /** Native model parameters (image_url, negative_prompt, …). */
  [extra: string]: unknown;
}

export interface ImagesResponse {
  created: number;
  data: Array<{ url: string }>;
}

export interface V1VideoCreateParams {
  model: string;
  /** Text description. Leave it out for a run from a template (`template_key`, see `client.templates.list()`). */
  prompt?: string;
  /** Duration, s. */
  seconds?: number | string;
  /** "1920x1080", "1080x1920"… */
  size?: string;
  /**
   * URL of the first frame; the server puts it into the model's first-frame field. For
   * Seedance 2.0 and 2.5 these are reference images (image_urls): a URL or an array of up
   * to 9. A model without a first frame answers 400 unsupported_parameter.
   */
  input_reference?: string | string[];
  seed?: number;
  resolution?: string;
  /** Template key from `client.templates.list()`; the template sets the prompt. */
  template_key?: string;
  idempotencyKey?: string;
  /** Cancels the request. */
  signal?: AbortSignal;
  /**
   * image_urls, video_urls, audio_urls, webhook_url, negative_prompt and other native
   * parameters of the model. A parameter the model does not have is rejected before any
   * charge: 400 unknown_parameter, or 422 for models with a strict schema (nexus-genjutsu,
   * for example).
   */
  [extra: string]: unknown;
}

export type VideoStatus = "queued" | "in_progress" | "completed" | "failed";

export interface VideoObject {
  id: string;
  object: "video";
  model: string;
  status: VideoStatus;
  progress: number;
  created_at: number;
  completed_at?: number | null;
  size?: string | null;
  seconds?: string | null;
  quality?: string | null;
  /** `code`: the reason code (see ERROR_CODES); null if the server gave none (videos that failed before 13.12.2026). */
  error?: { message: string; type?: string; code?: ErrorCode | null } | null;
  /** Link to the finished video (when status = "completed"). */
  url?: string | null;
}

// ============================================================
// Resources
// ============================================================

export class ChatCompletions {
  constructor(private readonly client: NexusClient) {}

  /** POST /v1/chat/completions. With `stream: true`, a Stream<ChatCompletionChunk>. */
  create(
    params: ChatCompletionCreateParams & { stream: true },
    options?: RequestOptions,
  ): Promise<Stream<ChatCompletionChunk>>;
  create(
    params: ChatCompletionCreateParams & { stream?: false | undefined },
    options?: RequestOptions,
  ): Promise<ChatCompletion>;
  create(
    params: ChatCompletionCreateParams,
    options?: RequestOptions,
  ): Promise<ChatCompletion | Stream<ChatCompletionChunk>>;
  async create(
    params: ChatCompletionCreateParams,
    options: RequestOptions = {},
  ): Promise<ChatCompletion | Stream<ChatCompletionChunk>> {
    const { stream, idempotencyKey, timeoutMs: paramsTimeout, signal: paramsSignal, ...rest } = params;
    const body = compact(rest);
    const explicitTimeout = options.timeoutMs ?? paramsTimeout;
    const requestTimeout = this.client._longTimeoutMs(explicitTimeout);
    const deadlineMs = deadlineFrom(explicitTimeout);
    const signal = options.signal ?? paramsSignal;
    if (stream) {
      body.stream = true;
      const extraHeaders: Record<string, string> = { ...options.headers, Accept: "text/event-stream" };
      const streamKey = idempotencyKey ?? getHeader(options.headers, "Idempotency-Key");
      if (streamKey) {
        validateIdempotencyKey(streamKey);
        extraHeaders["Idempotency-Key"] = streamKey;
      }
      const { response, controller, cleanup } = await this.client._send("POST", "/v1/chat/completions", {
        body,
        extraHeaders,
        timeoutMs: requestTimeout,
        deadlineMs,
        maxRetries: options.maxRetries,
        retryStatuses: SAFE_RETRY_STATUSES,
        signal,
        stream: true,
      });
      return new Stream<ChatCompletionChunk>(response, controller, cleanup);
    }
    return this.client._request<ChatCompletion>("POST", "/v1/chat/completions", {
      body,
      extraHeaders: { ...options.headers, "Idempotency-Key": resolveIdempotencyKey(idempotencyKey, options.headers) },
      timeoutMs: requestTimeout,
      deadlineMs,
      retryWindowMs: CHAT_RETRY_WINDOW_MS,
      maxRetries: options.maxRetries,
      retryStatuses: CHAT_RETRY_STATUSES,
      signal,
    });
  }
}

export class Chat {
  readonly completions: ChatCompletions;

  constructor(client: NexusClient) {
    this.completions = new ChatCompletions(client);
  }
}

export class V1Models {
  constructor(private readonly client: NexusClient) {}

  /** GET /v1/models — the models available to the key, in the OpenAI format. Requires a key. */
  async list(options: RequestOptions = {}): Promise<OpenAIModel[]> {
    const data = await this.client._request<{ data?: OpenAIModel[] } | undefined>(
      "GET",
      "/v1/models",
      requestTransport(options),
    );
    return data?.data ?? [];
  }
}

export class V1Images {
  constructor(private readonly client: NexusClient) {}

  /**
   * POST /v1/images/generations — synchronous: the server waits for the finished image
   * (up to 180 s, Seedream Pro up to 540 s) and returns `{ created, data: [{ url }] }`.
   */
  async generate(params: V1ImageGenerateParams, options: RequestOptions = {}): Promise<ImagesResponse> {
    const { idempotencyKey, timeoutMs, signal, ...rest } = params;
    return this.client._request<ImagesResponse>("POST", "/v1/images/generations", {
      body: compact(rest),
      extraHeaders: { ...options.headers, "Idempotency-Key": resolveIdempotencyKey(idempotencyKey, options.headers) },
      timeoutMs: this.client._longTimeoutMs(options.timeoutMs ?? timeoutMs),
      deadlineMs: deadlineFrom(options.timeoutMs ?? timeoutMs),
      retryStatuses: IMAGES_RETRY_STATUSES,
      maxRetries: options.maxRetries,
      signal: options.signal ?? signal,
    });
  }
}

function videoId(video: string | Pick<VideoObject, "id">): string {
  const id = typeof video === "string" ? video : video?.id;
  if (!id) throw new TypeError("video id is required");
  return id;
}

export class V1Videos {
  constructor(private readonly client: NexusClient) {}

  /** POST /v1/videos — creates a video (Sora-style), returns an object with status "queued" at once. */
  async create(params: V1VideoCreateParams, options: RequestOptions = {}): Promise<VideoObject> {
    const { idempotencyKey, signal, timeoutMs, ...rest } = params as V1VideoCreateParams & { timeoutMs?: number };
    const explicitTimeout = options.timeoutMs ?? timeoutMs;
    return this.client._request<VideoObject>("POST", "/v1/videos", {
      body: compact(rest),
      extraHeaders: { ...options.headers, "Idempotency-Key": resolveIdempotencyKey(idempotencyKey, options.headers) },
      timeoutMs: explicitTimeout ?? this.client._generateTimeoutMs(),
      deadlineMs: deadlineFrom(explicitTimeout),
      maxRetries: options.maxRetries,
      signal: options.signal ?? signal,
    });
  }

  /** GET /v1/videos/{id}. A finished video has its link in the `url` field. */
  async retrieve(video: string | Pick<VideoObject, "id">, options: RequestOptions = {}): Promise<VideoObject> {
    return this.client._request<VideoObject>(
      "GET",
      `/v1/videos/${encodeURIComponent(videoId(video))}`,
      requestTransport(options),
    );
  }

  /**
   * Polls the video until completed. Accepts an id or the object from create().
   * Transient polling errors (network, 429, 5xx) are waited out until the deadline.
   *
   * `wait(video, timeoutMs?, pollIntervalMs?)` or `wait(video, { timeoutMs, pollIntervalMs, signal })`.
   *
   * @throws TaskTimeoutError if the wait timed out — the video keeps generating
   * @throws TaskFailedError if status = "failed" (the money is refunded to the key)
   */
  async wait(
    video: string | Pick<VideoObject, "id">,
    timeoutOrOptions?: number | WaitOptions,
    pollIntervalMs?: number,
  ): Promise<VideoObject> {
    const opts: WaitOptions =
      typeof timeoutOrOptions === "object" ? timeoutOrOptions : { timeoutMs: timeoutOrOptions, pollIntervalMs };
    const timeoutMs = opts.timeoutMs ?? 600_000;
    const interval = opts.pollIntervalMs ?? 3_000;
    const { signal } = opts;
    const id = videoId(video);
    const deadline = clock.now() + timeoutMs;
    let current: Partial<VideoObject> = { id };
    while (true) {
      try {
        current = await this.retrieve(id, { signal });
      } catch (e) {
        if (signal?.aborted || !isTransientError(e) || clock.now() >= deadline) {
          if (e instanceof NexusError) e.taskId = id;
          throw e;
        }
      }
      if (current.status === "failed") {
        const message = current.error?.message;
        const code = typeof current.error?.code === "string" ? current.error.code : undefined;
        const err = new TaskFailedError(`Video ${id} failed: ${message ?? "unknown error"}`, {
          task_id: id,
          error: message,
          error_code: code,
          video: current,
        });
        err.code = code;
        err.taskId = id;
        err.task = current;
        throw err;
      }
      if (current.status === "completed") return current as VideoObject;
      const remaining = deadline - clock.now();
      if (remaining <= 0) {
        const err = new TaskTimeoutError(
          `Video ${id} did not complete within ${timeoutMs}ms (last status: ${current.status}); ` +
            `it is still running — wait for it again, do not create a new one`,
          { task_id: id, last_status: current.status },
        );
        err.taskId = id;
        err.task = current;
        throw err;
      }
      await sleep(Math.min(interval, remaining), signal);
    }
  }
}

/** OpenAI-compatible /v1/* endpoints. `v1.chat` is the same object as `client.chat`. */
export class V1 {
  readonly chat: Chat;
  readonly models: V1Models;
  readonly images: V1Images;
  readonly videos: V1Videos;

  constructor(client: NexusClient, chat: Chat) {
    this.chat = chat;
    this.models = new V1Models(client);
    this.images = new V1Images(client);
    this.videos = new V1Videos(client);
  }
}
