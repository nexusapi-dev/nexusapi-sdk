/**
 * Receiving webhooks with signature verification — on node:http, no frameworks.
 *
 *   export NEXUSAPI_WEBHOOK_SECRET=whsec_...   # await client.webhooks.secret()
 *   npx tsx examples/webhook-server.ts         # listens on :8080
 *
 * In Express it is the same: express.raw({ type: "application/json" }) and
 * unwrapWebhook(req.body, req.headers, secret).
 */
import { createServer, type IncomingMessage } from "node:http";
import { unwrapWebhook, WebhookVerificationError } from "nexusapi-sdk";

const secret = process.env.NEXUSAPI_WEBHOOK_SECRET;
if (!secret) throw new Error("set NEXUSAPI_WEBHOOK_SECRET");

const MAX_BODY_BYTES = 1024 * 1024; // events are small; anything larger is not from NexusAPI

/** The raw body bytes: the signature is computed over them, not over the parsed JSON. */
async function readBody(req: IncomingMessage): Promise<Buffer> {
  const parts: Buffer[] = [];
  let size = 0;
  for await (const part of req) {
    size += (part as Buffer).length;
    if (size > MAX_BODY_BYTES) throw new Error("body too large");
    parts.push(part as Buffer);
  }
  return Buffer.concat(parts);
}

const server = createServer(async (req, res) => {
  // The whole handler is in try: a dropped connection or a malformed request must not
  // crash the process with an unhandled error.
  try {
    const event = await unwrapWebhook(await readBody(req), req.headers, secret);
    console.log("task", event.task_id, "→", event.status, event.result);
    res.writeHead(200).end();
  } catch (e) {
    if (e instanceof WebhookVerificationError) console.log("rejected:", e.message);
    else console.error("failed to accept the webhook:", e);
    if (!res.headersSent && !res.destroyed) res.writeHead(400).end();
  }
});
server.requestTimeout = 10_000; // a slow client can't hold the connection forever
server.listen(8080);
