/**
 * Internal constants and helpers shared by the native and /v1 resources.
 * Not exported from the package.
 */

import type { RequestOptions, TransportOptions } from "./client.js";
import { NetworkError, NexusError } from "./errors.js";

/** RequestOptions (public) → transport options. An explicit timeoutMs is the total limit for the call. */
export function requestTransport(options: RequestOptions): TransportOptions {
  return {
    signal: options.signal,
    timeoutMs: options.timeoutMs,
    deadlineMs: deadlineFrom(options.timeoutMs),
    maxRetries: options.maxRetries,
    extraHeaders: options.headers,
  };
}

/**
 * @internal Monotonic clock for deadlines and the retry window: changing the system
 * time does not shift it. An object rather than a function, so tests can replace it.
 */
export const clock = { now: (): number => performance.now() };

export function deadlineFrom(timeoutMs: number | undefined): number | undefined {
  return timeoutMs === undefined ? undefined : clock.now() + timeoutMs;
}

/** Sets a header case-insensitively: `authorization` and `Authorization` are the same header. */
export function setHeader(headers: Record<string, string>, name: string, value: string): void {
  const lower = name.toLowerCase();
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === lower) delete headers[key];
  }
  headers[name] = value;
}

export function getHeader(headers: Record<string, string> | undefined, name: string): string | undefined {
  if (!headers) return undefined;
  const lower = name.toLowerCase();
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === lower) return value;
  }
  return undefined;
}

/**
 * The call's idempotency key: `idempotencyKey` from the params, otherwise
 * Idempotency-Key from the call's headers (case-insensitive), otherwise a new one.
 */
export function resolveIdempotencyKey(paramKey: string | undefined, headers: Record<string, string> | undefined): string {
  return generateIdempotencyKey(paramKey ?? getHeader(headers, "Idempotency-Key"));
}

/** A polling error worth waiting out rather than aborting the wait for the task. */
export function isTransientError(e: unknown): boolean {
  if (e instanceof NetworkError) return true;
  return e instanceof NexusError && e.status !== undefined && (e.status === 429 || e.status >= 500);
}

// Statuses we retry. 429: let the rate limit release; 5xx: server
// instability that may go away by itself.
export const RETRYABLE_STATUSES: ReadonlySet<number> = new Set([429, 500, 502, 503, 504]);

// The server binds generations (/generate, /v1/images, /v1/videos) to the
// Idempotency-Key: a retry after a 5xx or a dropped connection returns the same task, and
// after a 504 from /v1/images the retry keeps waiting for it, so we retry them as usual.
//
// Chat is not bound to a task. The server saves two chat responses under the key: a
// successful one, and 424 when the request reached the model provider but no complete
// answer came back (a retry with the same key gets the same 424 and is not sent again;
// 424 is not retried). 503 means the request did not reach the provider or the provider
// rejected it: nothing is charged, so a retry is safe. 502/504 come from the proxy while
// the server is still working: a retry with the same key gets 409 (the SDK waits) or the
// saved response. A 500 may come after the model was called and is not saved, so we do
// not retry it.
export const CHAT_RETRY_STATUSES: ReadonlySet<number> = new Set([429, 502, 503, 504]);

// The Idempotency-Key lock on the server lives 900 s: after that a chat retry could run
// the model a second time while the first request is still going. Chat retries and waits
// on 409 happen only within the first 840 s of the call (a margin before the lock ends).
export const CHAT_RETRY_WINDOW_MS = 840_000;

// For /v1/images, 500 means the task failed: a retry with the same key returns
// the same failed task. Other 5xx are retried.
export const IMAGES_RETRY_STATUSES: ReadonlySet<number> = new Set([429, 502, 503, 504]);

// The server does not save the SSE stream at all: we retry only responses that came
// before the generation started.
export const SAFE_RETRY_STATUSES: ReadonlySet<number> = new Set([429, 503]);

// The server holds chat and /v1/images/generations requests for a long time: images up to
// 180 s (Seedream Pro up to 540 s), an LLM response takes minutes. Wait at least 600 s.
// Note: Node's built-in fetch (undici) itself waits for response headers no longer than
// 300 s; longer only with a custom fetch (undici Agent with headersTimeout: 0).
export const DEFAULT_LONG_TIMEOUT_MS = 600_000;

// For some models POST /generate checks the input files before responding (up to about
// 100 s).
export const DEFAULT_GENERATE_TIMEOUT_MS = 120_000;

// The longest Retry-After the SDK waits out before a retry. If the server asks to wait
// longer (a model is switched off for a few minutes), a retry right away would fail the
// same way, so the error is thrown at once with `retryAfterMs`.
export const MAX_RETRY_AFTER_MS = 60_000;

// How long to wait for the server to finish the first request if the SDK's own retry
// got 409 "still running".
export const CONFLICT_WAIT_BUDGET_MS = 120_000;

// Maximum for setTimeout: Node turns anything larger into 1 ms.
export const MAX_TIMER_MS = 2_147_483_647;

export function generateIdempotencyKey(userKey?: string): string {
  if (userKey) {
    validateIdempotencyKey(userKey);
    return userKey;
  }
  // The sdk- prefix helps tell auto-generated keys from user-provided ones in logs.
  return `sdk-${randomUUID()}`;
}

/** The server accepts keys of 8–256 characters; check before sending. */
export function validateIdempotencyKey(key: string): void {
  if (key.length < 8 || key.length > 256) {
    throw new RangeError("idempotencyKey must be 8-256 characters long");
  }
  // An HTTP header value: printable ASCII only, otherwise fetch throws TypeError.
  if (!/^[\x20-\x7e]+$/.test(key)) {
    throw new RangeError("idempotencyKey must contain printable ASCII characters only");
  }
}

/**
 * UUID v4 without a static import of node:crypto, so the package also builds for
 * the browser/edge. Node 18 without a flag has no global crypto, so then the key comes
 * from Math.random: it is not secret, only uniqueness matters.
 */
function randomUUID(): string {
  const c = (globalThis as { crypto?: { randomUUID?: () => string } }).crypto;
  if (typeof c?.randomUUID === "function") return c.randomUUID();
  const hex = Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16));
  hex[12] = "4";
  hex[16] = ((parseInt(hex[16]!, 16) & 0x3) | 0x8).toString(16);
  const s = hex.join("");
  return `${s.slice(0, 8)}-${s.slice(8, 12)}-${s.slice(12, 16)}-${s.slice(16, 20)}-${s.slice(20)}`;
}

export function backoffDelayMs(attempt: number): number {
  // 0 → 500-625, 1 → 1000-1250, 2 → 2000-2500, 3+ → 4000-5000 (jitter up to +25%).
  const base = Math.min(4000, 500 * 2 ** attempt);
  return Math.round(base * (1 + Math.random() * 0.25));
}

/**
 * Retry-After in ms: `retry-after-ms`, `retry-after` (seconds or an HTTP date).
 * undefined if the header is missing or the value is unusable (negative, not a number,
 * infinite).
 */
export function parseRetryAfterMs(headers: Headers): number | undefined {
  let ms: number | undefined;
  const rawMs = headers.get("retry-after-ms");
  const raw = headers.get("retry-after");
  if (rawMs) {
    ms = Number(rawMs);
  } else if (raw) {
    const seconds = Number(raw);
    if (raw.trim() !== "" && !Number.isNaN(seconds)) {
      ms = seconds * 1000;
    } else {
      const date = Date.parse(raw);
      if (!Number.isNaN(date)) ms = date - Date.now();
    }
  }
  if (ms === undefined || !Number.isFinite(ms) || ms < 0) {
    return undefined;
  }
  return ms;
}

/** A pause that a signal can interrupt (it then rejects with signal.reason). */
export function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(abortReason(signal));
      return;
    }
    const onAbort = () => {
      clearTimeout(timer);
      reject(abortReason(signal!));
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, Math.min(Math.max(0, ms), MAX_TIMER_MS));
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

export function abortReason(signal: AbortSignal): unknown {
  return signal.reason ?? new DOMException("This operation was aborted", "AbortError");
}

/** A copy of the object without undefined/null values. */
export function compact(obj: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== undefined && v !== null) out[k] = v;
  }
  return out;
}

export function truncate(text: string, limit = 500): string {
  const t = text.trim();
  return t.length <= limit ? t : `${t.slice(0, limit)}…`;
}

// Error codes for which the request definitely did not reach the server (no connection).
// Only these are retried for the SSE stream: a stream cannot be resent from the middle.
const NOT_SENT_CODES = new Set([
  "ECONNREFUSED",
  "ENOTFOUND",
  "EAI_AGAIN",
  "ENETUNREACH",
  "EHOSTUNREACH",
  "UND_ERR_CONNECT_TIMEOUT",
]);

// undici timeouts: the headers/body/connection did not arrive in time.
const TIMEOUT_CODES = new Set(["UND_ERR_HEADERS_TIMEOUT", "UND_ERR_BODY_TIMEOUT", "UND_ERR_CONNECT_TIMEOUT"]);

export function isTimeoutError(e: unknown): boolean {
  let cur: unknown = e;
  for (let depth = 0; cur && depth < 4; depth += 1) {
    const code = (cur as { code?: unknown }).code;
    if (typeof code === "string" && TIMEOUT_CODES.has(code)) return true;
    if ((cur as { name?: unknown }).name === "TimeoutError") return true;
    cur = (cur as { cause?: unknown }).cause;
  }
  return false;
}

export function isNotSentError(e: unknown): boolean {
  let cur: unknown = e;
  for (let depth = 0; cur && depth < 4; depth += 1) {
    const code = (cur as { code?: unknown }).code;
    if (typeof code === "string" && NOT_SENT_CODES.has(code)) return true;
    // With two addresses (IPv4/IPv6), undici collects the errors in an AggregateError.
    const errs = (cur as { errors?: unknown }).errors;
    if (Array.isArray(errs) && errs.length > 0 && errs.every((x) => isNotSentError(x))) return true;
    cur = (cur as { cause?: unknown }).cause;
  }
  return false;
}
