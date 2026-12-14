"""Routes HTTP : catalogue, couches, statut, flux SSE et santé."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app import service
from app.catalog import FeedSpec, all_feeds, get_feed
from app.sse import heartbeat

router = APIRouter(prefix="/api")
started_at = time.time()


def _cache(request: Request) -> Any:
    return request.app.state.cache


def _broker(request: Request) -> Any:
    return request.app.state.broker


def _layer_payload(state: service.LayerState | None, feed: FeedSpec) -> dict[str, Any]:
    meta = state.meta if state else {}
    return {
        "id": feed.id,
        "label": feed.label,
        "domain": feed.domain,
        "cadence": feed.cadence,
        "cadence_label": feed.unit_label,
        "interval_s": feed.interval_s,
        "ttl_s": feed.ttl_s,
        "attribution": feed.attribution,
        "requires_key": feed.requires_key,
        "state": {
            "has_data": state is not None,
            "stale": bool(meta.get("stale", False)),
            "error": meta.get("error"),
            "generation": meta.get("generation"),
            "source_updated_at": meta.get("source_updated_at"),
            "source_timestamp_available": meta.get("source_timestamp_available", False),
            "fetched_at": meta.get("fetched_at"),
            "feature_count": meta.get("feature_count"),
            "stats": meta.get("stats"),
        },
    }


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness : le processus répond."""
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    """Readiness : le cache répond et au moins une couche a des données."""
    try:
        await _cache(request).set_json("sld:probe", {"ok": True}, 5)
    except Exception as exc:
        return JSONResponse({"status": "degraded", "cache": str(exc)}, status_code=503)

    states = [await service.read_meta(_cache(request), feed) for feed in all_feeds()]
    with_data = [s for s in states if s.get("fetched_at")]
    if not with_data:
        return JSONResponse({"status": "warming", "layers_with_data": 0}, status_code=503)
    return JSONResponse({"status": "ready", "layers_with_data": len(with_data)})


@router.get("/layers")
async def list_layers(request: Request) -> dict[str, Any]:
    """Catalogue servi, avec l'état de chaque couche."""
    cache = _cache(request)
    layers = []
    for feed in all_feeds():
        state = await service.read_layer(cache, feed)
        layers.append(_layer_payload(state, feed))
    return {"count": len(layers), "layers": layers}


@router.get("/layers/{layer_id}/meta")
async def layer_meta(layer_id: str, request: Request) -> dict[str, Any]:
    feed = get_feed(layer_id)
    if feed is None:
        raise HTTPException(status_code=404, detail=f"couche inconnue : {layer_id}")
    state = await service.read_layer(_cache(request), feed)
    if state is None:
        raise HTTPException(status_code=503, detail="aucune collecte aboutie pour cette couche")
    return _layer_payload(state, feed)


@router.get("/layers/{layer_id}/geojson")
async def layer_geojson(layer_id: str, request: Request) -> JSONResponse:
    """FeatureCollection normalisée en WGS84, telle que la consomme MapLibre."""
    feed = get_feed(layer_id)
    if feed is None:
        raise HTTPException(status_code=404, detail=f"couche inconnue : {layer_id}")
    state = await service.read_layer(_cache(request), feed)
    if state is None:
        raise HTTPException(status_code=503, detail="aucune collecte aboutie pour cette couche")

    headers = {
        "Cache-Control": "no-cache",
        "X-Generation": str(state.meta.get("generation", "")),
        "X-Stale": "true" if state.meta.get("stale") else "false",
    }
    if state.meta.get("source_updated_at"):
        headers["X-Source-Updated-At"] = str(state.meta["source_updated_at"])
    return JSONResponse(state.collection, headers=headers)


@router.get("/status")
async def status(request: Request) -> dict[str, Any]:
    """Vue agrégée : domaines, fraîcheur, erreurs."""
    cache = _cache(request)
    domains: dict[str, list[dict[str, Any]]] = {}
    for feed in all_feeds():
        meta = await service.read_meta(cache, feed)
        domains.setdefault(feed.domain, []).append(
            {
                "id": feed.id,
                "cadence": feed.cadence,
                "stale": bool(meta.get("stale", False)),
                "error": meta.get("error"),
                "source_updated_at": meta.get("source_updated_at"),
                "source_timestamp_available": meta.get("source_timestamp_available", False),
                "fetched_at": meta.get("fetched_at"),
            }
        )
    return {
        "uptime_s": round(time.time() - started_at),
        "feeds": len(all_feeds()),
        "domains": domains,
    }


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    """Flux SSE : métadonnées seulement, le payload s'obtient par HTTP."""
    broker = _broker(request)

    async def generator() -> AsyncIterator[str]:
        iterator = broker.subscribe()
        try:
            yield "retry: 5000\n\n"
            while True:
                if await request.is_disconnected():
                    return
                try:
                    message = await asyncio.wait_for(anext(iterator), timeout=15)
                except TimeoutError:
                    yield heartbeat()
                    continue
                except StopAsyncIteration:
                    return
                yield message
        finally:
            await iterator.aclose()

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
