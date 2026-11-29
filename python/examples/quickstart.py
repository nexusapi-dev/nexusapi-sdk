"""An image and a video via the native API.

    export NEXUSAPI_API_KEY=...
    python examples/quickstart.py
"""
from nexusapi import NexusClient


def main() -> None:
    with NexusClient() as client:  # key from NEXUSAPI_API_KEY
        # Image: generate() waits for the result itself.
        image = client.images.generate(model="nano-banana", prompt="Минималистичный логотип кофейни")
        print("image:", image.image_url)

        # Video: create() returns the task right away; wait for it separately.
        task = client.videos.create(model="kling-v4", prompt="Кот играет на пианино", duration=5)
        print("video task:", task.id)
        task.wait(timeout=600)
        print("video:", task.video_url)


if __name__ == "__main__":
    main()
