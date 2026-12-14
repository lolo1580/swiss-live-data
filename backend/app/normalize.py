"""Normalisation des sources upstream vers le contrat servi au frontend.

Le contrat est unique, quelle que soit l'origine :

    id, label, domain, value, unit, source_updated_at, details[], measures{}

Deux règles de qualité y sont appliquées, et testées :

* les valeurs sentinelles (MétéoSuisse publie ``99999`` pour une mesure
  manquante) sont écartées et comptées, jamais converties en 0 ;
* une borne sans puissance exploitable reste servie avec ``power_kw = None``,
  elle n'est pas exclue des comptages ni traitée comme 0 kW.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, TypeGuard

type Feature = dict[str, Any]
type Collection = dict[str, Any]

POWER_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*kW")

#: Paramètre servi → (clé interne, unité, libellé).
METEO_MEASURES: dict[str, tuple[str, str, str]] = {
    "ch.meteoschweiz.messwerte-lufttemperatur-10min": ("temp", "°C", "Température 2 m"),
    "ch.meteoschweiz.messwerte-windgeschwindigkeit-kmh-10min": ("wind", "km/h", "Vent"),
    "ch.meteoschweiz.messwerte-wind-boeenspitze-kmh-10min": ("gust", "km/h", "Rafales"),
    "ch.meteoschweiz.messwerte-luftdruck-qnh-10min": ("qnh", "hPa", "Pression QNH"),
    "ch.meteoschweiz.messwerte-niederschlag-10min": ("rain", "mm", "Précipitations"),
}

CHARGING_STATUS_FR: dict[str, str] = {
    "Available": "Disponible",
    "Occupied": "Occupée",
    "Unknown": "Inconnu",
    "OutOfService": "Hors service",
}


def slugify(name: str) -> str:
    """Identifiant stable, sans accents ni ponctuation, pour un nom de station."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")


def is_measure(value: object, sentinel_abs: float) -> TypeGuard[float]:
    """Vrai si la valeur est une mesure exploitable (ni None, ni sentinelle)."""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return False
    return abs(float(value)) < sentinel_abs


@dataclass(slots=True)
class NormalizeStats:
    """Compteurs exposés dans ``meta`` pour que la perte de données soit visible."""

    source_features: int = 0
    valid: int = 0
    sentinel_dropped: int = 0
    missing: int = 0
    per_measure: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, int | dict[str, int]]:
        return {
            "source_features": self.source_features,
            "valid": self.valid,
            "sentinel_dropped": self.sentinel_dropped,
            "missing": self.missing,
            "per_measure": dict(self.per_measure),
        }


def merge_meteo(
    collections: dict[str, Collection],
    sentinel_abs: float = 9999.0,
) -> tuple[Collection, NormalizeStats, str | None]:
    """Fusionne les couches MétéoSuisse en une collection de stations.

    Les géométries sont déjà reprojetées par l'appelant (``geo.reproject_collection``).
    Retourne la collection, les compteurs, et l'horodatage de référence le plus
    récent rencontré (ISO 8601 UTC).
    """
    stations: dict[str, Feature] = {}
    stats = NormalizeStats()

    for layer_id, collection in collections.items():
        measure = METEO_MEASURES.get(layer_id)
        if measure is None:
            continue
        key, unit, _label = measure
        kept = 0
        for feature in collection.get("features", []):
            props = feature.get("properties") or {}
            stats.source_features += 1
            raw = props.get("value")
            name = props.get("station_name")
            if not isinstance(name, str) or not name:
                stats.missing += 1
                continue
            if not is_measure(raw, sentinel_abs):
                if raw is None:
                    stats.missing += 1
                else:
                    stats.sentinel_dropped += 1
                continue

            if feature.get("geometry") is None:
                stats.missing += 1
                continue

            station = stations.setdefault(
                name,
                {
                    "type": "Feature",
                    "id": f"meteo:{slugify(name)}",
                    "geometry": feature.get("geometry"),
                    "properties": {
                        "id": f"meteo:{slugify(name)}",
                        "label": name,
                        "domain": "meteo",
                        "value": None,
                        "unit": None,
                        "source_updated_at": None,
                        "details": [],
                        "measures": {},
                    },
                },
            )
            value = float(raw)
            station["properties"]["measures"][key] = {
                "value": value,
                "unit": unit,
                "ts": props.get("reference_ts"),
            }
            station["properties"]["details"].append(
                {"key": _label, "label": _label, "value": f"{value:g} {unit}"}
            )
            kept += 1
            stats.valid += 1

        stats.per_measure[key] = kept

    reference: str | None = None
    for station in stations.values():
        props = station["properties"]
        measures: dict[str, dict[str, Any]] = props["measures"]
        if not measures:
            continue
        # La température est la mesure principale **quand elle existe**. Un
        # pluviomètre seul n'a pas de température : on ne substitue pas la pluie
        # à sa place, sinon la station serait colorée par une échelle en °C.
        primary = measures.get("temp")
        props["value"] = primary["value"] if primary else None
        props["unit"] = primary["unit"] if primary else None
        stamps: list[str] = [
            str(m["ts"]) for m in measures.values() if isinstance(m.get("ts"), str)
        ]
        props["source_updated_at"] = max(stamps) if stamps else None
        if props["source_updated_at"] and (
            reference is None or str(props["source_updated_at"]) > reference
        ):
            reference = str(props["source_updated_at"])

    return (
        {"type": "FeatureCollection", "features": list(stations.values())},
        stats,
        reference,
    )


@dataclass(slots=True)
class ChargingResult:
    """Deux projections d'un même fichier : identité (24 h) et statut (2 min)."""

    status: Collection
    static: Collection
    by_status: dict[str, int]
    power_known: int
    power_unknown: int
    source_updated_at: str | None


def split_charging(collection: Collection) -> ChargingResult:
    """Sépare l'identité des bornes de leur disponibilité, et extrait la puissance.

    Le fichier upstream est unique (25 Mo, rafraîchi toutes les 30 s) : les deux
    projections sortent d'un seul téléchargement, seule leur durée de cache diffère.
    """
    status_features: list[Feature] = []
    static_features: list[Feature] = []
    by_status: dict[str, int] = dict.fromkeys(CHARGING_STATUS_FR, 0)
    power_known = 0
    power_unknown = 0
    stamps: list[str] = []

    for feature in collection.get("features", []):
        props = feature.get("properties") or {}
        geometry = feature.get("geometry")
        location_id = props.get("location_id")
        if not isinstance(location_id, str) or geometry is None:
            continue

        raw_status = props.get("Availability")
        status = raw_status if isinstance(raw_status, str) else "Unknown"
        by_status[status] = by_status.get(status, 0) + 1

        match = POWER_RE.search(str(props.get("description") or ""))
        power = float(match.group(1).replace(",", ".")) if match else None
        if power is None:
            power_unknown += 1
        else:
            power_known += 1

        status_features.append(
            {
                "type": "Feature",
                "id": location_id,
                "geometry": geometry,
                "properties": {
                    "id": location_id,
                    "domain": "mobilite",
                    "status": status,
                    "status_label": CHARGING_STATUS_FR.get(status, "Inconnu"),
                    "power_kw": power,
                },
            }
        )
        static_features.append(
            {
                "type": "Feature",
                "id": location_id,
                "geometry": geometry,
                "properties": {
                    "id": location_id,
                    "domain": "mobilite",
                    "power_kw": power,
                    "label": location_id,
                },
            }
        )

    creation = collection.get("creation_time")
    if isinstance(creation, str):
        stamps.append(creation)

    return ChargingResult(
        status={"type": "FeatureCollection", "features": status_features},
        static={"type": "FeatureCollection", "features": static_features},
        by_status=by_status,
        power_known=power_known,
        power_unknown=power_unknown,
        source_updated_at=max(stamps) if stamps else None,
    )
