"""Configuration applicative, lue depuis l'environnement (préfixe ``SLD_``)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Réglages du service. Aucune valeur secrète n'a de défaut utilisable."""

    model_config = SettingsConfigDict(
        env_prefix="SLD_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- identité réseau (exigée par geo.admin.ch et opentransportdata.swiss) ---
    http_user_agent: str = "SwissLiveData/0.1"
    contact_url: str = "https://example.org"

    # --- cache ---
    redis_url: str = "redis://cache:6379/0"

    # --- cadences (secondes) ---
    live_interval_s: int = 300
    live_ttl_s: int = 900
    charging_interval_s: int = 120
    charging_ttl_s: int = 360

    # --- qualité de données ---
    # MétéoSuisse publie 99999 pour une mesure manquante.
    sentinel_abs: float = 9999.0

    # --- connecteurs à clé (désactivés si vides) ---
    opentransport_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OPENTRANSPORT_API_KEY", "SLD_OPENTRANSPORT_API_KEY"),
    )

    # --- divers ---
    #: URL de la maquette statique, affichée sur la page d'accueil si renseignée.
    mockup_url: str = ""
    log_level: str = "INFO"

    @property
    def user_agent(self) -> str:
        """User-Agent complet, avec le contact demandé par les plateformes."""
        return f"{self.http_user_agent} (+{self.contact_url})"

    def has_opentransport(self) -> bool:
        """Un connecteur à clé n'est actif que si la clé est renseignée."""
        return bool(self.opentransport_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    """Instance unique, mise en cache pour éviter de relire l'environnement."""
    return Settings()
