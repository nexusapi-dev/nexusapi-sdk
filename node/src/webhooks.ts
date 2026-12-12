/**
 * NexusAPI webhook signature verification (WebCrypto: Node 20+, Deno, Bun, edge).
 *
 * Every webhook comes with the headers:
 *
 * ```
 * X-Nexus-Timestamp: 1764288000
 * X-Nexus-Signature: v1=<hex HMAC-SHA256(secret, "{timestamp}.{raw body}")>
 * ```
 *
 * The secret is `whsec_…`: `client.webhooks.secret()` (GET /webhooks/secret) returns it,
 * and it is also derived from the API key the task was created with. The key cannot be
 * recovered from the secret, so a service that only receives webhooks needs just
 * the secret. After an API key change, webhooks of tasks created with the old key still
 * come signed with the old key's secret: pass both, `[NEW_SECRET, OLD_SECRET]`, until
 * those tasks are done.
 *
 * ```ts
 * import { unwrapWebhook, WebhookVerificationError } from "nexusapi-sdk";
 *
 * app.post("/nexus-callback", express.raw({ type: "application/json" }), async (req, res) => {
 *   try {
 *     const event = await unwrapWebhook(req.body, req.headers, process.env.NEXUS_WEBHOOK_SECRET!);
 *     // event.task_id, event.status, event.result
 *     res.sendStatus(200);
 *   } catch (e) {
 *     if (e instanceof WebhookVerificationError) return res.sendStatus(400);
 *     throw e;
 *   }
 * });
 * ```
 */

import { type ErrorCode, NexusError, WebhookVerificationError } from "./errors.js";

export const SIGNATURE_HEADER = "X-Nexus-Signature";
export const TIMESTAMP_HEADER = "X-Nexus-Timestamp";
/** Allowed clock skew between the sender and the receiver, s. */
export const DEFAULT_WEBHOOK_TOLERANCE_SECONDS = 300;

const SIGNATURE_VERSION = "v1";
const SECRET_PREFIX = "whsec_";
const DERIVATION_LABEL = "nexus-webhook-signing-v1";

/** The body of a task completion webhook. */
export interface WebhookEvent {
  task_id: string;
  status: "completed" | "failed";
  result?: unknown;
  error?: string | null;
  /** Reason code for status="failed" (see ERROR_CODES); null otherwise. */
  error_code?: ErrorCode | null;
  [k: string]: unknown;
}

/** One `whsec_…` secret or several (the signature must match any of them). */
export type WebhookSecrets = string | readonly string[];

/** The raw request body: a string or bytes, exactly as received. */
export type WebhookPayload = string | Uint8Array | ArrayBuffer;

/** Headers: Headers (fetch), a Node/Express object (`req.headers`) or a Map. */
export type WebhookHeaders =
  | Headers
  | Map<string, string>
  | Record<string, string | string[] | undefined>;

export interface VerifyWebhookOptions {
  /** How many seconds the timestamp may differ from the current time. 0 disables the check. */
  toleranceSeconds?: number;
  /** Current time, s (for tests). */
  nowSeconds?: number;
}

const encoder = new TextEncoder();

/** The part of WebCrypto we need (without depending on DOM types in the .d.ts). */
interface SubtleLike {
  importKey(
    format: "raw",
    keyData: Uint8Array,
    algorithm: { name: "HMAC"; hash: "SHA-256" },
    extractable: boolean,
    usages: ["sign"],
  ): Promise<unknown>;
  sign(algorithm: "HMAC", key: unknown, data: Uint8Array): Promise<ArrayBuffer>;
}

function subtle(): SubtleLike {
  const s = (globalThis as { crypto?: { subtle?: SubtleLike } }).crypto?.subtle;
  if (!s) throw new NexusError("WebCrypto (globalThis.crypto.subtle) is not available in this runtime");
  return s;
}

async function hmacSha256Hex(key: string, message: Uint8Array): Promise<string> {
  const cryptoKey = await subtle().importKey(
    "raw",
    encoder.encode(key),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  const sig = new Uint8Array(await subtle().sign("HMAC", cryptoKey, message));
  let hex = "";
  for (const byte of sig) hex += byte.toString(16).padStart(2, "0");
  return hex;
}

/** Compares strings in time that does not depend on the matching prefix. */
function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function headerValue(headers: WebhookHeaders, name: string): string | undefined {
  let value: unknown;
  if (typeof (headers as Headers).get === "function" && !(headers instanceof Map)) {
    value = (headers as Headers).get(name) ?? undefined;
  } else {
    const lower = name.toLowerCase();
    const entries = headers instanceof Map ? headers.entries() : Object.entries(headers);
    for (const [key, item] of entries) {
      if (key.toLowerCase() === lower) {
        value = item;
        break;
      }
    }
  }
  if (Array.isArray(value)) return value.join(",");
  return typeof value === "string" ? value : undefined;
}

function payloadBytes(payload: WebhookPayload): Uint8Array {
  if (typeof payload === "string") return encoder.encode(payload);
  if (payload instanceof Uint8Array) return payload;
  if (payload instanceof ArrayBuffer) return new Uint8Array(payload);
  // A common mistake is passing already parsed JSON (req.body after express.json()).
  throw new TypeError(
    "Webhook payload must be the raw request body (string, Uint8Array/Buffer or ArrayBuffer), not parsed JSON",
  );
}

/** The webhook signing secret for this API key's tasks (without a request to the API). */
export async function webhookSecretFromApiKey(apiKey: string): Promise<string> {
  if (!apiKey) throw new TypeError("apiKey is required");
  return SECRET_PREFIX + (await hmacSha256Hex(apiKey, encoder.encode(DERIVATION_LABEL)));
}

/**
 * Verifies a webhook signature. Throws WebhookVerificationError on failure.
 *
 * @param payload the raw request body, without re-serializing the JSON
 *   (in Express: `express.raw({ type: "application/json" })`).
 * @param headers the request headers (case-insensitive).
 * @param secret the `whsec_…` secret, or an array of them: the signature must match any
 *   one (after an API key change, the new and the old secret).
 */
export async function verifyWebhookSignature(
  payload: WebhookPayload,
  headers: WebhookHeaders,
  secret: WebhookSecrets,
  options: VerifyWebhookOptions = {},
): Promise<void> {
  const secrets: readonly unknown[] =
    secret === undefined || secret === null ? [] : Array.isArray(secret) ? secret : [secret];
  if (!secrets.every((s) => typeof s === "string")) {
    throw new WebhookVerificationError("Webhook secret must be a string or an array of strings");
  }
  if (secrets.length === 0 || !secrets.every((s) => s)) {
    throw new WebhookVerificationError("Webhook secret is empty");
  }
  const timestampRaw = headerValue(headers, TIMESTAMP_HEADER);
  const signatureRaw = headerValue(headers, SIGNATURE_HEADER);
  if (!timestampRaw || !signatureRaw) {
    throw new WebhookVerificationError(`Missing ${TIMESTAMP_HEADER} or ${SIGNATURE_HEADER} header`);
  }
  if (!/^\d+$/.test(timestampRaw.trim())) {
    throw new WebhookVerificationError(`Invalid ${TIMESTAMP_HEADER} header`);
  }
  const timestamp = Number(timestampRaw.trim());
  const tolerance = options.toleranceSeconds ?? DEFAULT_WEBHOOK_TOLERANCE_SECONDS;
  if (!Number.isFinite(tolerance) || tolerance < 0) {
    throw new RangeError("toleranceSeconds must be a non-negative number (0 disables the check)");
  }
  if (tolerance > 0) {
    const now = options.nowSeconds ?? Date.now() / 1000;
    if (Math.abs(now - timestamp) > tolerance) {
      throw new WebhookVerificationError(`Webhook timestamp is outside the tolerance of ${tolerance}s`);
    }
  }
  const body = payloadBytes(payload);
  const prefix = encoder.encode(`${timestamp}.`);
  const signed = new Uint8Array(prefix.length + body.length);
  signed.set(prefix, 0);
  signed.set(body, prefix.length);
  const expected = await Promise.all(secrets.map((s) => hmacSha256Hex(s as string, signed)));
  for (const part of signatureRaw.split(",")) {
    const eq = part.indexOf("=");
    if (eq === -1) continue;
    const version = part.slice(0, eq).trim();
    const value = part.slice(eq + 1).trim();
    if (version === SIGNATURE_VERSION && expected.some((digest) => timingSafeEqual(value, digest))) return;
  }
  throw new WebhookVerificationError("Webhook signature does not match");
}

/**
 * Verifies the signature and returns the event (`task_id`, `status`, `result`, `error`).
 * `secret` is one secret or an array of them, as in verifyWebhookSignature().
 * @throws WebhookVerificationError if verification fails or the body is not a JSON object
 */
export async function unwrapWebhook(
  payload: WebhookPayload,
  headers: WebhookHeaders,
  secret: WebhookSecrets,
  options: VerifyWebhookOptions = {},
): Promise<WebhookEvent> {
  await verifyWebhookSignature(payload, headers, secret, options);
  let event: unknown;
  try {
    event = JSON.parse(typeof payload === "string" ? payload : new TextDecoder().decode(payloadBytes(payload)));
  } catch {
    throw new WebhookVerificationError("Webhook body is not valid JSON");
  }
  if (!event || typeof event !== "object" || Array.isArray(event)) {
    throw new WebhookVerificationError("Webhook body is not a JSON object");
  }
  return event as WebhookEvent;
}
