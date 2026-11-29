"""Настройки по умолчанию, коды повторов, версия и User-Agent."""
from __future__ import annotations

import logging
import platform
from importlib.metadata import PackageNotFoundError, version

import httpx

DEFAULT_BASE_URL = "https://nexusapi.dev"
#: Переменные окружения, из которых клиент берёт ключ и адрес API.
ENV_API_KEY = "NEXUSAPI_API_KEY"
ENV_BASE_URL = "NEXUSAPI_BASE_URL"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 2

# Default poll intervals for Task.wait — короче для image-моделей (~5-15s),
# длиннее для video (минуты).
DEFAULT_VIDEO_POLL_INTERVAL = 3.0
DEFAULT_IMAGE_POLL_INTERVAL = 1.5
DEFAULT_VIDEO_WAIT_TIMEOUT = 600.0  # 10 min
# Картинки обычно готовы за 10-60 с, но Seedream Pro идёт до 540 с.
DEFAULT_IMAGE_WAIT_TIMEOUT = 600.0  # 10 min

# Синхронные /v1-запросы (чат, /v1/images/generations) сервер держит долго:
# картинки до 180 с (Seedream Pro до 540 с), ответ LLM — минуты. Таймаут
# чтения для них — не меньше 600 с (лимит прокси API), подключение — по
# обычному таймауту клиента.
DEFAULT_LONG_REQUEST_TIMEOUT = 600.0

# POST /generate у части моделей до ответа проверяет входные файлы (до 90 с).
DEFAULT_GENERATE_TIMEOUT = 120.0

# Больше Retry-After не ждём: вместо часового сна — backoff.
_MAX_RETRY_AFTER = 60.0
# Сколько ждать, пока сервер закончит первый запрос, если повтор самого SDK
# получил 409 «ещё выполняется».
_CONFLICT_WAIT_BUDGET = 120.0
_MAX_ERROR_MESSAGE = 500

logger = logging.getLogger("nexusapi")

# Статусы которые retry'им. 429 — rate limit (даём время отпустить),
# 5xx — серверная нестабильность которая может пройти сама.
_RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})

# Генерации (/generate, /v1/images, /v1/videos) сервер привязывает к
# Idempotency-Key: повтор после 5xx или обрыва возвращает ту же задачу, а у
# /v1/images 504 повтор продолжает ждать её. Поэтому их повторяем как обычно.
#
# Чат к задаче не привязан: сервер хранит только успешный ответ, а 500 мог
# прийти после вызова модели — его не повторяем. 502/504 приходят от прокси,
# пока сервер ещё работает: повтор с тем же ключом получит 409 (SDK подождёт)
# или сохранённый ответ.
_CHAT_RETRY_STATUSES = frozenset({429, 502, 504})
# 503 у чата сервер отдаёт и после неудачного вызова поставщика модели (в т.ч.
# по таймауту): ответ не сохраняется, и повтор снова платно отправил бы запрос
# поставщику. Поэтому 503 у чата не повторяем.
#
# Замок Idempotency-Key на сервере живёт 900 с: после этого повтор чата мог бы
# запустить модель второй раз, пока первый запрос ещё идёт. Повторы и ожидание
# 409 для чата — только в первые 840 с вызова (с запасом до конца замка).
_CHAT_RETRY_WINDOW = 840.0

# У /v1/images 500 означает, что задача завершилась ошибкой: повтор с тем же
# ключом вернёт ту же упавшую задачу. Остальные 5xx повторяем.
_IMAGES_RETRY_STATUSES = frozenset({429, 502, 503, 504})

# SSE-стрим сервер не сохраняет вовсе: повторяем только ответы, пришедшие до
# начала генерации.
_SAFE_RETRY_STATUSES = frozenset({429, 503})

# Ошибки, при которых запрос гарантированно не ушёл на сервер. Только их
# повторяем для SSE-стрима: стрим нельзя переотправить с середины.
_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _get_version() -> str:
    """Версия пакета из installed metadata. Используется в User-Agent."""
    try:
        return version("nexusapi-sdk")
    except PackageNotFoundError:
        return "0.0.0+unknown"


VERSION = _get_version()
_USER_AGENT = f"nexusapi-python/{VERSION} python/{platform.python_version()}"


class NotGiven:
    """Значение «не передано» для with_options() (в отличие от None)."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "NOT_GIVEN"


NOT_GIVEN = NotGiven()
