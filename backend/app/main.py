"""Point d'entrée FastAPI : câblage du cache, du broker et des routes."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.index import router as index_router
from app.api.routes import router
from app.cache import Cache, MemoryCache, RedisCache
from app.config import Settings, get_settings
from app.sse import Broker, MemoryBroker, RedisBroker


def configure_logging(level: str) -> None:
    """Journalisation structurée minimale, sans dépendance supplémentaire."""
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-5s %(name)s %(message)s",
    )


def build_app(settings: Settings | None = None, *, memory: bool = False) -> FastAPI:
    """Construit l'application. ``memory=True`` force cache et broker locaux."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if memory:
            cache_local: Cache = MemoryCache()
            broker_local: Broker = MemoryBroker()
        else:
            cache_local = RedisCache(cfg.redis_url)
            broker_local = RedisBroker(cfg.redis_url)
        app.state.cache = cache_local
        app.state.broker = broker_local
        app.state.settings = cfg
        try:
            yield
        finally:
            await broker_local.close()
            await cache_local.close()

    app = FastAPI(
        title="Swiss Live Data",
        version="0.1.0",
        description="Agrégateur de données publiques suisses — API",
        lifespan=lifespan,
    )
    app.include_router(index_router)
    app.include_router(router)
    return app


app = build_app()
