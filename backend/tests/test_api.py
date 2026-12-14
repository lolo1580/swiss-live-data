"""API : catalogue, couche GeoJSON, statut et cas d'erreur.

Le cache est en mémoire (``build_app(memory=True)``) : aucun Redis n'est requis.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.cache import data_key, generation_key, meta_key
from app.main import build_app


@pytest.fixture
def client() -> TestClient:
    with TestClient(build_app(memory=True)) as test_client:
        yield test_client


def _seed(client: TestClient, feed_id: str, collection: dict[str, Any]) -> None:
    """Injecte un état de couche comme l'aurait fait le worker."""
    cache = client.app.state.cache

    async def seed() -> None:
        await cache.set_json(data_key(feed_id), collection, 600)
        await cache.set_json(
            meta_key(feed_id),
            {
                "feed_id": feed_id,
                "generation": 3,
                "source_updated_at": "2026-12-14T14:00:00Z",
                "fetched_at": "2026-12-14T14:01:00Z",
                "feature_count": len(collection["features"]),
                "stale": False,
                "stats": {},
            },
            600,
        )
        await cache.incr(generation_key(feed_id))

    client.portal.call(seed)


def test_home_page_renders_the_layer_table(client: TestClient) -> None:
    """La page d'accueil est la seule vue HTML : elle doit lister les couches."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "meteo.stations" in response.text
    assert "mobilite.charging" in response.text
    assert "/docs" in response.text


def test_home_page_hides_mockup_link_when_not_configured(client: TestClient) -> None:
    """Aucune URL de maquette en dur : le lien n'apparaît que si configuré."""
    assert "Maquette" not in client.get("/").text


def test_health_answers_without_cache(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_catalog_lists_every_feed_with_its_state(client: TestClient) -> None:
    payload = client.get("/api/layers").json()
    assert payload["count"] == 2
    ids = {layer["id"] for layer in payload["layers"]}
    assert ids == {"meteo.stations", "mobilite.charging"}

    meteo = next(layer for layer in payload["layers"] if layer["id"] == "meteo.stations")
    assert meteo["cadence"] == "live"
    assert meteo["cadence_label"] == "300 s"
    assert meteo["state"]["has_data"] is False
    assert meteo["attribution"] == "MétéoSuisse"


def test_unknown_layer_is_404(client: TestClient) -> None:
    assert client.get("/api/layers/nope/geojson").status_code == 404
    assert client.get("/api/layers/nope/meta").status_code == 404


def test_layer_without_data_answers_503_not_empty(client: TestClient) -> None:
    response = client.get("/api/layers/meteo.stations/geojson")
    assert response.status_code == 503
    assert "collecte" in response.json()["detail"]


def test_geojson_is_served_with_freshness_headers(client: TestClient) -> None:
    collection = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": "meteo:arosa",
                "geometry": {"type": "Point", "coordinates": [9.679014, 46.792661]},
                "properties": {"label": "Arosa"},
            }
        ],
    }
    _seed(client, "meteo.stations", collection)

    response = client.get("/api/layers/meteo.stations/geojson")

    assert response.status_code == 200
    assert response.headers["X-Source-Updated-At"] == "2026-12-14T14:00:00Z"
    assert response.headers["X-Stale"] == "false"
    assert response.json()["features"][0]["geometry"]["type"] == "Point"


def test_status_groups_feeds_by_domain(client: TestClient) -> None:
    payload = client.get("/api/status").json()
    assert payload["feeds"] == 2
    assert set(payload["domains"]) == {"meteo", "mobilite"}


def test_ready_is_503_while_nothing_has_been_collected(client: TestClient) -> None:
    assert client.get("/api/ready").status_code == 503


def test_stream_opens_with_retry_hint(client: TestClient) -> None:
    with client.stream("GET", "/api/stream") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        first = next(response.iter_lines())
        assert first.startswith("retry:")
