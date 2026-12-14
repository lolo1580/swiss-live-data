"""Reprojection LV95 → WGS84 : la seule conversion dont tout le reste dépend."""

from __future__ import annotations

import pytest

from app import geo


def test_arosa_conversion_matches_official_stac_coordinates() -> None:
    """Les coordonnées STAC publiées par MétéoSuisse servent de vérité terrain."""
    lon, lat = geo.to_wgs84(2771032.3, 1184823.0)
    assert lon == pytest.approx(9.679014, abs=1e-4)
    assert lat == pytest.approx(46.792661, abs=1e-4)


def test_reproject_collection_keeps_properties_and_drops_null_geometry() -> None:
    collection = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [2771032.3, 1184823.0]},
                "properties": {"station_name": "Arosa"},
            },
            {"type": "Feature", "geometry": None, "properties": {"station_name": "Sans géo"}},
        ],
    }

    result = geo.reproject_collection(collection)

    assert len(result["features"]) == 1
    lon, lat = result["features"][0]["geometry"]["coordinates"]
    assert (lon, lat) == pytest.approx((9.679014, 46.792661), abs=1e-4)
    assert result["features"][0]["properties"]["station_name"] == "Arosa"


def test_bbox_of_points() -> None:
    collection = {
        "type": "FeatureCollection",
        "features": [
            {"geometry": {"type": "Point", "coordinates": [9.0, 46.0]}, "properties": {}},
            {"geometry": {"type": "Point", "coordinates": [7.0, 47.0]}, "properties": {}},
        ],
    }
    assert geo.bbox_of(collection) == [7.0, 46.0, 9.0, 47.0]
    assert geo.bbox_of({"type": "FeatureCollection", "features": []}) is None
