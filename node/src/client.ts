/**
 * NexusAPI client and Task object for Node 20+.
 *
 * Design: OpenAI/Stripe style, `client.<resource>.<verb>(...)`. No dependencies:
 * the built-in fetch is used.
 *
 * Resources:
 * - native API: `videos`, `images`, `tasks`, `models`, `templates` (`POST /generate`,
 *   `GET /tasks/{id}`, `GET /public/models`, `GET /public/templates`);
 * - OpenAI-compatible `/v1`: `chat.completions` (including the SSE stream) and
 *   `v1.models`, `v1.images`, `v1.videos` (see ./v1.ts).
 *
 * Reliability:
 * - **Retries on 5xx + 429 + network errors** — up to `maxRetries` (default 2)
 *   with exponential backoff (0.5s, 1s, 2s + jitter), Retry-After up to 60 s (a longer
 *   one is not waited out: the error is thrown at once with `retryAfterMs`).
 * - **Auto Idempotency-Key** — every POST automatically gets an `sdk-<uuid4>` key
 *   unless the caller passes its own: an SDK retry does not create a second task. If
 *   a retry gets 409 "the first request is still running", the SDK waits for its response.
 *   The exception is the chat stream: the key is sent only if passed explicitly, and
 *   a retry is made only when the request did not reach the server.
 */

import {
  APIResponseValidationError,
  APIStatusError,
  APITimeoutError,
  AuthenticationError,
  BillingError,
  ConflictError,
  type ErrorCode,
  InternalServerError,
  NetworkError,
  NexusError,
  NotFoundError,
  PermissionError,
  RateLimitError,
  TaskFailedError,
  TaskTimeoutError,
  ValidationError,
} from "./errors.js";
import {
  backoffDelayMs,
  clock,
  CONFLICT_WAIT_BUDGET_MS,
  DEFAULT_GENERATE_TIMEOUT_MS,
  DEFAULT_LONG_TIMEOUT_MS,
  isNotSentError,
  deadlineFrom,
  getHeader,
  isTimeoutError,
  isTransientError,
  MAX_RETRY_AFTER_MS,
  MAX_TIMER_MS,
  requestTransport,
  resolveIdempotencyKey,
  setHeader,
  parseRetryAfterMs,
  RETRYABLE_STATUSES,
  sleep,
  truncate,
} from "./internal.js";
import { Chat, V1 } from "./v1.js";
import {
  unwrapWebhook,
  verifyWebhookSignature,
  webhookSecretFromApiKey,
  type VerifyWebhookOptions,
  type WebhookEvent,
  type WebhookHeaders,
  type WebhookPayload,
  type WebhookSecrets,
} from "./webhooks.js";

const DEFAULT_BASE_URL = "https://nexusapi.dev";
const DEFAULT_TIMEOUT_MS = 60_000;
const DEFAULT_MAX_RETRIES = 2;
/** Environment variables the client reads the API key and base URL from. */
export const ENV_API_KEY = "NEXUSAPI_API_KEY";
export const ENV_BASE_URL = "NEXUSAPI_BASE_URL";
/** SDK version (sent in User-Agent). A test checks it against package.json. */
export const VERSION = "0.7.0";

// ============================================================
// Types
// ============================================================

export type TaskStatus = "pending" | "queued" | "processing" | "completed" | "failed";

export interface TaskResult {
  video_url?: string;
  image_url?: string;
  image_urls?: string[];
  audio_url?: string;
  audio_urls?: string[];
  [k: string]: unknown;
}

export interface VideoCreateParams {
  model: string;
  /**
   * Text description. Required by the models, except a run from a template:
   * `template_key` (see `client.templates.list()`) sets the prompt, so leave it out.
   */
  prompt?: string;
  duration?: number;
  aspect_ratio?: string;
  /** Template key from `client.templates.list()`; pass `image_urls` in the order of its `slots`. */
  template_key?: string;
  /** Optional. A retry with the same key returns the same task_id
   *  without a second charge. If not passed, the SDK generates one. See
   *  docs.nexusapi.dev/concepts/idempotency. */
  idempotencyKey?: string;
  /** Any native parameters (webhook_url, negative_prompt, image_url, video_urls, ...) */
  [extra: string]: unknown;
}

export interface ImageGenerateParams {
  model: string;
  prompt: string;
  aspect_ratio?: string;
  /** If true (default), the SDK waits for completion itself; otherwise it returns a pending Task */
  wait?: boolean;
  /** Polling timeout in ms (only if wait=true). Default 600000. */
  timeout?: number;
  /** Polling interval in ms. Default 1500. */
  pollInterval?: number;
  /** Optional. If not passed, the SDK generates one. */
  idempotencyKey?: string;
  /** Any native parameters (image_url for editing, etc.) */
  [extra: string]: unknown;
}

export interface WaitOptions {
  /** How long to wait, ms. Default 600000. */
  timeoutMs?: number;
  /** Polling interval, ms. Default 3000. */
  pollIntervalMs?: number;
  /** Cancels the wait (the task keeps running on the server). */
  signal?: AbortSignal;
}

export type PriceUnit = "sec" | "shot" | "request" | "token";

export interface PricingOption {
  id: string;
  label: string;
  priceRub: number;
  unit: PriceUnit;
  resolution?: string;
  duration?: number;
  mode?: string;
  [k: string]: unknown;
}

/** An entry of the public catalog GET /public/models. */
export interface ModelInfo {
  id: string;
  name: string;
  provider: string;
  kind: "video" | "image" | "audio" | "llm";
  unit: PriceUnit;
  priceRub: number;
  pricingOptions?: PricingOption[];
  /** For LLMs: prices per 1M tokens, ₽. */
  inputPriceRubPerMTokens?: number;
  outputPriceRubPerMTokens?: number;
  cacheReadPriceRubPerMTokens?: number;
  cacheCreationPriceRubPerMTokens?: number;
  supportsVision?: boolean;
  defaultPricingOptionId?: string;
  [k: string]: unknown;
}

/** Parameters a template sets. `prompt` is not shown: the key selects it. */
export interface TemplateDefaults {
  model_name: string;
  mode: string;
  duration: number;
  resolution: string;
  aspect_ratio: string;
  generate_audio: boolean;
  video_urls: string[];
  image_urls: string[];
  audio_urls: string[];
  [k: string]: unknown;
}

/** A ready-made video template, GET /public/templates. */
export interface TemplateInfo {
  /** Pass it as `template_key`. */
  key: string;
  name: string;
  description?: string;
  source_id: string;
  /** Exactly how many `image_urls` a run takes. */
  image_count: number;
  /** What each of `image_urls` is for, in order (`@image1`, …). */
  slots: string[];
  defaults: TemplateDefaults;
  preview_url?: string;
  [k: string]: unknown;
}

export interface ClientOptions {
  /** API key. Defaults to the NEXUSAPI_API_KEY environment variable. */
  apiKey?: string;
  /** Defaults to NEXUSAPI_BASE_URL or https://nexusapi.dev. */
  baseUrl?: string;
  /**
   * Request timeout, ms (including reading the response). Default 60000. For
   * POST /generate it is at least 120000, for chat and /v1/images/generations at
   * least 600000 (these can be overridden with the method's `timeoutMs` option).
   */
  timeoutMs?: number;
  /** Max retry attempts on 5xx/429/network errors. Default 2. 0 to disable. */
  maxRetries?: number;
  /** Headers for every request. */
  defaultHeaders?: Record<string, string>;
  /** Custom fetch (proxy, tests, undici Agent). Default = globalThis.fetch. */
  fetch?: typeof fetch;
}

// ============================================================
// Helpers (shared)
// ============================================================

type ErrorClass = new (message: string, status?: number, body?: unknown) => APIStatusError;

const STATUS_ERRORS: Record<number, ErrorClass> = {
  400: ValidationError,
  401: AuthenticationError,
  402: BillingError,
  403: PermissionError,
  404: NotFoundError,
  409: ConflictError,
  422: ValidationError,
  429: RateLimitError,
};

/** Error message from a response body of any shape, at most 500 characters. */
function errorMessage(body: unknown, text: string, status: number): string {
  let message: unknown;
  if (body && typeof body === "object" && !Array.isArray(body)) {
    const { error, detail } = body as { error?: unknown; detail?: unknown };
    if (error && typeof error === "object") message = (error as { message?: unknown }).message;
    else if (typeof error === "string") message = error;
    if (!message) {
      if (typeof detail === "string") {
        message = detail;
      } else if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0] as unknown;
        if (first && typeof first === "object") {
          // Pydantic validation: [{ loc: [...], msg }]
          const { loc, msg } = first as { loc?: unknown; msg?: unknown };
          const path = Array.isArray(loc) ? loc.slice(1).join(".") : "";
          message = `${path || "request"}: ${typeof msg === "string" ? msg : "invalid"}`;
        } else {
          message = String(first);
        }
      } else if (detail && typeof detail === "object") {
        const d = detail as { message?: unknown; msg?: unknown };
        message = d.message ?? d.msg ?? JSON.stringify(detail);
      }
    }
  } else if (text) {
    message = text;
  }
  return message ? truncate(String(message)) : `HTTP ${status}`;
}

function headersToObject(headers: Headers): Record<string, string> {
  const out: Record<string, string> = {};
  headers.forEach((value, key) => {
    out[key] = value;
  });
  return out;
}

function statusError(resp: Response, text: string, idempotencyKey?: string): APIStatusError {
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : undefined;
  } catch {
    body = text ? truncate(text, 2000) : undefined;
  }
  const ErrorCtor = STATUS_ERRORS[resp.status] ?? (resp.status >= 500 ? InternalServerError : APIStatusError);
  const err = new ErrorCtor(errorMessage(body, text, resp.status), resp.status, body);
  err.headers = headersToObject(resp.headers);
  err.requestId = resp.headers.get("x-request-id") ?? undefined;
  err.idempotencyKey = idempotencyKey;
  err.retryAfterMs = parseRetryAfterMs(resp.headers);
  const detail = (body as { error?: unknown } | undefined)?.error;
  if (detail && typeof detail === "object") {
    const d = detail as Record<string, unknown>;
    if (typeof d.code === "string") err.code = d.code;
    if (typeof d.type === "string") err.type = d.type;
    if (typeof d.param === "string") err.param = d.param;
    // 504 from /v1/images: the task is running and will be charged; this is its id.
    if (typeof d.task_id === "string" && d.task_id) err.taskId = d.task_id;
  }
  return err;
}

function buildGenerateParams(
  model: string,
  prompt: string | undefined,
  named: Record<string, unknown>,
  extras: Record<string, unknown>,
): Record<string, unknown> {
  const params: Record<string, unknown> = { model_name: model };
  // A template (template_key) sets the prompt itself: the field must be absent.
  if (prompt !== undefined && prompt !== null) params.prompt = prompt;
  for (const [k, v] of Object.entries(named)) {
    if (v !== undefined && v !== null) params[k] = v;
  }
  for (const [k, v] of Object.entries(extras)) {
    if (v !== undefined && v !== null) params[k] = v;
  }
  return params;
}

function requireTaskId(data: unknown, idempotencyKey?: string): string {
  const taskId = (data as { task_id?: unknown } | null | undefined)?.task_id;
  if (typeof taskId !== "string" || !taskId) {
    const err = new APIResponseValidationError("Server response has no task_id", undefined, data);
    err.idempotencyKey = idempotencyKey;
    throw err;
  }
  return taskId;
}

function normalizeBaseUrl(baseUrl: string): string {
  // Strip trailing "/" with a loop, not /\/+$/: that regex takes quadratic
  // time on strings of many "/" (CodeQL js/polynomial-redos).
  let end = baseUrl.length;
  while (end > 0 && baseUrl.charCodeAt(end - 1) === 47) end -= 1;
  let url = baseUrl.slice(0, end);
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw new TypeError(`baseUrl must be an http(s) URL, got "${baseUrl}"`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new TypeError(`baseUrl must be an http(s) URL, got "${baseUrl}"`);
  }
  if (url.endsWith("/v1")) {
    url = url.slice(0, -"/v1".length);
    const proc = (globalThis as { process?: { emitWarning?: (msg: string) => void } }).process;
    proc?.emitWarning?.(`nexusapi-sdk: baseUrl should not end with /v1 (the SDK adds it where needed); using ${url}`);
  }
  return url;
}

function validateMaxRetries(value: number): void {
  if (!Number.isInteger(value) || value < 0) {
    throw new Error("maxRetries must be >= 0 (an integer)");
  }
}

function validateTimeout(name: string, value: number): void {
  if (!Number.isFinite(value) || value <= 0 || value > MAX_TIMER_MS) {
    throw new RangeError(`${name} must be a positive number of milliseconds up to ${MAX_TIMER_MS}`);
  }
}

// ============================================================
// Task
// ============================================================

interface TaskInit {
  id: string;
  status: TaskStatus;
  model?: string;
  result?: TaskResult;
  error?: string;
  createdAt?: string;
  errorCode?: ErrorCode;
}

export class Task {
  id: string;
  status: TaskStatus;
  model?: string;
  result?: TaskResult;
  error?: string;
  createdAt?: string;
  /**
   * Why the task failed, one code for all models (see ERROR_CODES); undefined if it did
   * not fail or the server gave no code (tasks that failed before 13.12.2026, tasks failed
   * by hand).
   */
  errorCode?: ErrorCode;

  // #private: stays out of console.log / JSON and does not drag along the client with its key.
  readonly #client: NexusClient;

  constructor(client: NexusClient, init: TaskInit) {
    this.#client = client;
    this.id = init.id;
    this.status = init.status;
    this.model = init.model;
    this.result = init.result;
    this.error = init.error;
    this.createdAt = init.createdAt;
    this.errorCode = init.errorCode;
  }

  get isDone(): boolean {
    return this.status === "completed" || this.status === "failed";
  }

  #result(): TaskResult {
    const r = this.result as unknown;
    return r && typeof r === "object" && !Array.isArray(r) ? (r as TaskResult) : {};
  }

  get videoUrl(): string | undefined {
    const url = this.#result().video_url;
    return typeof url === "string" ? url : undefined;
  }

  get imageUrl(): string | undefined {
    const urls = this.imageUrls;
    if (urls.length > 0) return urls[0];
    const url = this.#result().image_url;
    return typeof url === "string" ? url : undefined;
  }

  get imageUrls(): string[] {
    const urls = this.#result().image_urls;
    return Array.isArray(urls) ? urls : [];
  }

  /** audio_urls[0] (Suno and others) or audio_url. */
  get audioUrl(): string | undefined {
    const urls = this.audioUrls;
    if (urls.length > 0) return urls[0];
    const url = this.#result().audio_url;
    return typeof url === "string" ? url : undefined;
  }

  get audioUrls(): string[] {
    const urls = this.#result().audio_urls;
    return Array.isArray(urls) ? urls : [];
  }

  /** Task data without the client reference, for JSON.stringify and logs. */
  toJSON(): TaskInit {
    return {
      id: this.id,
      status: this.status,
      model: this.model,
      result: this.result,
      error: this.error,
      createdAt: this.createdAt,
      errorCode: this.errorCode,
    };
  }

  async refresh(options: { signal?: AbortSignal } = {}): Promise<this> {
    const fresh = await this.#client.tasks.get(this.id, options);
    this.status = fresh.status;
    this.result = fresh.result;
    this.error = fresh.error;
    this.errorCode = fresh.errorCode;
    this.createdAt = fresh.createdAt ?? this.createdAt;
    this.model = fresh.model ?? this.model;
    return this;
  }

  /**
   * Waits for the task to finish by polling. Transient polling errors (network,
   * 429, 5xx) are waited out until the deadline.
   *
   * `wait(timeoutMs?, pollIntervalMs?)` or `wait({ timeoutMs, pollIntervalMs, signal })`.
   *
   * @throws TaskTimeoutError if the wait timed out — the task keeps running, and `.task`
   *   can be waited for again
   * @throws TaskFailedError if the status became failed
   */
  async wait(timeoutOrOptions?: number | WaitOptions, pollIntervalMs?: number): Promise<this> {
    const opts: WaitOptions =
      typeof timeoutOrOptions === "object" ? timeoutOrOptions : { timeoutMs: timeoutOrOptions, pollIntervalMs };
    const timeoutMs = opts.timeoutMs ?? 600_000;
    const interval = opts.pollIntervalMs ?? 3_000;
    const { signal } = opts;
    const deadline = clock.now() + timeoutMs;
    while (!this.isDone) {
      const remaining = deadline - clock.now();
      if (remaining <= 0) {
        throw this.#attach(
          new TaskTimeoutError(
            `Task ${this.id} did not complete within ${timeoutMs}ms (last status: ${this.status}); ` +
              `it is still running — wait for it again, do not create a new one`,
            { task_id: this.id, last_status: this.status },
          ),
        );
      }
      await sleep(Math.min(interval, remaining), signal);
      try {
        await this.refresh({ signal });
      } catch (e) {
        if (signal?.aborted || !isTransientError(e) || clock.now() >= deadline) {
          if (e instanceof NexusError) this.#attach(e);
          throw e;
        }
      }
    }
    if (this.status === "failed") {
      const err = new TaskFailedError(`Task ${this.id} failed: ${this.error ?? "unknown error"}`, {
        task_id: this.id,
        error: this.error,
        error_code: this.errorCode,
      });
      err.code = this.errorCode;
      throw this.#attach(err);
    }
    return this;
  }

  #attach<E extends NexusError>(err: E): E {
    err.taskId = this.id;
    err.task = this;
    return err;
  }
}

// ============================================================
// Resources
// ============================================================

/** Options for a single call: the second argument of any method. */
export interface RequestOptions {
  /** Cancels the request (for wait/generate, also the wait for the task). */
  signal?: AbortSignal;
  /** Timeout of this request, ms (including reading the response). */
  timeoutMs?: number;
  /** How many times to retry this request on 429/5xx/network errors. */
  maxRetries?: number;
  /** Extra headers for this request. */
  headers?: Record<string, string>;
}

class Videos {
  constructor(private readonly client: NexusClient) {}

  async create(params: VideoCreateParams, options: RequestOptions = {}): Promise<Task> {
    const { model, prompt, duration, aspect_ratio, idempotencyKey, ...extras } = params;
    const apiParams = buildGenerateParams(model, prompt, { duration, aspect_ratio }, extras);
    const key = resolveIdempotencyKey(idempotencyKey, options.headers);
    const data = await this.client._request<unknown>("POST", "/generate", {
      body: { params: apiParams },
      extraHeaders: { ...options.headers, "Idempotency-Key": key },
      timeoutMs: options.timeoutMs ?? this.client._generateTimeoutMs(),
      deadlineMs: deadlineFrom(options.timeoutMs),
      maxRetries: options.maxRetries,
      signal: options.signal,
    });
    return new Task(this.client, { id: requireTaskId(data, key), status: "pending", model });
  }
}

class Images {
  constructor(private readonly client: NexusClient) {}

  async generate(params: ImageGenerateParams, options: RequestOptions = {}): Promise<Task> {
    const {
      model,
      prompt,
      aspect_ratio,
      wait = true,
      timeout = 600_000,
      pollInterval = 1_500,
      idempotencyKey,
      ...extras
    } = params;
    const apiParams = buildGenerateParams(model, prompt, { aspect_ratio }, extras);
    const key = resolveIdempotencyKey(idempotencyKey, options.headers);
    const data = await this.client._request<unknown>("POST", "/generate", {
      body: { params: apiParams },
      extraHeaders: { ...options.headers, "Idempotency-Key": key },
      timeoutMs: options.timeoutMs ?? this.client._generateTimeoutMs(),
      deadlineMs: deadlineFrom(options.timeoutMs),
      maxRetries: options.maxRetries,
      signal: options.signal,
    });
    const task = new Task(this.client, { id: requireTaskId(data, key), status: "pending", model });
    if (wait) {
      await task.wait({ timeoutMs: timeout, pollIntervalMs: pollInterval, signal: options.signal });
    }
    return task;
  }
}

class Tasks {
  constructor(private readonly client: NexusClient) {}

  async get(taskId: string, options: RequestOptions = {}): Promise<Task> {
    if (!taskId) throw new TypeError("taskId is required");
    const data = await this.client._request<{
      task_id?: string;
      status?: TaskStatus;
      result?: TaskResult;
      error?: string;
      created_at?: string;
      error_code?: string | null;
    }>("GET", `/tasks/${encodeURIComponent(taskId)}`, requestTransport(options));
    const id = requireTaskId(data);
    if (typeof data.status !== "string") {
      throw new APIResponseValidationError("Server response has no task status", undefined, data);
    }
    return new Task(this.client, {
      id,
      status: data.status,
      result: data.result,
      error: data.error,
      createdAt: data.created_at,
      errorCode: typeof data.error_code === "string" ? data.error_code : undefined,
    });
  }
}

class Models {
  constructor(private readonly client: NexusClient) {}

  async list(options: RequestOptions = {}): Promise<ModelInfo[]> {
    const data = await this.client._request<ModelInfo[] | undefined>("GET", "/public/models", {
      ...requestTransport(options),
      auth: false,
    });
    return data ?? [];
  }
}

/**
 * Ready-made video templates (the request is sent without the API key). A template fixes the prompt,
 * the source video and the settings; you only swap in your images. Run one with
 * `client.videos.create({ model: t.defaults.model_name, template_key: t.key, image_urls: [...] })`
 * and no `prompt`: pass exactly `t.image_count` HTTPS URLs, in the order of `t.slots`.
 */
class Templates {
  constructor(private readonly client: NexusClient) {}

  /** GET /public/templates — all templates. */
  async list(options: RequestOptions = {}): Promise<TemplateInfo[]> {
    const data = await this.client._request<TemplateInfo[] | undefined>("GET", "/public/templates", {
      ...requestTransport(options),
      auth: false,
    });
    return data ?? [];
  }

  /**
   * GET /public/templates/{key} — one template. A key of an earlier version of the template
   * also works; the response has the current key. Unknown key: NotFoundError.
   */
  async get(key: string, options: RequestOptions = {}): Promise<TemplateInfo> {
    if (!key) throw new TypeError("template key is required");
    return this.client._request<TemplateInfo>("GET", `/public/templates/${encodeURIComponent(key)}`, {
      ...requestTransport(options),
      auth: false,
    });
  }
}

export interface UnwrapWebhookOptions extends VerifyWebhookOptions {
  /**
   * The `whsec_…` secret, or an array of them (after an API key change: the new and the
   * old secret). Defaults to the secret of this client's key.
   */
  secret?: WebhookSecrets;
}

/**
 * Webhook signatures: the secret and verification of incoming requests. If the service
 * receiving webhooks knows the API key, use `client.webhooks.unwrap(body, headers)`.
 * A service without the key uses `unwrapWebhook(body, headers, secret)` with the secret from
 * `client.webhooks.secret()`.
 */
class Webhooks {
  constructor(private readonly client: NexusClient) {}

  /** GET /webhooks/secret — the `whsec_…` secret for this key's tasks. */
  async secret(options: RequestOptions = {}): Promise<string> {
    const data = await this.client._request<{ secret?: unknown }>("GET", "/webhooks/secret", requestTransport(options));
    if (typeof data?.secret !== "string" || !data.secret) {
      throw new APIResponseValidationError("Server response has no webhook secret", undefined, data);
    }
    return data.secret;
  }

  /** Verifies the signature and returns the event. `payload` is the raw request body. */
  async unwrap(
    payload: WebhookPayload,
    headers: WebhookHeaders,
    options: UnwrapWebhookOptions = {},
  ): Promise<WebhookEvent> {
    const { secret, ...verify } = options;
    return unwrapWebhook(payload, headers, secret ?? (await this.client._webhookSecret()), verify);
  }

  /** Only verifies the signature (without parsing the body). */
  async verifySignature(
    payload: WebhookPayload,
    headers: WebhookHeaders,
    options: UnwrapWebhookOptions = {},
  ): Promise<void> {
    const { secret, ...verify } = options;
    await verifyWebhookSignature(payload, headers, secret ?? (await this.client._webhookSecret()), verify);
  }
}

// ============================================================
// NexusClient
// ============================================================

/** @internal Transport options. */
export interface TransportOptions {
  body?: unknown;
  auth?: boolean;
  extraHeaders?: Record<string, string>;
  /** Request timeout, ms: includes reading the body; for a stream, only until the headers. */
  timeoutMs?: number;
  /** Total limit for the call (by `clock.now()`): retries and waits do not go past it. */
  deadlineMs?: number;
  /** Retries only within the first N ms of the call (chat: while the server holds the key lock). */
  retryWindowMs?: number;
  maxRetries?: number;
  retryStatuses?: ReadonlySet<number>;
  /**
   * Whether to retry network errors when the request may have already reached the server.
   * Default true, false for a stream.
   */
  retrySentErrors?: boolean;
  signal?: AbortSignal;
}

/** @internal */
export interface SendResult {
  response: Response;
  /** Response body (for stream=false). */
  text: string;
  controller: AbortController;
  cleanup: () => void;
}

/** Options for `client.withOptions()`. */
export interface ClientOverrides {
  timeoutMs?: number;
  maxRetries?: number;
  /** Added to the client's headers. */
  defaultHeaders?: Record<string, string>;
}

function envVar(name: string): string | undefined {
  try {
    const value = (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env?.[name];
    return value || undefined; // an empty variable counts as unset
  } catch {
    return undefined; // Deno without --allow-env, etc.
  }
}

function userAgent(): string {
  const node = (globalThis as { process?: { versions?: { node?: string } } }).process?.versions?.node;
  return node ? `nexusapi-node/${VERSION} node/${node}` : `nexusapi-node/${VERSION}`;
}

export class NexusClient {
  // #private: the key is not visible in console.log / util.inspect / JSON.
  readonly #apiKey: string;
  #webhookSecret?: Promise<string>;
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly defaultHeaders: Record<string, string>;
  private readonly fetchImpl: typeof fetch;

  readonly videos: Videos;
  readonly images: Images;
  readonly tasks: Tasks;
  readonly models: Models;
  /** Ready-made video templates, GET /public/templates. */
  readonly templates: Templates;
  /** OpenAI-compatible POST /v1/chat/completions. */
  readonly chat: Chat;
  /** OpenAI-compatible /v1/models, /v1/images/generations, /v1/videos. */
  readonly v1: V1;
  /** Webhook secret and signature verification. */
  readonly webhooks: Webhooks;

  /**
   * @param opts.apiKey API key; defaults to the NEXUSAPI_API_KEY environment variable
   * @param opts.baseUrl defaults to NEXUSAPI_BASE_URL or https://nexusapi.dev
   */
  constructor(opts: ClientOptions = {}) {
    const apiKey = opts.apiKey ?? envVar(ENV_API_KEY);
    if (!apiKey) {
      throw new AuthenticationError(`apiKey is required: pass { apiKey } or set the ${ENV_API_KEY} environment variable`);
    }
    const maxRetries = opts.maxRetries ?? DEFAULT_MAX_RETRIES;
    validateMaxRetries(maxRetries);
    const timeoutMs = opts.timeoutMs ?? DEFAULT_TIMEOUT_MS;
    validateTimeout("timeoutMs", timeoutMs);
    this.#apiKey = apiKey;
    this.baseUrl = normalizeBaseUrl(opts.baseUrl || envVar(ENV_BASE_URL) || DEFAULT_BASE_URL);
    this.timeoutMs = timeoutMs;
    this.maxRetries = maxRetries;
    this.defaultHeaders = { ...opts.defaultHeaders };
    this.fetchImpl = opts.fetch ?? globalThis.fetch.bind(globalThis);

    this.videos = new Videos(this);
    this.images = new Images(this);
    this.tasks = new Tasks(this);
    this.models = new Models(this);
    this.templates = new Templates(this);
    this.chat = new Chat(this);
    this.v1 = new V1(this, this.chat);
    this.webhooks = new Webhooks(this);
  }

  /**
   * A copy of the client with different options:
   * `client.withOptions({ maxRetries: 0, defaultHeaders: { "X-Trace": id } })`.
   * The headers are added to the current ones. `timeoutMs` here is the timeout of one attempt;
   * for POST /generate it is at least 120 s, for chat and /v1/images at least 600 s.
   * For an exact limit per call, pass `{ timeoutMs }` as the method's second argument.
   */
  withOptions(overrides: ClientOverrides = {}): NexusClient {
    return new NexusClient({
      apiKey: this.#apiKey,
      baseUrl: this.baseUrl,
      timeoutMs: overrides.timeoutMs ?? this.timeoutMs,
      maxRetries: overrides.maxRetries ?? this.maxRetries,
      defaultHeaders: { ...this.defaultHeaders, ...overrides.defaultHeaders },
      fetch: this.fetchImpl,
    });
  }

  /** @internal Webhook secret derived from the key (cached). */
  _webhookSecret(): Promise<string> {
    this.#webhookSecret ??= webhookSecretFromApiKey(this.#apiKey);
    return this.#webhookSecret;
  }

  /** @internal Timeout of a long /v1 request: the explicit one or at least 600000 ms. */
  _longTimeoutMs(override?: number): number {
    const value = override ?? Math.max(this.timeoutMs, DEFAULT_LONG_TIMEOUT_MS);
    validateTimeout("timeoutMs", value);
    return value;
  }

  /** @internal Task creation timeout (POST /generate, /v1/videos): at least 120000 ms. */
  _generateTimeoutMs(): number {
    return Math.max(this.timeoutMs, DEFAULT_GENERATE_TIMEOUT_MS);
  }

  /**
   * @internal
   * Sends the request with retries and returns a successful response.
   * stream=false: the timeout and signal also cover reading the body (it is in `text`).
   * stream=true: the timeout applies only until the headers, Stream reads the body;
   * a network error is retried only if the request was definitely not sent.
   */
  async _send(method: string, path: string, opts: TransportOptions & { stream?: boolean } = {}): Promise<SendResult> {
    const {
      body,
      auth = true,
      extraHeaders,
      retryStatuses = RETRYABLE_STATUSES,
      signal,
      stream = false,
    } = opts;
    const timeoutMs = opts.timeoutMs ?? this.timeoutMs;
    validateTimeout("timeoutMs", timeoutMs);
    const maxRetries = opts.maxRetries ?? this.maxRetries;
    validateMaxRetries(maxRetries);
    const retrySentErrors = opts.retrySentErrors ?? !stream;
    const url = `${this.baseUrl}${path}`;
    // Order matters, case does not: user headers do not override the API key;
    // the resources have already reduced Idempotency-Key to a single value.
    const headers: Record<string, string> = {};
    setHeader(headers, "User-Agent", userAgent());
    for (const [name, value] of Object.entries(this.defaultHeaders)) setHeader(headers, name, value);
    for (const [name, value] of Object.entries(extraHeaders ?? {})) setHeader(headers, name, value);
    if (body !== undefined) setHeader(headers, "Content-Type", "application/json");
    if (auth) setHeader(headers, "Authorization", `Bearer ${this.#apiKey}`);
    // An invalid header value is a data error, not a network one: throw before the loop.
    new Headers(headers);
    const idempotencyKey = getHeader(headers, "Idempotency-Key");
    // Serialize once, before the loop: a data error is no reason to retry.
    const payload = body !== undefined ? JSON.stringify(body) : undefined;

    const startedAt = clock.now();
    const { deadlineMs } = opts;
    const windowEnd = opts.retryWindowMs !== undefined ? startedAt + opts.retryWindowMs : undefined;
    /**
     * Whether a retry after `delay` ms is still possible: the retry itself, not just the
     * decision to make it, must fit in the retry window and the total limit for the call.
     */
    const allows = (delay: number): boolean => {
      const now = clock.now();
      if (windowEnd !== undefined && now + delay >= windowEnd) return false;
      if (deadlineMs !== undefined && now + delay >= deadlineMs) return false;
      return true;
    };

    let attempt = 0;
    let conflictAttempt = 0;
    let conflictDeadline: number | undefined;
    // Retry loop: exits either via return (success) or via throw.
    // eslint-disable-next-line no-constant-condition
    while (true) {
      const controller = new AbortController();
      const onUserAbort = () => controller.abort(signal?.reason);
      const cleanup = () => signal?.removeEventListener("abort", onUserAbort);
      if (signal?.aborted) controller.abort(signal.reason);
      else signal?.addEventListener("abort", onUserAbort, { once: true });
      let timedOut = false;
      const attemptTimeout =
        deadlineMs !== undefined ? Math.max(1, Math.min(timeoutMs, deadlineMs - clock.now())) : timeoutMs;
      const timeoutHandle = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, attemptTimeout);

      let resp: Response;
      let text = "";
      try {
        resp = await this.fetchImpl(url, {
          method,
          headers,
          body: payload,
          signal: controller.signal,
        });
        // Read the body under the same timeout and signal (except for a successful stream).
        if (!stream || !resp.ok) text = await resp.text();
      } catch (e) {
        clearTimeout(timeoutHandle);
        cleanup();
        // Cancelled by the user: do not retry, rethrow as is (AbortError).
        if (signal?.aborted) throw e;
        const notSent = isNotSentError(e);
        const delay = backoffDelayMs(attempt);
        if ((retrySentErrors || notSent) && attempt < maxRetries && allows(delay)) {
          await sleep(delay, signal);
          attempt += 1;
          continue;
        }
        throw networkError(e, { attempt, notSent, stream, timedOut, timeoutMs: attemptTimeout, idempotencyKey });
      }
      clearTimeout(timeoutHandle);
      if (!stream || !resp.ok) cleanup();

      if (retryStatuses.has(resp.status) && attempt < maxRetries) {
        // A Retry-After longer than MAX_RETRY_AFTER_MS: no retry, the error has retryAfterMs.
        const delay = parseRetryAfterMs(resp.headers) ?? backoffDelayMs(attempt);
        if (delay <= MAX_RETRY_AFTER_MS && allows(delay)) {
          await sleep(delay, signal);
          attempt += 1;
          continue;
        }
      }

      // 409 after the SDK's own retry: the first request with this key is still running
      // on the server. Wait for its saved response instead of giving up.
      if (resp.status === 409 && idempotencyKey && attempt > 0 && !stream) {
        const now = clock.now();
        conflictDeadline ??= now + CONFLICT_WAIT_BUDGET_MS;
        const delay = Math.min(backoffDelayMs(conflictAttempt), 5_000, conflictDeadline - now);
        if (now < conflictDeadline && allows(delay)) {
          await sleep(delay, signal);
          conflictAttempt += 1;
          continue;
        }
      }

      if (!resp.ok) throw statusError(resp, text, idempotencyKey);
      return { response: resp, text, controller, cleanup };
    }
  }

  /**
   * @internal
   * Generic typed request helper. Use the public resources from user code.
   */
  async _request<T = unknown>(method: string, path: string, opts: TransportOptions = {}): Promise<T> {
    const { response, text } = await this._send(method, path, opts);
    if (response.status === 204 || !text) return undefined as T;
    try {
      return JSON.parse(text) as T;
    } catch {
      const err = new APIResponseValidationError(
        `Invalid JSON in HTTP ${response.status} response`,
        response.status,
        truncate(text, 2000),
      );
      err.headers = headersToObject(response.headers);
      err.requestId = response.headers.get("x-request-id") ?? undefined;
      err.idempotencyKey = getHeader(opts.extraHeaders, "Idempotency-Key");
      throw err;
    }
  }
}

function networkError(
  e: unknown,
  ctx: {
    attempt: number;
    notSent: boolean;
    stream: boolean;
    timedOut: boolean;
    timeoutMs: number;
    idempotencyKey?: string;
  },
): NetworkError {
  const reason = ctx.timedOut ? `timed out after ${ctx.timeoutMs}ms` : e instanceof Error ? e.message : String(e);
  let message: string;
  if (ctx.notSent) {
    message = `Could not connect after ${ctx.attempt + 1} attempts: ${reason}`;
  } else {
    message = `Network error after ${ctx.attempt + 1} attempts: ${reason}`;
    if (ctx.stream) {
      message += ". The request may have reached the server; a streamed response cannot be replayed";
    } else if (ctx.idempotencyKey) {
      message +=
        `. The request may still be running on the server: repeat it with idempotencyKey ` +
        `"${ctx.idempotencyKey}", not a new key — the server returns the result of the first request ` +
        `instead of starting a new one`;
    }
  }
  const err = ctx.timedOut || isTimeoutError(e) ? new APITimeoutError(message) : new NetworkError(message);
  err.idempotencyKey = ctx.idempotencyKey;
  (err as { cause?: unknown }).cause = e;
  return err;
}
