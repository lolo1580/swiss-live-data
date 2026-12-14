"""Fixtures partagées : jeux de données réduits, réels dans leur forme.

Les valeurs viennent des fichiers upstream observés le 2026-12-14 : mêmes noms
de propriétés, mêmes unités, mêmes sentinelles.
"""

from __future__ import annotations

from typing import Any

import pytest

# Coordonnées LV95 d'Arosa, telles que publiées par MétéoSuisse.
AROSA_2056 = (2771032.3, 1184823.0)
AROSA_WGS84 = (9.679014, 46.792661)
BERN_2056 = (2600000.0, 1200000.0)


def meteo_layer(stations: list[dict[str, Any]]) -> dict[str, Any]:
    """FeatureCollection au format ``messwerte-*`` : EPSG:2056, propriété ``value``."""
    return {
        "type": "FeatureCollection",
        "creation_time": "14.12.2026 15:05",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [s["xy"][0], s["xy"][1]]},
                "properties": {
                    "station_name": s["name"],
                    "value": s["value"],
                    "unit": s.get("unit", "°C"),
                    "reference_ts": s.get("ts", "2026-12-14T14:00:00Z"),
                    "station_symbol": 1,
                },
            }
            for s in stations
        ],
    }


@pytest.fixture
def meteo_temp() -> dict[str, Any]:
    return meteo_layer(
        [
            {"name": "Arosa", "xy": AROSA_2056, "value": -2.5},
            {"name": "Mühleberg", "xy": BERN_2056, "value": 3.1},
            {"name": "Matro", "xy": BERN_2056, "value": 99999.0},
        ]
    )


@pytest.fixture
def meteo_wind() -> dict[str, Any]:
    return meteo_layer(
        [
            {"name": "Arosa", "xy": AROSA_2056, "value": 12.0, "unit": "km/h"},
            {"name": "Mühleberg", "xy": BERN_2056, "value": None, "unit": "km/h"},
        ]
    )


@pytest.fixture
def charging_raw() -> dict[str, Any]:
    """Deux bornes : une avec puissance lisible, une sans, et tous les statuts."""

    def feature(location_id: str, status: str, description: str) -> dict[str, Any]:
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [8.5, 47.4]},
            "properties": {
                "location_id": location_id,
                "Availability": status,
                "symbology": f"{status}_False",
                "description": description,
            },
        }

    return {
        "type": "FeatureCollection",
        "creation_time": "14.12.2026 15:04",
        "features": [
            feature("CH*CCI*E1", "Available", "<td>Prise type 2</td><td>22.0kW</td>"),
            feature("CH*CCI*E2", "Occupied", "<td>Prise type 2</td><td>11,5kW</td>"),
            feature("CH*CCI*E3", "OutOfService", "<td>aucune prise</td>"),
            feature("CH*CCI*E4", "Unknown", "<td>Prise CCS</td><td>150.0kW</td>"),
        ],
    }
