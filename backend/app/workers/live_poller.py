"""Worker de collecte : un ordonnanceur par feed, dérivé de sa cadence.

Au démarrage, tous les feeds sont considérés échus (démarrage à froid utilisable
en quelques secondes). Ensuite chaque feed repart à ``interval_s``. Un verrou
Redis empêche deux instances de collecter le même feed simultanément.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import time

from app.cache import Cache, RedisCache, lock_key
from app.catalog import FeedSpec, all_feeds
from app.config import get_settings
from app.service import refresh_feed
from app.sse import Broker, RedisBroker
from app.upstream import Upstream

logger = logging.getLogger(__name__)

TICK_S = 5.0
LOCK_TTL_S = 60


async def _run_feed(
    cache: Cache,
    broker: Broker,
    upstream: Upstream,
    feed: FeedSpec,
    sentinel_abs: float,
) -> bool:
    key = lock_key(feed.id)
    if not await cache.lock(key, LOCK_TTL_S):
        logger.info("feed déjà en cours feed=%s", feed.id)
        return False
    try:
        await refresh_feed(cache, broker, upstream, feed, sentinel_abs=sentinel_abs)
        return True
    finally:
        await cache.unlock(key)


async def run_due_feeds(
    cache: Cache,
    broker: Broker,
    upstream: Upstream,
    sentinel_abs: float,
    last_run: dict[str, float],
    *,
    now: float | None = None,
    force: bool = False,
) -> list[str]:
    """Collecte les feeds échus. Retourne les identifiants traités."""
    current = time.monotonic() if now is None else now
    done: list[str] = []
    for feed in all_feeds():
        previous = last_run.get(feed.id)
        if not force and previous is not None and current - previous < feed.interval_s:
            continue
        last_run[feed.id] = current
        if await _run_feed(cache, broker, upstream, feed, sentinel_abs):
            done.append(feed.id)
    return done


async def main(once: bool = False) -> int:
    """Boucle principale. ``once=True`` collecte tout une fois puis sort."""
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-5s %(name)s %(message)s",
    )

    cache: Cache = RedisCache(settings.redis_url)
    broker: Broker = RedisBroker(settings.redis_url)
    upstream = Upstream(settings.user_agent)
    last_run: dict[str, float] = {}

    stopping = asyncio.Event()

    def _stop(*_: object) -> None:
        stopping.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _stop)

    try:
        if once:
            done = await run_due_feeds(
                cache, broker, upstream, settings.sentinel_abs, last_run, force=True
            )
            logger.info("collecte unique terminée feeds=%s", ",".join(done))
            return 0 if done else 1

        logger.info("worker démarré feeds=%d", len(all_feeds()))
        while not stopping.is_set():
            await run_due_feeds(cache, broker, upstream, settings.sentinel_abs, last_run)
            try:
                await asyncio.wait_for(stopping.wait(), timeout=TICK_S)
            except TimeoutError:
                continue
        logger.info("worker arrêté proprement")
        return 0
    finally:
        await upstream.close()
        await broker.close()
        await cache.close()


def cli() -> None:
    """Entrée ``python -m app.workers.live_poller [--once]``."""
    import sys

    raise SystemExit(asyncio.run(main(once="--once" in sys.argv)))


if __name__ == "__main__":
    cli()
