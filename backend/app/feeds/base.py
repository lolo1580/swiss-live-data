"""Contrat commun aux feeds : un ``Snapshot`` est ce qu'un cycle produit."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

type Collection = dict[str, Any]


@dataclass(slots=True)
class Snapshot:
    """Résultat d'un cycle de collecte, prêt à être mis en cache."""

    feed_id: str
    collection: Collection
    source_updated_at: str | None
    stats: dict[str, Any] = field(default_factory=dict)
    #: Projection secondaire (ex. identité des bornes, TTL différent du statut).
    extra: dict[str, Collection] = field(default_factory=dict)


class Feed(Protocol):
    """Un feed sait produire un snapshot ; il ne connaît ni cache ni HTTP."""

    async def fetch(self) -> Snapshot: ...


def feature_count(collection: Collection) -> int:
    """Nombre de features, sans supposer que la clé existe."""
    features = collection.get("features")
    return len(features) if isinstance(features, list) else 0
