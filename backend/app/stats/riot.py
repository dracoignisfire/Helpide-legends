"""Cliente de la Riot API para la fase 2. Solo lectura, y la clave nunca sale del backend.

Limites de una clave personal: 20 peticiones/s y 100 cada 2 min. El limitador respeta las dos
ventanas antes de pedir, y si igual llega un 429 espera lo que diga Retry-After.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from typing import Any

import httpx

log = logging.getLogger(__name__)

# Limites publicados para una clave de desarrollo o personal: 20 peticiones/s y 100 cada 2 min.
# Se piden con un margen porque Riot cuenta en ventanas FIJAS y aqui la ventana es deslizante:
# una rafaga a caballo entre dos ventanas de Riot cabe aqui y alla devuelve 429. El backoff lo
# resuelve, pero acumular 429 es justo lo que Riot vigila para marcar una clave.
RATE_MARGIN = 0.9
PUBLISHED_LIMITS: tuple[tuple[int, float], ...] = ((20, 1.0), (100, 120.0))
PERSONAL_LIMITS: tuple[tuple[int, float], ...] = tuple(
    (max(1, int(count * RATE_MARGIN)), window) for count, window in PUBLISHED_LIMITS
)
MAX_RETRIES = 5
DEFAULT_RETRY_AFTER = 10.0


class RateLimiter:
    """Ventanas deslizantes: no pide hasta que quepa en todas."""

    def __init__(self, limits: tuple[tuple[int, float], ...] = PERSONAL_LIMITS) -> None:
        self.limits = limits
        self._hits: list[deque[float]] = [deque() for _ in limits]
        self._lock = asyncio.Lock()

    def _wait_for(self, now: float) -> float:
        wait = 0.0
        for (count, window), hits in zip(self.limits, self._hits, strict=True):
            while hits and now - hits[0] >= window:
                hits.popleft()
            if len(hits) >= count:
                wait = max(wait, window - (now - hits[0]))
        return wait

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                wait = self._wait_for(now)
                if wait <= 0:
                    for hits in self._hits:
                        hits.append(now)
                    return
                await asyncio.sleep(wait + 0.01)

    def pause(self, seconds: float) -> None:
        """Bloquea todas las ventanas: se usa cuando la API devuelve 429."""
        now = time.monotonic()
        for (count, window), hits in zip(self.limits, self._hits, strict=True):
            hits.clear()
            hits.extend([now + seconds - window] * count)


class RiotApiError(RuntimeError):
    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"Riot API {status} en {url}")
        self.status = status


class RiotClient:
    def __init__(self, api_key: str, region: str, limiter: RateLimiter | None = None,
                 client: httpx.AsyncClient | None = None) -> None:
        if not api_key:
            raise ValueError("Falta RIOT_API_KEY")
        self.region = region
        self.limiter = limiter or RateLimiter()
        self._own_client = client is None
        self.client = client or httpx.AsyncClient(timeout=15, headers={"X-Riot-Token": api_key})

    @property
    def base(self) -> str:
        return f"https://{self.region}.api.riotgames.com"

    async def aclose(self) -> None:
        if self._own_client:
            await self.client.aclose()

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.base}{path}"
        for attempt in range(MAX_RETRIES):
            await self.limiter.acquire()
            try:
                resp = await self.client.get(url, params=params)
            except httpx.HTTPError as exc:
                if attempt == MAX_RETRIES - 1:
                    raise
                log.warning("Red falló en %s (%s); reintento", path, exc)
                await asyncio.sleep(2**attempt)
                continue
            if resp.status_code == 429:
                delay = _retry_after(resp)
                log.warning("429 en %s: espero %.1fs", path, delay)
                self.limiter.pause(delay)
                await asyncio.sleep(delay)
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code >= 500:
                await asyncio.sleep(2**attempt)
                continue
            if resp.status_code != 200:
                raise RiotApiError(resp.status_code, url)
            return resp.json()
        raise RiotApiError(429, url)

    async def puuid_by_riot_id(self, riot_id: str) -> str | None:
        """riot_id con formato Nombre#TAG."""
        name, _, tag = riot_id.partition("#")
        if not name or not tag:
            raise ValueError(f"RIOT_ID debe ser Nombre#TAG, llegó: {riot_id!r}")
        data = await self.get(f"/riot/account/v1/accounts/by-riot-id/{name}/{tag}")
        return data.get("puuid") if isinstance(data, dict) else None

    async def match_ids(self, puuid: str, queue: int, count: int = 100, start: int = 0,
                        start_time: int | None = None) -> list[str]:
        """start_time: epoch en segundos. Sin esto el historial llega meses atras y se gastan
        peticiones en parches viejos, que los priors (indexados por parche) nunca consultan."""
        params: dict[str, Any] = {"queue": queue, "start": start, "count": count}
        if start_time:
            params["startTime"] = start_time
        data = await self.get(f"/lol/match/v5/matches/by-puuid/{puuid}/ids", params)
        return [str(m) for m in data] if isinstance(data, list) else []

    async def match(self, match_id: str) -> dict | None:
        data = await self.get(f"/lol/match/v5/matches/{match_id}")
        return data if isinstance(data, dict) else None


def _retry_after(resp: httpx.Response) -> float:
    raw = resp.headers.get("Retry-After")
    try:
        return max(1.0, float(raw)) if raw else DEFAULT_RETRY_AFTER
    except ValueError:
        return DEFAULT_RETRY_AFTER
