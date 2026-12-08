"""Configuración por variables de entorno (ver .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass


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


settings = Settings()
