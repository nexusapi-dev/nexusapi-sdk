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
  ValidationError,
  type Task,
} from "nexusapi-sdk";

const client = new NexusClient();

async function createVideo(orderId: string): Promise<Task> {
  // Your own key (for example, an order id): a retry with it won't create a second
  // task or charge you twice, even if the first response was lost.
  const idempotencyKey = `order-${orderId}`;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    try {
      return await client.videos.create({ model: "kling-v4", prompt: "Кот играет на пианино", duration: 5, idempotencyKey });
    } catch (e) {
      if (e instanceof NetworkError) console.log(`нет ответа, повторяю с тем же ключом ${e.idempotencyKey}`);
      // 409: the first request with this key is still running on the server. Wait
      // and ask again: you get its response, not a new task.
      else if (e instanceof ConflictError) console.log("первый запрос ещё выполняется, жду");
      else throw e;
    }
    await sleep(1000 * 2 ** attempt);
  }
  throw new Error("API недоступен");
}

try {
  const task = await createVideo(randomUUID());
  await task.wait();
  console.log(task.videoUrl);
} catch (e) {
  if (e instanceof BillingError) console.log("Недостаточно средств — пополните баланс");
  else if (e instanceof RateLimitError) console.log("Превышен лимит запросов ключа — подождите");
  else if (e instanceof ValidationError) console.log(`Неверные параметры: ${e.message}`);
  else if (e instanceof APIStatusError) console.log(`Ошибка API ${e.status}: ${e.message} (requestId=${e.requestId})`);
  else throw e;
}
