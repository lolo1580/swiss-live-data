"""Feeds servis en GeoJSON live par data.geo.admin.ch.

Deux familles, une même mécanique :

* ``meteo_merge`` : cinq couches MétéoSuisse (une par paramètre) fusionnées en
  une station unique, après reprojection EPSG:2056 → 4326 ;
* ``charging`` : un fichier unique (25 Mo, rafraîchi toutes les 30 s) dont on
  tire deux projections — identité (cache 24 h) et disponibilité (cache 2 min).
"""

from __future__ import annotations

from typing import Any

from app import geo
from app.catalog import FeedSpec
from app.feeds.base import Collection, Snapshot, feature_count
from app.normalize import merge_meteo, split_charging
from app.upstream import Upstream

GEOJSON_BASE = "https://data.geo.admin.ch"

#: Le fichier des bornes n'est pas au même chemin que les couches standard.
CHARGING_LAYER = "ch.bfe.ladestellen-elektromobilitaet"
CHARGING_URL = f"{GEOJSON_BASE}/{CHARGING_LAYER}/data/{CHARGING_LAYER}_fr.json"


def geojson_url(layer_id: str) -> str:
    """URL du GeoJSON d'une couche ``type: geojson`` de geo.admin.ch."""
    if layer_id == CHARGING_LAYER:
        return CHARGING_URL
    return f"{GEOJSON_BASE}/{layer_id}/{layer_id}_fr.json"


async def _fetch_collection(upstream: Upstream, layer_id: str) -> Collection:
    payload = await upstream.get_json(geojson_url(layer_id))
    if not isinstance(payload, dict):
        raise ValueError(f"réponse inattendue pour {layer_id}")
    return payload


async def fetch_meteo(upstream: Upstream, feed: FeedSpec, sentinel_abs: float = 9999.0) -> Snapshot:
    """Télécharge les cinq couches, reprojette et fusionne par station."""
    raw: dict[str, Collection] = {}
    for layer_id in feed.upstream:
        collection = await _fetch_collection(upstream, layer_id)
        raw[layer_id] = geo.reproject_collection(collection)

    merged, stats, reference = merge_meteo(raw, sentinel_abs=sentinel_abs)
    return Snapshot(
        feed_id=feed.id,
        collection=merged,
        source_updated_at=reference,
        stats={
            **stats.as_dict(),
            "features": feature_count(merged),
            "upstream_layers": len(raw),
            "sentinels_abs": sentinel_abs,
        },
    )


async def fetch_charging(upstream: Upstream, feed: FeedSpec) -> Snapshot:
    """Télécharge une fois, produit statut (2 min) et identité (24 h)."""
    raw = await _fetch_collection(upstream, feed.upstream[0])
    result = split_charging(raw)
    return Snapshot(
        feed_id=feed.id,
        collection=result.status,
        source_updated_at=result.source_updated_at,
        stats={
            "features": feature_count(result.status),
            "by_status": result.by_status,
            "power_known": result.power_known,
            "power_unknown": result.power_unknown,
        },
        extra={"static": result.static},
    )


async def fetch_feed(upstream: Upstream, feed: FeedSpec, sentinel_abs: float = 9999.0) -> Snapshot:
    """Aiguillage par ``kind``, sans que l'appelant connaisse les détails."""
    if feed.kind == "meteo_merge":
        return await fetch_meteo(upstream, feed, sentinel_abs=sentinel_abs)
    if feed.kind == "charging":
        return await fetch_charging(upstream, feed)
    raise ValueError(f"kind de feed non géré : {feed.kind!r}")


def empty_collection() -> dict[str, Any]:
    """Collection vide, utilisée quand aucune donnée n'a encore été collectée."""
    return {"type": "FeatureCollection", "features": []}
