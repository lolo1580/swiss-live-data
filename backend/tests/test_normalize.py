"""Normalisation : fusion météo, sentinelles, et découpage des bornes."""

from __future__ import annotations

from typing import Any

from app import geo
from app.normalize import (
    CHARGING_STATUS_FR,
    METEO_MEASURES,
    is_measure,
    merge_meteo,
    slugify,
    split_charging,
)

TEMP_LAYER = "ch.meteoschweiz.messwerte-lufttemperatur-10min"
WIND_LAYER = "ch.meteoschweiz.messwerte-windgeschwindigkeit-kmh-10min"


def _reproject(collection: dict[str, Any]) -> dict[str, Any]:
    return geo.reproject_collection(collection)


def test_slugify_is_stable_and_accent_free() -> None:
    assert slugify("Mühleberg") == "muhleberg"
    assert slugify("Zürich / Fluntern") == "zurich-fluntern"
    assert slugify("Mühleberg") == slugify("Mühleberg")


def test_is_measure_rejects_none_sentinel_and_bool() -> None:
    assert is_measure(12.5, 9999.0)
    assert is_measure(0.0, 9999.0)
    assert not is_measure(None, 9999.0)
    assert not is_measure(99999.0, 9999.0)
    assert not is_measure(True, 9999.0)


def test_merge_meteo_joins_measures_by_station(
    meteo_temp: dict[str, Any], meteo_wind: dict[str, Any]
) -> None:
    collections = {
        TEMP_LAYER: _reproject(meteo_temp),
        WIND_LAYER: _reproject(meteo_wind),
    }

    merged, stats, reference = merge_meteo(collections)

    stations = {f["properties"]["label"]: f for f in merged["features"]}
    assert set(stations) == {"Arosa", "Mühleberg"}

    arosa = stations["Arosa"]["properties"]
    assert arosa["measures"]["temp"]["value"] == -2.5
    assert arosa["measures"]["wind"]["value"] == 12.0
    assert arosa["value"] == -2.5  # la température sert de mesure principale
    assert arosa["unit"] == "°C"
    assert arosa["id"].startswith("meteo:")
    assert reference is not None and reference.startswith("2026-12-14T")


def test_merge_meteo_drops_sentinel_and_counts_it(
    meteo_temp: dict[str, Any], meteo_wind: dict[str, Any]
) -> None:
    collections = {
        TEMP_LAYER: _reproject(meteo_temp),
        WIND_LAYER: _reproject(meteo_wind),
    }

    _, stats, _ = merge_meteo(collections)
    payload = stats.as_dict()

    # Matro publie 99999 : écartée, jamais convertie en 0.
    assert payload["sentinel_dropped"] == 1
    # Mühleberg n'a pas de vent, Arosa en a un.
    assert payload["missing"] == 1
    assert payload["per_measure"] == {"temp": 2, "wind": 1}


def test_merge_meteo_does_not_substitute_rain_for_temperature(meteo_wind: dict[str, Any]) -> None:
    """Un pluviomètre seul n'a pas de température : value reste nulle."""
    merged, _, _ = merge_meteo({WIND_LAYER: _reproject(meteo_wind)})

    station = merged["features"][0]["properties"]
    assert set(station["measures"]) == {"wind"}
    assert station["value"] is None
    assert station["unit"] is None


def test_merge_meteo_handles_unknown_layer_without_crashing(meteo_temp: dict[str, Any]) -> None:
    merged, stats, reference = merge_meteo({"couche.inconnue": _reproject(meteo_temp)})
    assert merged["features"] == []
    assert stats.as_dict()["source_features"] == 0
    assert reference is None


def test_meteo_measure_map_covers_the_five_served_parameters() -> None:
    assert len(METEO_MEASURES) == 5
    assert {key for key, _, _ in METEO_MEASURES.values()} == {
        "temp",
        "wind",
        "gust",
        "qnh",
        "rain",
    }


def test_split_charging_counts_all_four_statuses(charging_raw: dict[str, Any]) -> None:
    result = split_charging(charging_raw)

    assert result.by_status == {
        "Available": 1,
        "Occupied": 1,
        "Unknown": 1,
        "OutOfService": 1,
    }
    assert set(CHARGING_STATUS_FR) == set(result.by_status)
    assert len(result.status["features"]) == 4
    assert len(result.static["features"]) == 4


def test_split_charging_extracts_power_and_keeps_unknown_as_none(
    charging_raw: dict[str, Any],
) -> None:
    result = split_charging(charging_raw)
    by_id = {f["properties"]["id"]: f["properties"] for f in result.status["features"]}

    assert by_id["CH*CCI*E1"]["power_kw"] == 22.0
    assert by_id["CH*CCI*E2"]["power_kw"] == 11.5  # virgule décimale upstream
    assert by_id["CH*CCI*E3"]["power_kw"] is None  # aucune valeur, pas 0
    assert result.power_known == 3
    assert result.power_unknown == 1


def test_split_charging_statuses_are_translated(charging_raw: dict[str, Any]) -> None:
    result = split_charging(charging_raw)
    by_id = {f["properties"]["id"]: f["properties"] for f in result.status["features"]}
    assert by_id["CH*CCI*E3"]["status_label"] == "Hors service"
    assert by_id["CH*CCI*E4"]["status_label"] == "Inconnu"
