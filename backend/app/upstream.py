"""Client HTTP amont : User-Agent, gzip, timeouts et backoff.

Reproduit les règles publiées par les plateformes (geo.admin.ch, opentransportdata) :
un User-Agent nommant l'application et un contact, la compression activée, un
backoff exponentiel sur 429 et un arrêt immédiat sur 403.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 30.0
READ_TIMEOUT_ASSET_S = 120.0


class UpstreamForbidden(Exception):
    """403 : la plateforme nous bloque, on arrête au lieu d'insister."""


class UpstreamUnavailable(Exception):
    """Échec persistant après les tentatives prévues."""


@dataclass(slots=True)
class RetryPolicy:
    """Politique de reprise, en secondes entre deux tentatives."""

    delays: tuple[float, ...] = (1.0, 2.0, 4.0, 8.0, 15.0)


class Upstream:
    """Enveloppe ``httpx`` utilisée par les feeds."""

    def __init__(self, user_agent: str, retry: RetryPolicy | None = None) -> None:
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=httpx.Timeout(READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S),
            follow_redirects=True,
        )
        self._retry = retry or RetryPolicy()

    async def get_json(self, url: str) -> Any:
        """GET JSON avec reprises, 403 fatal et 429 respectant ``Retry-After``."""
        last_error: Exception | None = None
        for delay in self._retry.delays:
            try:
                response = await self._client.get(url)
            except httpx.HTTPError as exc:  # réseau
                last_error = exc
                logger.warning("upstream network error url=%s err=%s", url, exc)
                await asyncio.sleep(delay)
                continue

            if response.status_code == 403:
                raise UpstreamForbidden(f"403 sur {url}")
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                wait = float(retry_after) if retry_after else delay
                logger.warning("upstream 429 url=%s attente=%ss", url, wait)
                await asyncio.sleep(wait)
                last_error = UpstreamUnavailable(f"429 sur {url}")
                continue
            if response.status_code >= 500:
                last_error = UpstreamUnavailable(f"{response.status_code} sur {url}")
                logger.warning("upstream %s url=%s", response.status_code, url)
                await asyncio.sleep(delay)
                continue
            if response.status_code >= 400:
                raise UpstreamUnavailable(f"{response.status_code} sur {url}")

            return response.json()

        raise UpstreamUnavailable(f"{url} injoignable après plusieurs tentatives : {last_error}")

    async def close(self) -> None:
        await self._client.aclose()
