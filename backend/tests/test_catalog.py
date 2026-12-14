"""Registre : unicité, cadences cohérentes, TTL dérivé."""

from __future__ import annotations

from app.catalog import (
    CADENCE_SECONDS,
    all_feeds,
    default_ttl,
    feeds_for_domain,
    get_feed,
)


def test_ids_are_unique_and_resolvable() -> None:
    ids = [feed.id for feed in all_feeds()]
    assert len(ids) == len(set(ids))
    for feed_id in ids:
        assert get_feed(feed_id) is not None


def test_unknown_feed_returns_none() -> None:
    assert get_feed("nope") is None


def test_every_feed_declares_its_provenance_and_domain() -> None:
    for feed in all_feeds():
        assert feed.attribution, f"{feed.id} sans attribution"
        assert feed.domain, f"{feed.id} sans domaine"
        assert feed.upstream, f"{feed.id} sans source"
        assert feed.unit_label, f"{feed.id} sans libellé de cadence"


def test_ttl_outlives_the_interval_for_live_feeds() -> None:
    for feed in all_feeds():
        assert feed.ttl_s > feed.interval_s, f"{feed.id} : TTL plus court que l'intervalle"
        assert feed.ttl_s >= default_ttl(feed.cadence, feed.interval_s)


def test_cadence_table_covers_all_five_classes() -> None:
    assert set(CADENCE_SECONDS) == {"live", "jour", "sem", "mois", "an"}
    assert CADENCE_SECONDS["live"] == 300


def test_default_ttl_is_three_times_the_interval_for_live() -> None:
    assert default_ttl("live", 120) == 360
    assert default_ttl("jour", 86_400) == 90_000


def test_feeds_are_grouped_by_domain() -> None:
    meteo = feeds_for_domain("meteo")
    mobilite = feeds_for_domain("mobilite")
    assert [f.id for f in meteo] == ["meteo.stations"]
    assert [f.id for f in mobilite] == ["mobilite.charging"]
    assert feeds_for_domain("logistique") == ()
