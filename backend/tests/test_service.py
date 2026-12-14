"""Cycle de collecte : écriture, publication, et dégradation propre en cas d'échec."""

from __future__ import annotations

from typing import Any

import pytest

from app import service
from app.cache import MemoryCache, data_key, generation_key, meta_key
from app.catalog import FeedSpec, get_feed
from app.feeds.geojson_live import geojson_url
from app.sse import Event, MemoryBroker
from app.upstream import UpstreamForbidden


class StubUpstream:
    """Remplace ``Upstream`` : renvoie des fixtures, ou lève une erreur choisie."""

    def __init__(self, payloads: dict[str, Any], error: Exception | None = None) -> None:
        self.payloads = payloads
        self.error = error
        self.calls: list[str] = []

    async def get_json(self, url: str) -> Any:
        self.calls.append(url)
        if self.error is not None:
            raise self.error
        return self.payloads[url]


@pytest.fixture
def meteo_feed() -> FeedSpec:
    feed = get_feed("meteo.stations")
    assert feed is not None
    return feed


@pytest.fixture
def broker() -> MemoryBroker:
    return MemoryBroker()


def test_geojson_url_follows_the_data_geo_admin_layout() -> None:
    layer = "ch.meteoschweiz.messwerte-lufttemperatur-10min"
    assert geojson_url(layer) == f"https://data.geo.admin.ch/{layer}/{layer}_fr.json"
    assert "/data/" in geojson_url("ch.bfe.ladestellen-elektromobilitaet")


async def test_refresh_writes_data_meta_and_generation(
    meteo_feed: FeedSpec,
    meteo_temp: dict[str, Any],
    meteo_wind: dict[str, Any],
    broker: MemoryBroker,
) -> None:
    cache = MemoryCache()
    payloads = {
        geojson_url(layer): (meteo_temp if "lufttemperatur" in layer else meteo_wind)
        for layer in meteo_feed.upstream
    }
    upstream = StubUpstream(payloads)

    meta = await service.refresh_feed(cache, broker, upstream, meteo_feed)  # type: ignore[arg-type]

    assert meta is not None
    assert meta["generation"] == 1
    assert meta["stale"] is False
    assert meta["feature_count"] == 2  # Arosa + Mühleberg, Matro écartée
    assert meta["stats"]["sentinel_dropped"] == 1
    assert await cache.get_json(data_key(meteo_feed.id)) is not None
    assert await cache.get_json(generation_key(meteo_feed.id)) == 1
    assert (await cache.get_json(meta_key(meteo_feed.id)))["feed_id"] == meteo_feed.id


async def test_refresh_publishes_metadata_only(
    meteo_feed: FeedSpec,
    meteo_temp: dict[str, Any],
    meteo_wind: dict[str, Any],
    broker: MemoryBroker,
) -> None:
    cache = MemoryCache()
    payloads = {
        geojson_url(layer): (meteo_temp if "lufttemperatur" in layer else meteo_wind)
        for layer in meteo_feed.upstream
    }

    subscription = broker.subscribe()
    await service.refresh_feed(cache, broker, StubUpstream(payloads), meteo_feed)  # type: ignore[arg-type]
    message = await anext(subscription)

    assert "event: update" in message
    assert "payload_ref" in message
    assert "FeatureCollection" not in message  # pas de payload dans le SSE
    await subscription.aclose()


async def test_failure_keeps_previous_data_and_marks_stale(
    meteo_feed: FeedSpec,
    meteo_temp: dict[str, Any],
    broker: MemoryBroker,
) -> None:
    cache = MemoryCache()
    payloads = {geojson_url(layer): meteo_temp for layer in meteo_feed.upstream}
    await service.refresh_feed(cache, broker, StubUpstream(payloads), meteo_feed)  # type: ignore[arg-type]
    before = await cache.get_json(data_key(meteo_feed.id))

    failing = StubUpstream({}, error=UpstreamForbidden("403"))
    meta = await service.refresh_feed(cache, broker, failing, meteo_feed)  # type: ignore[arg-type]

    assert meta is None
    after = await cache.get_json(data_key(meteo_feed.id))
    assert after == before, "la dernière donnée valide doit survivre à l'échec"
    stored = await cache.get_json(meta_key(meteo_feed.id))
    assert stored["stale"] is True
    assert stored["error"].startswith("forbidden")


async def test_failure_publishes_a_status_event(
    meteo_feed: FeedSpec, meteo_temp: dict[str, Any], broker: MemoryBroker
) -> None:
    cache = MemoryCache()
    payloads = {geojson_url(layer): meteo_temp for layer in meteo_feed.upstream}
    await service.refresh_feed(cache, broker, StubUpstream(payloads), meteo_feed)  # type: ignore[arg-type]

    subscription = broker.subscribe()
    await service.refresh_feed(
        cache,
        broker,
        StubUpstream({}, error=UpstreamForbidden("403")),
        meteo_feed,  # type: ignore[arg-type]
    )
    message = await anext(subscription)

    assert "event: status" in message
    assert "warn" in message
    await subscription.aclose()


async def test_read_layer_returns_none_without_data(meteo_feed: FeedSpec) -> None:
    assert await service.read_layer(MemoryCache(), meteo_feed) is None


def test_event_serialisation_contains_no_payload() -> None:
    frame = Event(layer_id="meteo.stations", generation=7, data={"feature_count": 2}).to_sse()
    assert frame.startswith("id: 7\nevent: update\n")
    assert frame.endswith("\n\n")
