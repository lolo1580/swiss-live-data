"""Registre des jeux de données servis.

Un ``FeedSpec`` décrit **une source** : ce qu'elle contient, sa cadence, son
intervalle, son TTL et son attribution. Le registre est du code typé (et non un
YAML) tant que le nombre de feeds reste petit : c'est testable et vérifié par
mypy. Le passage à ``feeds.yaml`` est prévu à l'étape d'extensibilité, derrière
la même interface de lecture.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Cadence = Literal["live", "jour", "sem", "mois", "an"]
FeedKind = Literal["meteo_merge", "charging"]

#: Durée attendue entre deux publications upstream, et TTL par défaut du cache.
CADENCE_SECONDS: dict[Cadence, int] = {
    "live": 300,
    "jour": 86_400,
    "sem": 604_800,
    "mois": 2_592_000,
    "an": 31_536_000,
}


def default_ttl(cadence: Cadence, interval_s: int) -> int:
    """TTL = 3 × la cadence, jamais moins que l'intervalle + marge."""
    if cadence == "live":
        return max(3 * interval_s, interval_s + 60)
    return CADENCE_SECONDS[cadence] + 3_600


@dataclass(frozen=True, slots=True)
class FeedSpec:
    """Description d'une source ingérée par le service."""

    id: str
    label: str
    domain: str
    cadence: Cadence
    kind: FeedKind
    attribution: str
    upstream: tuple[str, ...]
    interval_s: int
    ttl_s: int
    #: Un feed à clé absente n'est jamais appelé (cf. AGENTS.md §4).
    requires_key: bool = False

    @property
    def unit_label(self) -> str:
        """Cadence lisible pour l'API et l'UI."""
        return {
            "live": f"{self.interval_s} s",
            "jour": "quotidien",
            "sem": "hebdomadaire",
            "mois": "mensuel",
            "an": "annuel",
        }[self.cadence]


def _meteo_layers() -> tuple[str, ...]:
    """Les cinq paramètres MétéoSuisse fusionnés en une seule couche servie."""
    return (
        "ch.meteoschweiz.messwerte-lufttemperatur-10min",
        "ch.meteoschweiz.messwerte-windgeschwindigkeit-kmh-10min",
        "ch.meteoschweiz.messwerte-wind-boeenspitze-kmh-10min",
        "ch.meteoschweiz.messwerte-luftdruck-qnh-10min",
        "ch.meteoschweiz.messwerte-niederschlag-10min",
    )


FEEDS: tuple[FeedSpec, ...] = (
    FeedSpec(
        id="meteo.stations",
        label="Stations météo (température, vent, rafales, QNH, pluie)",
        domain="meteo",
        cadence="live",
        kind="meteo_merge",
        attribution="MétéoSuisse",
        upstream=_meteo_layers(),
        interval_s=300,
        ttl_s=default_ttl("live", 300),
    ),
    FeedSpec(
        id="mobilite.charging",
        label="Bornes de recharge (statut et puissance)",
        domain="mobilite",
        cadence="live",
        kind="charging",
        attribution="OFEN",
        upstream=("ch.bfe.ladestellen-elektromobilitaet",),
        interval_s=120,
        ttl_s=default_ttl("live", 120),
    ),
)

_BY_ID: dict[str, FeedSpec] = {feed.id: feed for feed in FEEDS}


def all_feeds() -> tuple[FeedSpec, ...]:
    """Tous les feeds, dans l'ordre de déclaration."""
    return FEEDS


def get_feed(feed_id: str) -> FeedSpec | None:
    """Feed par identifiant, ou None s'il n'existe pas."""
    return _BY_ID.get(feed_id)


def feeds_for_domain(domain: str) -> tuple[FeedSpec, ...]:
    """Feeds d'un domaine fonctionnel (``meteo``, ``mobilite``, …)."""
    return tuple(feed for feed in FEEDS if feed.domain == domain)
