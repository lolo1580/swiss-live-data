"""Cache : TTL, verrou de single-flight, compteur de génération."""

from __future__ import annotations

import pytest

from app.cache import MemoryCache


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def cache(clock: FakeClock) -> MemoryCache:
    return MemoryCache(clock=clock)


async def test_value_is_readable_before_expiry(cache: MemoryCache, clock: FakeClock) -> None:
    await cache.set_json("k", {"a": 1}, ttl_s=10)
    assert await cache.get_json("k") == {"a": 1}
    clock.advance(9)
    assert await cache.get_json("k") == {"a": 1}


async def test_value_disappears_after_expiry(cache: MemoryCache, clock: FakeClock) -> None:
    await cache.set_json("k", {"a": 1}, ttl_s=10)
    clock.advance(10)
    assert await cache.get_json("k") is None


async def test_ttl_is_mandatory(cache: MemoryCache) -> None:
    with pytest.raises(ValueError):
        await cache.set_json("k", {}, ttl_s=0)


async def test_lock_is_exclusive_until_released(cache: MemoryCache) -> None:
    assert await cache.lock("l", ttl_s=30) is True
    assert await cache.lock("l", ttl_s=30) is False
    await cache.unlock("l")
    assert await cache.lock("l", ttl_s=30) is True


async def test_lock_expires_on_its_own(cache: MemoryCache, clock: FakeClock) -> None:
    await cache.lock("l", ttl_s=30)
    clock.advance(31)
    assert await cache.lock("l", ttl_s=30) is True


async def test_generation_increments(cache: MemoryCache) -> None:
    assert await cache.incr("gen") == 1
    assert await cache.incr("gen") == 2
