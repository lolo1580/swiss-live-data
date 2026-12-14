"""Reprojection EPSG:2056 (LV95) → EPSG:4326 (WGS84).

geo.admin.ch sert les couches ``geojson`` en coordonnées LV95. MapLibre ne sait
afficher que du WGS84 / Web Mercator : la conversion est donc obligatoire côté
backend, et c'est la raison d'être de ``pyproj`` dans ce service.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from pyproj import Transformer

type LonLat = tuple[float, float]
type Feature = dict[str, Any]


@lru_cache(maxsize=1)
def _transformer() -> Transformer:
    # always_xy : on impose l'ordre (est, nord) → (lon, lat), sinon pyproj suit
    # l'ordre des axes déclaré par l'EPSG et lat/lon sortent inversés.
    return Transformer.from_crs("EPSG:2056", "EPSG:4326", always_xy=True)


def to_wgs84(easting: float, northing: float) -> LonLat:
    """Convertit un point LV95 en longitude/latitude WGS84."""
    lon, lat = _transformer().transform(easting, northing)
    return float(lon), float(lat)


def _reproject_geometry(geom: dict[str, Any]) -> dict[str, Any]:
    kind = geom.get("type")
    if kind == "Point":
        x, y = geom["coordinates"]
        lon, lat = to_wgs84(x, y)
        return {"type": "Point", "coordinates": [lon, lat]}
    if kind in ("MultiPoint", "LineString"):
        return {"type": kind, "coordinates": [[*to_wgs84(x, y)] for x, y in geom["coordinates"]]}
    if kind in ("MultiLineString", "Polygon"):
        return {
            "type": kind,
            "coordinates": [[[*to_wgs84(x, y)] for x, y in ring] for ring in geom["coordinates"]],
        }
    if kind == "MultiPolygon":
        return {
            "type": kind,
            "coordinates": [
                [[[*to_wgs84(x, y)] for x, y in ring] for ring in polygon]
                for polygon in geom["coordinates"]
            ],
        }
    raise ValueError(f"géométrie non gérée : {kind!r}")


def reproject_collection(collection: dict[str, Any]) -> dict[str, Any]:
    """Reprojette une FeatureCollection complète, sans muter l'entrée."""
    features: list[Feature] = []
    for feature in collection.get("features", []):
        geometry = feature.get("geometry")
        if geometry is None:
            continue
        features.append(
            {
                "type": "Feature",
                "id": feature.get("id"),
                "geometry": _reproject_geometry(geometry),
                "properties": dict(feature.get("properties") or {}),
            }
        )
    return {"type": "FeatureCollection", "features": features}


def bbox_of(collection: dict[str, Any]) -> list[float] | None:
    """Boîte englobante [lon_min, lat_min, lon_max, lat_max], ou None si vide."""
    xs: list[float] = []
    ys: list[float] = []
    for feature in collection.get("features", []):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Point":
            continue
        lon, lat = geometry["coordinates"]
        xs.append(lon)
        ys.append(lat)
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]
