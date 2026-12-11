/**
 * The SDK exception hierarchy. All inherit from NexusError —
 * `catch (e) { if (e instanceof NexusError) ... }` catches everything.
 *
 * ```
 * NexusError
 * ├── APIStatusError              HTTP error response (has a status)
 * │   ├── ValidationError         400 / 422
 * │   ├── AuthenticationError     401 (and no key when creating the client)
 * │   ├── BillingError            402
 * │   ├── PermissionError         403
 * │   ├── NotFoundError           404
 * │   ├── ConflictError           409
 * │   ├── RateLimitError          429
 * │   └── InternalServerError     5xx
 * ├── NetworkError                no response: connection failed or dropped
 * │   └── APITimeoutError         the request timeout expired
 * ├── APIResponseValidationError  the response is in the wrong format
 * ├── StreamError                 an error inside the SSE stream
 * ├── TaskTimeoutError            task.wait() timed out
 * ├── TaskFailedError             the task finished with an error
 * └── WebhookVerificationError    the webhook signature failed verification
 * ```
 */

export class NexusError extends Error {
  status?: number;
  responseBody?: unknown;
  /** Response headers (if there was a response). */
  headers?: Record<string, string>;
  /** The response's X-Request-Id; include it when you contact support. */
  requestId?: string;
  /** Fields of the error object in the OpenAI format (/v1). */
  code?: string;
  type?: string;
  param?: string;
  /**
   * The request's Idempotency-Key. The server binds generations (/generate, /v1/images,
   * /v1/videos) to the key: a retry with the same key returns the same task and does not
   * charge a second time, even after a 5xx or a dropped connection. For chat the server
   * saves a successful response and a 424 (the outcome at the model is unknown): a retry
   * with the same key returns them and does not call the model again. After a 503
   * nothing was sent or charged; after a 500 a retry may call the model again.
   */
  idempotencyKey?: string;
  /** The task the error relates to (waiting for a task, 504 from /v1/images). */
  taskId?: string;
  /** The task object (a Task or a /v1 video object), if there is one. */
  task?: unknown;
  /**
   * The response's Retry-After, ms: how long to wait before trying again (for example, a
   * 503 while a model is switched off; nothing was charged). The SDK itself waits out at
   * most 60 s before a retry; if the server asks for longer, the error is thrown at once.
   */
  retryAfterMs?: number;

  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message);
    this.name = "NexusError";
    this.status = status;
    this.responseBody = responseBody;
    // Required for `instanceof` to work across compile targets / subclasses.
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

/**
 * The API responded with an HTTP error. Subclasses are per status; other statuses (for
 * example, 413 or 424) come as APIStatusError.
 */
export class APIStatusError extends NexusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "APIStatusError";
  }
}

export class AuthenticationError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "AuthenticationError";
  }
}

export class PermissionError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "PermissionError";
  }
}

export class BillingError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "BillingError";
  }
}

export class RateLimitError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "RateLimitError";
  }
}

export class ValidationError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "ValidationError";
  }
}

export class NotFoundError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "NotFoundError";
  }
}

/**
 * 409 — a request with this Idempotency-Key is still running on the server. If the 409
 * was caused by the SDK's own retry, the SDK waits up to ~2 minutes for the first request
 * to finish. Retry later with the same key: the server returns the result of the first
 * request.
 */
export class ConflictError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "ConflictError";
  }
}

/** 5xx — a server-side error (after the SDK's retries). */
export class InternalServerError extends APIStatusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "InternalServerError";
  }
}

/**
 * No response: could not connect or the connection dropped, and the SDK's retries are
 * exhausted. The original cause is in `.cause`. If the request was already sent, retry
 * with the same `idempotencyKey` — see NexusError.idempotencyKey.
 */
export class NetworkError extends NexusError {
  constructor(message: string, responseBody?: unknown) {
    super(message, undefined, responseBody);
    this.name = "NetworkError";
  }
}

/** The request timeout (`timeoutMs`) expired. */
export class APITimeoutError extends NetworkError {
  constructor(message: string, responseBody?: unknown) {
    super(message, responseBody);
    this.name = "APITimeoutError";
  }
}

/**
 * The server response is in the wrong format: not JSON (for example, a proxy's HTML page)
 * or missing a required field. `.responseBody` is the beginning of the response body.
 */
export class APIResponseValidationError extends NexusError {
  constructor(message: string, status?: number, responseBody?: unknown) {
    super(message, status, responseBody);
    this.name = "APIResponseValidationError";
  }
}

/**
 * An error the server sent inside the SSE stream (after 200 OK).
 * `.responseBody` is the whole event: `{ error: { message, type, code } }`.
 */
export class StreamError extends NexusError {
  constructor(message: string, responseBody?: unknown) {
    super(message, undefined, responseBody);
    this.name = "StreamError";
  }
}

/**
 * Task.wait() passed the deadline before the task finished (client-side).
 * NOT the same as a server 504: this is a local polling timeout. The task
 * keeps running: you can wait for `.task` again without creating a new one.
 */
export class TaskTimeoutError extends NexusError {
  constructor(message: string, responseBody?: unknown) {
    super(message, undefined, responseBody);
    this.name = "TaskTimeoutError";
  }
}

/**
 * The task finished with status='failed' — the provider could not generate it.
 * The money has already been refunded to the key. See `.taskId` and `.responseBody.error`.
 */
export class TaskFailedError extends NexusError {
  constructor(message: string, responseBody?: unknown) {
    super(message, undefined, responseBody);
    this.name = "TaskFailedError";
  }
}

/**
 * The webhook signature failed verification: the headers are missing, the signature does
 * not match, or the request is too old. Reject such a request (respond with 400).
 */
export class WebhookVerificationError extends NexusError {
  constructor(message: string) {
    super(message);
    this.name = "WebhookVerificationError";
  }
}
