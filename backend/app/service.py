"""Cycle de collecte : télécharger, normaliser, cacher, publier un événement.

Ce module est le seul à connaître à la fois le cache, le broker et les feeds.
L'API et le worker l'appellent, ce qui garde ``feeds`` sans dépendance à Redis.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.cache import (
    Cache,
    data_key,
    generation_key,
    meta_key,
)
from app.catalog import FeedSpec
from app.feeds.base import Collection, Snapshot, feature_count
from app.feeds.geojson_live import fetch_feed
from app.sse import Broker, Event
from app.upstream import Upstream, UpstreamForbidden, UpstreamUnavailable

logger = logging.getLogger(__name__)


def utc_now() -> str:
    """Horodatage ISO 8601 UTC, seconde près, suffixé ``Z``."""
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(slots=True)
class LayerState:
    """Vue combinée d'une couche pour l'API."""

    feed: FeedSpec
    collection: Collection
    meta: dict[str, Any]


async def read_layer(cache: Cache, feed: FeedSpec) -> LayerState | None:
    """Lit une couche en cache ; ``None`` si aucun cycle n'a encore abouti."""
    collection = await cache.get_json(data_key(feed.id))
    meta = await cache.get_json(meta_key(feed.id))
    if not isinstance(collection, dict):
        return None
    return LayerState(
        feed=feed,
        collection=collection,
        meta=meta if isinstance(meta, dict) else {},
    )


async def read_meta(cache: Cache, feed: FeedSpec) -> dict[str, Any]:
    """Métadonnées seules, sans charger le payload."""
    meta = await cache.get_json(meta_key(feed.id))
    return meta if isinstance(meta, dict) else {}


async def store_snapshot(cache: Cache, feed: FeedSpec, snapshot: Snapshot) -> int:
    """Écrit données + métadonnées et retourne la nouvelle génération."""
    generation = await cache.incr(generation_key(feed.id))
    await cache.set_json(data_key(feed.id), snapshot.collection, feed.ttl_s)

    for name, collection in snapshot.extra.items():
        await cache.set_json(f"{feed.id}:{name}", collection, feed.ttl_s)

    meta: dict[str, Any] = {
        "feed_id": feed.id,
        "generation": generation,
        "domain": feed.domain,
        "cadence": feed.cadence,
        "attribution": feed.attribution,
        "source_updated_at": snapshot.source_updated_at,
        # Certaines sources ne publient aucun horodatage (bornes OFEN) : on le dit
        # plutôt que de laisser un null ambigu.
        "source_timestamp_available": snapshot.source_updated_at is not None,
        "fetched_at": utc_now(),
        "feature_count": feature_count(snapshot.collection),
        "stale": False,
        "error": None,
        "stats": snapshot.stats,
    }
    await cache.set_json(meta_key(feed.id), meta, feed.ttl_s)
    return generation


async def publish_update(broker: Broker, feed: FeedSpec, meta: dict[str, Any]) -> None:
    """Émet un événement ``update`` portant uniquement des métadonnées."""
    await broker.publish(
        Event(
            layer_id=feed.id,
            generation=int(meta.get("generation") or 0),
            kind="update",
            data={
                "domain": feed.domain,
                "cadence": feed.cadence,
                "source_updated_at": meta.get("source_updated_at"),
                "fetched_at": meta.get("fetched_at"),
                "feature_count": meta.get("feature_count"),
                "stale": bool(meta.get("stale")),
                "payload_ref": f"/api/layers/{feed.id}/geojson",
            },
        )
    )


async def mark_failure(cache: Cache, broker: Broker, feed: FeedSpec, error: str) -> None:
    """Conserve la dernière donnée valide et signale l'échec.

    C'est la règle « aucune donnée fictive » : on ne remplace jamais un jeu par
    des zéros, on le marque ``stale`` et on expose la raison.
    """
    meta = await read_meta(cache, feed)
    generation = int(meta.get("generation") or 0)
    meta = {
        **meta,
        "feed_id": feed.id,
        "domain": feed.domain,
        "cadence": feed.cadence,
        "attribution": feed.attribution,
        "stale": True,
        "error": error,
        "checked_at": utc_now(),
    }
    await cache.set_json(meta_key(feed.id), meta, feed.ttl_s)
    await broker.publish(
        Event(
            layer_id=feed.id,
            generation=generation,
            kind="status",
            severity="warn",
            data={"error": error, "stale": True},
        )
    )
    logger.warning("feed en échec feed=%s error=%s", feed.id, error)


async def refresh_feed(
    cache: Cache,
    broker: Broker,
    upstream: Upstream,
    feed: FeedSpec,
    sentinel_abs: float = 9999.0,
) -> dict[str, Any] | None:
    """Collecte un feed. Retourne les métadonnées, ou ``None`` en cas d'échec."""
    try:
        snapshot = await fetch_feed(upstream, feed, sentinel_abs=sentinel_abs)
    except UpstreamForbidden as exc:
        await mark_failure(cache, broker, feed, f"forbidden: {exc}")
        return None
    except UpstreamUnavailable as exc:
        await mark_failure(cache, broker, feed, f"upstream: {exc}")
        return None
    except Exception as exc:
        await mark_failure(cache, broker, feed, f"unexpected: {exc}")
        return None

    await store_snapshot(cache, feed, snapshot)
    meta = await read_meta(cache, feed)
    await publish_update(broker, feed, meta)
    logger.info(
        "feed collecté feed=%s features=%s source_ts=%s",
        feed.id,
        meta.get("feature_count"),
        meta.get("source_updated_at"),
    )
    return meta
