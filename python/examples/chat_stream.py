"""Text model: a regular response and streaming.

    export NEXUSAPI_API_KEY=...
    python examples/chat_stream.py
"""
from nexusapi import NexusClient

MODEL = "gpt-6-luna"


def main() -> None:
    with NexusClient() as client:
        reply = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": "In one sentence: what is idempotency?"}],
            max_tokens=300,
        )
        print(reply["choices"][0]["message"]["content"])
        print("usage:", reply.get("usage"))

        # Stream: print the text as it is generated.
        with client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": "Name three colors of the rainbow"}],
            stream=True,
        ) as stream:
            for chunk in stream:
                for choice in chunk.get("choices") or []:
                    print(choice.get("delta", {}).get("content") or "", end="", flush=True)
        print()

        # Only the final result of the stream, as a single response.
        final = client.chat.completions.create(
            model=MODEL, messages=[{"role": "user", "content": "Say “done”"}], stream=True,
        ).final_completion()
        print(final["choices"][0]["message"]["content"])


if __name__ == "__main__":
    main()
