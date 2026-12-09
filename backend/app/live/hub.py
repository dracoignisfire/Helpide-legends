"""Bucle de lectura + difusion por WebSocket."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..engine.augments import Offered
from ..engine.match import Match, match_from_raw
from ..engine.priors import Priors
from ..engine.recommender import build_state
from ..engine.timeline import Timeline
from ..static_data import StaticData

log = logging.getLogger(__name__)


class Hub:
    def __init__(self, static: StaticData, source: Any, interval: float,
                 priors: Priors | None = None) -> None:
        self.static, self.source, self.interval = static, source, interval
        self.priors = priors
        self.mode: str | None = None
        self.augments: list[Offered] = []
        self.manual: Match | None = None
        self.timeline = Timeline()
        self.match = Match()
        self.state: dict = build_state(self.match, static, None, [], priors, self.timeline)
        self.clients: set = set()
        self._sig: tuple | None = None
        self._phase = "waiting"
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        while True:
            try:
                raw = await self.source.fetch()
                await self.update(match_from_raw(raw, self.static))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Error leyendo la partida")
            await asyncio.sleep(self.interval)

    async def update(self, match: Match, force: bool = False) -> None:
        async with self._lock:
            if match.phase == "waiting" and self.manual is not None:
                match = self.manual
            elif match.phase in ("champ_select", "loading", "in_game"):
                self.manual = None  # la partida real manda
            if match.phase == "champ_select" and self._phase != "champ_select":
                self.mode = None  # partida nueva: volver a preguntar
                self.augments = []  # los aumentos son de la partida anterior
            self._phase = match.phase
            # El historico se actualiza siempre, aunque la firma no cambie: el reloj corre.
            nuevas_compras = self.timeline.observe(match)
            sig = (match.signature(), self.mode, tuple(self.augments))
            if sig == self._sig and not force and not nuevas_compras:
                return
            self._sig, self.match = sig, match
            self.state = build_state(match, self.static, self.mode, self.augments, self.priors,
                                     self.timeline)
        await self.broadcast()

    async def set_mode(self, mode: str) -> None:
        self.mode = mode
        await self.update(self.match, force=True)

    async def set_augments(self, offered: list[Offered]) -> None:
        self.augments = offered
        await self.update(self.match, force=True)

    async def set_manual(self, match: Match | None) -> None:
        self.manual = match
        await self.update(match or Match(), force=True)

    async def broadcast(self) -> None:
        for ws in list(self.clients):
            try:
                await ws.send_json(self.state)
            except Exception:  # noqa: BLE001
                self.clients.discard(ws)
