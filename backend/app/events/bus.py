from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)

EventHandler = Callable[[dict[str, Any]], Awaitable[None]]


class EventBus:
    """Small in-process pub/sub bus used by the WebSocket layer and tests."""

    def __init__(self) -> None:
        self._subscribers: set[EventHandler] = set()
        self._lock = asyncio.Lock()

    def subscribe(self, handler: EventHandler) -> None:
        self._subscribers.add(handler)

    def unsubscribe(self, handler: EventHandler) -> None:
        self._subscribers.discard(handler)

    async def publish(self, event: dict[str, Any]) -> None:
        event.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
        async with self._lock:
            subscribers = list(self._subscribers)
        for handler in subscribers:
            try:
                await handler(event)
            except Exception:  # pragma: no cover - a broken listener must not stop agents
                logger.exception("Event subscriber failed")


bus = EventBus()


async def join(coro: Awaitable[Any]) -> None:  # tiny helper for fire-and-forget in sync contexts
    await coro


def event(
    type_: str,
    *,
    employee_id: str | None = None,
    task_id: str | None = None,
    message: str = "",
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "type": type_,
        "employee_id": employee_id,
        "task_id": task_id,
        "message": message,
        "data": data or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
