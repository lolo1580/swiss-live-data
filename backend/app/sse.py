"""Bus d'événements pour Server-Sent Events.

Le SSE ne transporte **pas** les données : une collection pèse jusqu'à plusieurs
centaines de Ko. Il porte des métadonnées (génération, horodatage, état), et le
client va chercher le payload par HTTP. Le broker est un ``Protocol`` pour que
les tests n'aient pas besoin de Redis.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from redis.asyncio import Redis

CHANNEL = "sld:events"


@dataclass(frozen=True, slots=True)
class Event:
    """Événement publié vers les clients."""

    layer_id: str
    generation: int
    kind: str = "update"  # hello | snapshot | update | status | heartbeat
    severity: str = "info"  # info | warn | error
    data: dict[str, Any] = field(default_factory=dict)

    def to_sse(self) -> str:
        payload = {
            "layer_id": self.layer_id,
            "generation": self.generation,
            "kind": self.kind,
            "severity": self.severity,
            **self.data,
        }
        return (
            f"id: {self.generation}\n"
            f"event: {self.kind}\n"
            f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        )


class Broker(Protocol):
    """Publication et abonnement, indépendamment du transport."""

    async def publish(self, event: Event) -> None: ...

    def subscribe(self) -> AsyncIterator[str]: ...

    async def close(self) -> None: ...


class MemoryBroker:
    """Broker en mémoire (tests, mono-processus)."""

    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue[str]] = []

    async def publish(self, event: Event) -> None:
        message = event.to_sse()
        for queue in list(self._subscribers):
            queue.put_nowait(message)

    def subscribe(self) -> AsyncIterator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue()
        self._subscribers.append(queue)
        return self._drain(queue)

    async def _drain(self, queue: asyncio.Queue[str]) -> AsyncIterator[str]:
        try:
            while True:
                yield await queue.get()
        finally:
            if queue in self._subscribers:
                self._subscribers.remove(queue)

    async def close(self) -> None:
        for queue in list(self._subscribers):
            self._subscribers.remove(queue)


class RedisBroker:
    """Broker Redis Pub/Sub : l'API relaie, les workers publient."""

    def __init__(self, url: str) -> None:
        self._redis: Redis[str] = Redis.from_url(url, decode_responses=True)

    async def publish(self, event: Event) -> None:
        await self._redis.publish(CHANNEL, event.to_sse())

    def subscribe(self) -> AsyncIterator[str]:
        return self._drain()

    async def _drain(self) -> AsyncIterator[str]:
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(CHANNEL)
        try:
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message is None:
                    continue
                data = message.get("data")
                if isinstance(data, str) and data:
                    yield data
        finally:
            await pubsub.close()

    async def close(self) -> None:
        await self._redis.close()


def heartbeat() -> str:
    """Commentaire SSE : maintient la connexion ouverte sans événement client."""
    return ": heartbeat\n\n"
