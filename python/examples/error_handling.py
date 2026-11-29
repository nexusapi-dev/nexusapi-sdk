"""Error handling and a safe retry with the same idempotency key.

    export NEXUSAPI_API_KEY=...
    python examples/error_handling.py
"""
import time
import uuid

from nexusapi import (
    APIStatusError,
    BillingError,
    ConflictError,
    NetworkError,
    NexusClient,
    RateLimitError,
    Task,
    ValidationError,
)


def create_video(client: NexusClient, order_id: str) -> Task:
    # Your own key (for example, an order id): a retry with it won't create a second
    # task or charge you twice, even if the first response was lost.
    key = f"order-{order_id}"
    for attempt in range(5):
        try:
            return client.videos.create(
                model="kling-v4", prompt="Кот играет на пианино", duration=5, idempotency_key=key,
            )
        except NetworkError as e:
            print(f"нет ответа, повторяю с тем же ключом {e.idempotency_key}")
        except ConflictError:
            # 409: the first request with this key is still running on the server.
            # Wait and ask again: you get its response, not a new task.
            print("первый запрос ещё выполняется, жду")
        time.sleep(2 ** attempt)
    raise RuntimeError("API недоступен")


def main() -> None:
    with NexusClient() as client:
        try:
            task = create_video(client, order_id=uuid.uuid4().hex)
            task.wait()
            print(task.video_url)
        except BillingError:
            print("Недостаточно средств — пополните баланс")
        except RateLimitError:
            print("Превышен лимит запросов ключа — подождите")
        except ValidationError as e:
            print(f"Неверные параметры: {e}")
        except APIStatusError as e:
            # request_id is for contacting support
            print(f"Ошибка API {e.status_code}: {e} (request_id={e.request_id})")


if __name__ == "__main__":
    main()
