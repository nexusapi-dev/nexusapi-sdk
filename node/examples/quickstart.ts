/**
 * An image and a video via the native API.
 *
 *   export NEXUSAPI_API_KEY=...
 *   npx tsx examples/quickstart.ts
 */
import { NexusClient } from "nexusapi-sdk";

const client = new NexusClient(); // key from NEXUSAPI_API_KEY

// Image: generate() waits for the result itself.
const image = await client.images.generate({ model: "nano-banana", prompt: "Минималистичный логотип кофейни" });
console.log("image:", image.imageUrl);

// Video: create() returns the task right away; wait for it separately.
const task = await client.videos.create({ model: "kling-v4", prompt: "Кот играет на пианино", duration: 5 });
console.log("video task:", task.id);
await task.wait({ timeoutMs: 600_000 });
console.log("video:", task.videoUrl);
