/**
 * errorCode: the reason a task failed, in the task, the webhook, TaskFailedError and /v1.
 */
import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import {
  ERROR_CODES,
  InternalServerError,
  isKnownErrorCode,
  NexusClient,
  REQUEST_ERROR_CODES,
  TaskFailedError,
  unwrapWebhook,
} from "../dist/index.js";

const json = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const client = (responder, extra = {}) =>
  new NexusClient({
    apiKey: "k-123",
    baseUrl: "https://api.test",
    maxRetries: 0,
    fetch: async (url, init) => responder(String(url), init),
    ...extra,
  });

const TEXT =
  "Запрос не прошёл модерацию модели: недопустимый контент в референс-изображении №2. " +
  "Средства за задание возвращены.";
const FAILED = { task_id: "t-1", status: "failed", result: null, error: TEXT, error_code: "content_moderation" };

describe("task errorCode", () => {
  it("is read from GET /tasks and thrown by wait() as TaskFailedError.code", async () => {
    const task = await client(() => json(200, FAILED)).tasks.get("t-1");
    assert.equal(task.errorCode, "content_moderation");
    assert.equal(JSON.parse(JSON.stringify(task)).errorCode, "content_moderation");
    await assert.rejects(task.wait(), (e) => {
      assert.ok(e instanceof TaskFailedError);
      assert.equal(e.code, "content_moderation");
      assert.ok(REQUEST_ERROR_CODES.has(e.code));
      assert.deepEqual(e.responseBody, { task_id: "t-1", error: TEXT, error_code: "content_moderation" });
      assert.equal(e.taskId, "t-1");
      return true;
    });
  });

  it("refresh() updates it", async () => {
    const answers = [{ task_id: "t-1", status: "processing" }, FAILED];
    const task = await client(() => json(200, answers.shift())).tasks.get("t-1");
    assert.equal(task.errorCode, undefined);
    assert.equal((await task.refresh()).errorCode, "content_moderation");
  });

  it("null or not a string is undefined (tasks that failed before 13.12.2026)", async () => {
    for (const value of [null, 42, { code: "x" }]) {
      const task = await client(() => json(200, { ...FAILED, error_code: value })).tasks.get("t-1");
      assert.equal(task.errorCode, undefined);
      await assert.rejects(task.wait(), (e) => e instanceof TaskFailedError && e.code === undefined);
    }
  });

  it("an unknown code is kept as is", async () => {
    const task = await client(() => json(200, { ...FAILED, error_code: "brand_new_reason" })).tasks.get("t-1");
    assert.equal(task.errorCode, "brand_new_reason");
    assert.ok(!isKnownErrorCode(task.errorCode));
  });
});

describe("/v1 failures", () => {
  it("v1.videos.wait throws TaskFailedError with the video's error.code", async () => {
    const video = {
      id: "v-1",
      object: "video",
      status: "failed",
      progress: 0,
      created_at: 1,
      error: { message: TEXT, type: "api_error", code: "input_invalid" },
    };
    await assert.rejects(client(() => json(200, video)).v1.videos.wait("v-1"), (e) => {
      assert.ok(e instanceof TaskFailedError);
      assert.equal(e.code, "input_invalid");
      assert.equal(e.responseBody.error_code, "input_invalid");
      assert.equal(e.taskId, "v-1");
      return true;
    });
  });

  it("a video without a code gives code undefined", async () => {
    const video = { id: "v-1", status: "failed", error: { message: "x", type: "api_error", code: null } };
    await assert.rejects(
      client(() => json(200, video)).v1.videos.wait("v-1"),
      (e) => e instanceof TaskFailedError && e.code === undefined,
    );
  });

  it("a 500 from v1.images.generate has code and taskId", async () => {
    const body = { error: { message: TEXT, type: "api_error", code: "content_moderation", task_id: "t-9" } };
    await assert.rejects(
      client(() => json(500, body)).v1.images.generate({ model: "m", prompt: "p" }),
      (e) => e instanceof InternalServerError && e.code === "content_moderation" && e.taskId === "t-9",
    );
  });
});

describe("webhook and codes", () => {
  it("the webhook event has error_code", async () => {
    const body = JSON.stringify({ task_id: "t-1", status: "failed", error: TEXT, error_code: "generation_failed" });
    const ts = Math.floor(Date.now() / 1000);
    const sig = createHmac("sha256", "whsec_x").update(`${ts}.`).update(body).digest("hex");
    const event = await unwrapWebhook(
      body,
      { "x-nexus-timestamp": String(ts), "x-nexus-signature": `v1=${sig}` },
      "whsec_x",
    );
    assert.equal(event.error_code, "generation_failed");
    assert.ok(!REQUEST_ERROR_CODES.has(event.error_code));
  });

  it("ERROR_CODES and REQUEST_ERROR_CODES", () => {
    assert.equal(new Set(ERROR_CODES).size, 14);
    assert.equal(ERROR_CODES.length, 14);
    assert.deepEqual(
      [...REQUEST_ERROR_CODES].sort(),
      ["content_moderation", "copyright_restricted", "input_download_failed", "input_invalid", "invalid_parameters"],
    );
    assert.ok(ERROR_CODES.includes("unmapped"));
    assert.ok(Object.isFrozen(ERROR_CODES));
  });

  it("isKnownErrorCode", () => {
    assert.equal(isKnownErrorCode("content_moderation"), true);
    assert.equal(isKnownErrorCode("brand_new_reason"), false);
    assert.equal(isKnownErrorCode(undefined), false);
    assert.equal(isKnownErrorCode(42), false);
  });
});
