/**
 * 0.6.0: runs from a template without a prompt, client.templates, several webhook
 * secrets, a long Retry-After is thrown at once with retryAfterMs.
 */
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import {
  InternalServerError,
  NexusClient,
  NotFoundError,
  RateLimitError,
  WebhookVerificationError,
  unwrapWebhook,
  verifyWebhookSignature,
  webhookSecretFromApiKey,
} from "../dist/index.js";

function mockFetch(responder) {
  const calls = [];
  const fetchMock = async (url, init) => {
    const call = {
      url: String(url),
      method: init?.method ?? "GET",
      headers: init?.headers ?? {},
      body: init?.body ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    return responder(call, calls.length);
  };
  return { fetchMock, calls };
}

const json = (status, body, headers) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...(headers ?? {}) } });

const client = (fetchMock, extra = {}) =>
  new NexusClient({ apiKey: "k-123", baseUrl: "https://api.test", maxRetries: 0, fetch: fetchMock, ...extra });

const hasHeader = (headers, name) => Object.keys(headers).some((k) => k.toLowerCase() === name);

const TEMPLATE = {
  key: "tpl-dance-v2",
  name: "Dance",
  source_id: "dance",
  image_count: 2,
  slots: ["@image1: person", "@image2: background"],
  defaults: {
    model_name: "nexus-genjutsu",
    mode: "object_swap",
    duration: 8,
    resolution: "720p",
    aspect_ratio: "9:16",
    generate_audio: true,
    video_urls: ["https://media.test/src.mp4"],
    image_urls: ["https://media.test/a.jpg", "https://media.test/b.jpg"],
    audio_urls: [],
  },
};

// ============================================================
// A run from a template: no prompt in the body
// ============================================================

describe("template runs", () => {
  it("videos.create without prompt sends no prompt field", async () => {
    const { fetchMock, calls } = mockFetch(() => json(202, { task_id: "t-1" }));
    const task = await client(fetchMock).videos.create({
      model: "nexus-genjutsu",
      template_key: "tpl-dance-v2",
      image_urls: ["https://my.test/me.jpg", "https://my.test/bg.jpg"],
    });
    assert.equal(task.id, "t-1");
    assert.deepEqual(calls[0].body, {
      params: {
        model_name: "nexus-genjutsu",
        template_key: "tpl-dance-v2",
        image_urls: ["https://my.test/me.jpg", "https://my.test/bg.jpg"],
      },
    });
  });

  it("videos.create with a prompt still sends it", async () => {
    const { fetchMock, calls } = mockFetch(() => json(202, { task_id: "t-1" }));
    await client(fetchMock).videos.create({ model: "kling-v4", prompt: "a cat", duration: 5 });
    assert.deepEqual(calls[0].body.params, { model_name: "kling-v4", prompt: "a cat", duration: 5 });
  });

  it("v1.videos.create without prompt sends no prompt field", async () => {
    const { fetchMock, calls } = mockFetch(() => json(200, { id: "v-1", status: "queued" }));
    await client(fetchMock).v1.videos.create({ model: "nexus-genjutsu", template_key: "tpl-dance-v2" });
    assert.deepEqual(calls[0].body, { model: "nexus-genjutsu", template_key: "tpl-dance-v2" });
  });
});

// ============================================================
// client.templates
// ============================================================

describe("client.templates", () => {
  it("list() and get() read /public/templates without the key", async () => {
    const { fetchMock, calls } = mockFetch((call) =>
      call.url.endsWith("/public/templates") ? json(200, [TEMPLATE]) : json(200, TEMPLATE),
    );
    const c = client(fetchMock);
    assert.deepEqual((await c.templates.list()).map((t) => t.key), ["tpl-dance-v2"]);
    const t = await c.templates.get("tpl dance/v2");
    assert.equal(t.image_count, 2);
    assert.equal(t.defaults.model_name, "nexus-genjutsu");
    assert.equal(calls[1].url, "https://api.test/public/templates/tpl%20dance%2Fv2");
    assert.ok(calls.every((call) => !hasHeader(call.headers, "authorization")));
  });

  it("an unknown key is NotFoundError, an empty key is a TypeError", async () => {
    const { fetchMock } = mockFetch(() => json(404, { detail: "Template not found" }));
    await assert.rejects(client(fetchMock).templates.get("nope"), NotFoundError);
    await assert.rejects(client(fetchMock).templates.get(""), TypeError);
  });
});

// ============================================================
// Several webhook secrets (after an API key change)
// ============================================================

function signed(body, secret, ts = Math.floor(Date.now() / 1000)) {
  const sig = createHmac("sha256", secret).update(`${ts}.`).update(body).digest("hex");
  return { "x-nexus-timestamp": String(ts), "x-nexus-signature": `v1=${sig}` };
}

const BODY = JSON.stringify({ task_id: "t-1", status: "completed", result: { video_url: "u" } });
const NEW = "whsec_new";
const OLD = "whsec_old";

describe("several webhook secrets", () => {
  it("accepts a signature made with any of them", async () => {
    for (const signedWith of [NEW, OLD]) {
      const event = await unwrapWebhook(BODY, signed(BODY, signedWith), [NEW, OLD]);
      assert.equal(event.task_id, "t-1");
      await verifyWebhookSignature(BODY, signed(BODY, signedWith), [NEW, OLD]);
    }
    await assert.rejects(unwrapWebhook(BODY, signed(BODY, "whsec_other"), [NEW, OLD]), /does not match/);
  });

  it("rejects an empty list or an empty secret in it", async () => {
    // undefined: an unset env variable, process.env.NEXUS_WEBHOOK_SECRET
    for (const secret of [[], [NEW, ""], "", undefined, null]) {
      await assert.rejects(
        verifyWebhookSignature(BODY, signed(BODY, NEW), secret),
        (e) => e instanceof WebhookVerificationError && /empty/.test(e.message),
      );
    }
  });

  it("rejects a secret of the wrong type", async () => {
    for (const secret of [new TextEncoder().encode(NEW), [NEW, null], 123]) {
      await assert.rejects(
        unwrapWebhook(BODY, signed(BODY, NEW), secret),
        (e) => e instanceof WebhookVerificationError && /must be a string/.test(e.message),
      );
    }
  });

  it("client.webhooks.unwrap takes { secret: [...] }; without it, the client's key secret", async () => {
    const c = client(mockFetch(() => json(500, {})).fetchMock);
    const own = await webhookSecretFromApiKey("k-123");
    for (const signedWith of [own, OLD]) {
      const event = await c.webhooks.unwrap(BODY, signed(BODY, signedWith), { secret: [own, OLD] });
      assert.equal(event.status, "completed");
    }
    assert.equal((await c.webhooks.unwrap(BODY, signed(BODY, own))).task_id, "t-1");
    await assert.rejects(c.webhooks.verifySignature(BODY, signed(BODY, OLD)), WebhookVerificationError);
  });
});

// ============================================================
// Retry-After longer than 60 s: no retry, error with retryAfterMs
// ============================================================

describe("long Retry-After", () => {
  it("is thrown at once with retryAfterMs", { timeout: 5_000 }, async () => {
    const { fetchMock, calls } = mockFetch(() =>
      json(
        503,
        { detail: "Model is temporarily unavailable. No funds were charged; retry in about 5 min." },
        { "retry-after": "300" },
      ),
    );
    await assert.rejects(
      client(fetchMock, { maxRetries: 2 }).videos.create({ model: "m", prompt: "p" }),
      (e) => e instanceof InternalServerError && e.status === 503 && e.retryAfterMs === 300_000,
    );
    assert.equal(calls.length, 1);
  });

  it("the error after retries keeps retryAfterMs; no header means undefined", { timeout: 5_000 }, async () => {
    const { fetchMock, calls } = mockFetch(() => json(429, { detail: "slow down" }, { "retry-after": "0" }));
    await assert.rejects(
      client(fetchMock, { maxRetries: 2 }).tasks.get("t-1"),
      (e) => e instanceof RateLimitError && e.retryAfterMs === 0,
    );
    assert.equal(calls.length, 3);
    const notFound = mockFetch(() => json(404, { detail: "Task not found" }));
    await assert.rejects(client(notFound.fetchMock).tasks.get("t-1"), (e) => e.retryAfterMs === undefined);
  });
});
