/**
 * Text model: a regular response and streaming.
 *
 *   export NEXUSAPI_API_KEY=...
 *   npx tsx examples/chat-stream.ts
 */
import { NexusClient } from "nexusapi-sdk";

const client = new NexusClient();
const model = "gpt-6-luna";

const reply = await client.chat.completions.create({
  model,
  messages: [{ role: "user", content: "In one sentence: what is idempotency?" }],
  max_tokens: 300,
});
console.log(reply.choices[0]?.message.content);
console.log("usage:", reply.usage);

// Stream: print the text as it is generated.
const stream = await client.chat.completions.create({
  model,
  messages: [{ role: "user", content: "Name three colors of the rainbow" }],
  stream: true,
});
for await (const chunk of stream) {
  process.stdout.write(chunk.choices[0]?.delta?.content ?? "");
}
process.stdout.write("\n");

// Only the final result of the stream, as a single response.
const final = await (
  await client.chat.completions.create({ model, messages: [{ role: "user", content: "Say “done”" }], stream: true })
).finalCompletion();
console.log(final.choices[0]?.message.content);
