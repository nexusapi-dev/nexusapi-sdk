"""Error handling and a safe retry with the same idempotency key.

    export NEXUSAPI_API_KEY=...
    python examples/error_handling.py
"""
import time
import uuid

from nexusapi import (
    ERROR_CODES,
    REQUEST_ERROR_CODES,
    APIStatusError,
    BillingError,
    ConflictError,
    NetworkError,
    NexusClient,
    RateLimitError,
    Task,
    TaskFailedError,
    ValidationError,
)


def create_video(client: NexusClient, order_id: str) -> Task:
    # Your own key (for example, an order id): a retry with it won't create a second
    # task or charge you twice, even if the first response was lost.
    key = f"order-{order_id}"
    for attempt in range(5):
        try:
            return client.videos.create(
                model="kling-v4", prompt="A cat playing the piano", duration=5, idempotency_key=key,
            )
        except NetworkError as e:
            print(f"no response, retrying with the same key {e.idempotency_key}")
        except ConflictError:
            # 409: the first request with this key is still running on the server.
            # Wait and ask again: you get its response, not a new task.
            print("the first request is still running, waiting")
        time.sleep(2 ** attempt)
    raise RuntimeError("API unavailable")


def main() -> None:
    with NexusClient() as client:
        try:
            task = create_video(client, order_id=uuid.uuid4().hex)
            task.wait()
            print(task.video_url)
        except TaskFailedError as e:
            # The task failed and the money is refunded. e.code is the reason, one code
            # for all models; a code this SDK version does not know yet is "unmapped".
            code = e.code if e.code in ERROR_CODES else "unmapped"
            if code in REQUEST_ERROR_CODES:
                print(f"Change the request ({code}): {e.message}")
            else:
                print(f"Temporary failure ({code}): try again later with a new key")
        except BillingError:
            print("Insufficient funds: top up the balance")
        except RateLimitError:
            print("The key's rate limit is exceeded: wait and retry")
        except ValidationError as e:
            print(f"Invalid parameters: {e}")
        except APIStatusError as e:
            # request_id is for contacting support
            print(f"API error {e.status_code}: {e} (request_id={e.request_id})")


if __name__ == "__main__":
    main()
