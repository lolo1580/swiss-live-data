"""Cache : deux implémentations derrière une seule interface.

``MemoryCache`` sert les tests et le mode mono-processus ; ``RedisCache`` sert la
production et partage l'état entre ``api``, ``live_poller`` et les futurs
workers. Aucune clé n'est écrite sans TTL (règle d'exploitation du plan).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from redis.asyncio import Redis


class Cache(Protocol):
    """Contrat minimal utilisé par les feeds et l'API."""

    async def get_json(self, key: str) -> Any | None: ...

    async def set_json(self, key: str, value: Any, ttl_s: int) -> None: ...

    async def incr(self, key: str) -> int: ...

    async def lock(self, key: str, ttl_s: int) -> bool: ...

    async def unlock(self, key: str) -> None: ...

    async def close(self) -> None: ...


@dataclass
class _Entry:
    value: Any
    expires_at: float


class MemoryCache:
    """Cache en mémoire, à TTL, suffisant pour les tests et le développement local."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._data: dict[str, _Entry] = {}
        self._clock = clock

    def _expired(self, entry: _Entry) -> bool:
        return entry.expires_at <= self._clock()

    async def get_json(self, key: str) -> Any | None:
        entry = self._data.get(key)
        if entry is None or self._expired(entry):
            self._data.pop(key, None)
            return None
        return entry.value

    async def set_json(self, key: str, value: Any, ttl_s: int) -> None:
        if ttl_s <= 0:
            raise ValueError("TTL obligatoire et strictement positif")
        self._data[key] = _Entry(value=value, expires_at=self._clock() + ttl_s)

    async def incr(self, key: str) -> int:
        entry = self._data.get(key)
        current = 0 if entry is None or self._expired(entry) else int(entry.value)
        nxt = current + 1
        self._data[key] = _Entry(value=nxt, expires_at=float("inf"))
        return nxt

    async def lock(self, key: str, ttl_s: int) -> bool:
        entry = self._data.get(key)
        if entry is not None and not self._expired(entry):
            return False
        self._data[key] = _Entry(value=1, expires_at=self._clock() + ttl_s)
        return True

    async def unlock(self, key: str) -> None:
        self._data.pop(key, None)

    async def close(self) -> None:
        self._data.clear()


class RedisCache:
    """Cache Redis/Valkey partagé entre conteneurs."""

    def __init__(self, url: str) -> None:
        self._redis: Redis[str] = Redis.from_url(url, decode_responses=True)

    async def get_json(self, key: str) -> Any | None:
        raw = await self._redis.get(key)
        if raw is None:
            return None
        return json.loads(raw)

    async def set_json(self, key: str, value: Any, ttl_s: int) -> None:
        if ttl_s <= 0:
            raise ValueError("TTL obligatoire et strictement positif")
        await self._redis.set(key, json.dumps(value, ensure_ascii=False), ex=ttl_s)

    async def incr(self, key: str) -> int:
        return int(await self._redis.incr(key))

    async def lock(self, key: str, ttl_s: int) -> bool:
        acquired = await self._redis.set(key, "1", nx=True, ex=ttl_s)
        return bool(acquired)

    async def unlock(self, key: str) -> None:
        await self._redis.delete(key)

    async def close(self) -> None:
        await self._redis.close()


def data_key(feed_id: str) -> str:
    return f"sld:layer:{feed_id}:data"


def meta_key(feed_id: str) -> str:
    return f"sld:layer:{feed_id}:meta"


def generation_key(feed_id: str) -> str:
    return f"sld:layer:{feed_id}:gen"


def lock_key(feed_id: str) -> str:
    return f"sld:lock:fetch:{feed_id}"
