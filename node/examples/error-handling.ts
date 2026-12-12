/**
 * Error handling and a safe retry with the same idempotency key.
 *
 *   export NEXUSAPI_API_KEY=...
 *   npx tsx examples/error-handling.ts
 */
import { randomUUID } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import {
  APIStatusError,
  BillingError,
  ConflictError,
  NetworkError,
  NexusClient,
  RateLimitError,
  REQUEST_ERROR_CODES,
  TaskFailedError,
  ValidationError,
  isKnownErrorCode,
  type Task,
} from "nexusapi-sdk";

const client = new NexusClient();

async function createVideo(orderId: string): Promise<Task> {
  // Your own key (for example, an order id): a retry with it won't create a second
  // task or charge you twice, even if the first response was lost.
  const idempotencyKey = `order-${orderId}`;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    try {
      return await client.videos.create({ model: "kling-v4", prompt: "A cat playing the piano", duration: 5, idempotencyKey });
    } catch (e) {
      if (e instanceof NetworkError) console.log(`no response, retrying with the same key ${e.idempotencyKey}`);
      // 409: the first request with this key is still running on the server. Wait
      // and ask again: you get its response, not a new task.
      else if (e instanceof ConflictError) console.log("the first request is still running, waiting");
      else throw e;
    }
    await sleep(1000 * 2 ** attempt);
  }
  throw new Error("API unavailable");
}

try {
  const task = await createVideo(randomUUID());
  await task.wait();
  console.log(task.videoUrl);
} catch (e) {
  if (e instanceof TaskFailedError) {
    // The task failed and the money is refunded. e.code is the reason, one code for all
    // models; a code this SDK version does not know yet is treated as "unmapped".
    const code = isKnownErrorCode(e.code) ? e.code : "unmapped";
    if (REQUEST_ERROR_CODES.has(code)) console.log(`Change the request (${code}): ${e.message}`);
    else console.log(`Temporary failure (${code}): try again later with a new key`);
  } else if (e instanceof BillingError) console.log("Insufficient funds: top up the balance");
  else if (e instanceof RateLimitError) console.log("The key's rate limit is exceeded: wait and retry");
  else if (e instanceof ValidationError) console.log(`Invalid parameters: ${e.message}`);
  else if (e instanceof APIStatusError) console.log(`API error ${e.status}: ${e.message} (requestId=${e.requestId})`);
  else throw e;
}
