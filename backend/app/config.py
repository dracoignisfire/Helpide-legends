"""Configuración por variables de entorno (ver .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Plataforma -> region de enrutamiento regional (account-v1 y match-v5 van por region).
PLATFORM_REGION = {
    "la1": "americas", "la2": "americas", "na1": "americas", "br1": "americas",
    "euw1": "europe", "eun1": "europe", "tr1": "europe", "ru": "europe",
    "kr": "asia", "jp1": "asia", "oc1": "sea", "ph2": "sea", "sg2": "sea",
    "th2": "sea", "tw2": "sea", "vn2": "sea",
}


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    live_source: str = _env("LIVE_SOURCE", "direct")  # direct | push | demo
    live_host: str = _env("LIVE_HOST", "host.docker.internal")
    lockfile_path: str = _env("LOCKFILE_PATH", "/lol/lockfile")
    locale: str = _env("DISPLAY_LOCALE", "es_MX")
    cache_dir: str = _env("CACHE_DIR", "/cache")
    poll_interval: float = float(_env("POLL_INTERVAL", "1.0"))
    ddragon_version: str = _env("DDRAGON_VERSION", "")  # vacío = último parche
    ollama_url: str = _env("OLLAMA_URL", "")
    ollama_model: str = _env("OLLAMA_MODEL", "llama3.1:8b")
    # Fase 2: sin clave, el backend funciona igual con las reglas de la fase 1.
    riot_api_key: str = _env("RIOT_API_KEY", "")
    riot_platform: str = _env("RIOT_PLATFORM", "la1")
    riot_id: str = _env("RIOT_ID", "")
    stats_db: str = _env("STATS_DB", "")

    @property
    def riot_region(self) -> str:
        return _env("RIOT_REGION", "") or PLATFORM_REGION.get(self.riot_platform.lower(), "americas")

    @property
    def stats_db_path(self) -> str:
        return self.stats_db or str(Path(self.cache_dir) / "stats.sqlite")

    @property
    def history_db_path(self) -> str:
        """Separado de stats.sqlite: esas partidas se pueden volver a bajar, estas no."""
        return str(Path(self.cache_dir) / "games.sqlite")


settings = Settings()
