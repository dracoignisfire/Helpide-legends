"""Bucle de lectura + difusion por WebSocket."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..engine.augments import Offered
from ..engine.match import Match, match_from_raw
from ..engine.priors import Priors
from ..engine.recommender import build_state
from ..engine.summoners import SpellBoard
from ..engine.timeline import Timeline
from ..history import GameKey, History
from ..postgame import parse_game
from ..static_data import StaticData
from .sources import RawSnapshot

log = logging.getLogger(__name__)

# Cuantos marcadores finales se bajan por vuelta. Es una peticion por partida y solo una vez en
# la vida de cada una, asi que no hay ninguna prisa en ponerse al dia.
DETAILS_PER_CYCLE = 3


class Hub:
    def __init__(self, static: StaticData, source: Any, interval: float,
                 priors: Priors | None = None, history: History | None = None) -> None:
        self.static, self.source, self.interval = static, source, interval
        self.priors = priors
        self.history = history
        self.mode: str | None = None
        self.augments: list[Offered] = []
        self.manual: Match | None = None
        self.timeline = Timeline()
        self.board = SpellBoard()
        self.match = Match()
        self.state: dict = build_state(self.match, static, None, [], priors, self.timeline,
                                       self.board)
        self.clients: set = set()
        self._sig: tuple | None = None
        self._phase = "waiting"
        self._lock = asyncio.Lock()

    async def run(self) -> None:
        while True:
            try:
                raw = await self.source.fetch()
                await self.update(match_from_raw(raw, self.static))
                self._backfill_results(raw)
                await self._backfill_postgame(raw)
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
            if nuevas_compras:
                self._persist(match)
            # Los relojes de invocador son de ESTA partida: si el tablero se reinicia hay que
            # repintar aunque la firma sea la misma (dos ARAM seguidos con los mismos campeones).
            reinicio = self.board.observe(match)
            # El reloj se guarda SIEMPRE, aunque no haya que repintar: la firma no incluye
            # `game_time`, asi que entre dos compras puede pasar un minuto sin que cambie nada, y
            # lo que lee /api/evaluate y lo que fecha un lanzamiento de invocador es `self.match`.
            # Dejarlo atras hacia que un Destello marcado ahora se anotara donde estuvo el reloj
            # la ultima vez que alguien compro algo.
            self.match = match
            sig = (match.signature(), self.mode, tuple(self.augments))
            if sig == self._sig and not force and not nuevas_compras and not reinicio:
                return
            self._sig = sig
            self.state = build_state(match, self.static, self.mode, self.augments, self.priors,
                                     self.timeline, self.board)
        await self.broadcast()

    def _persist(self, match: Match) -> None:
        """Guarda la partida en curso. Sin gameId de la LCU se sintetiza uno con la hora."""
        if self.history is None or match.phase != "in_game":
            return
        gid = match.game_id or f"t{int(time.time()) - int(match.game_time)}"
        participantes = [(p.pid or f"{side}:{p.key}", p.key, side)
                         for side, players in (("me", [match.me] if match.me else []),
                                               ("ally", match.allies), ("enemy", match.enemies))
                         for p in players]
        key = GameKey(id=gid, queue=match.queue_id, game_mode=match.game_mode,
                      my_champion=match.me.key if match.me else None,
                      my_pid=match.me.pid if match.me else None, mode_chosen=self.mode)
        self.history.save(key, self.timeline, participantes)

    def _backfill_results(self, raw: RawSnapshot) -> None:
        """Completa el win/loss con el historial del propio cliente."""
        if self.history is None or not raw.lcu_results:
            return
        resultados = {str(gid): bool(win) for gid, win in raw.lcu_results
                      if isinstance(gid, int) and isinstance(win, bool)}
        if n := self.history.set_results(resultados):
            log.info("Resultado completado en %d partida(s) del historial", n)

    async def _backfill_postgame(self, raw: RawSnapshot) -> None:
        """Baja el marcador final de las partidas guardadas a las que todavia les falta.

        Solo corre fuera de partida (la fuente solo trae `lcu_results` ahi) y en lotes: lo que
        el cliente ya no tenga en su historial se queda sin analisis para siempre, y eso es
        justo lo que la UI etiqueta.
        """
        detalle = getattr(self.source, "game_detail", None)
        if self.history is None or not raw.lcu_results or detalle is None:
            return
        ids = [str(gid) for gid, _ in raw.lcu_results if isinstance(gid, int)]
        for gid in self.history.pending_postgame(ids)[:DETAILS_PER_CYCLE]:
            crudo = await detalle(gid)
            if crudo is None:
                continue
            pg = parse_game(crudo, self.static)
            if pg is None:
                continue
            self.history.save_postgame(gid, pg)
            log.info("Marcador final guardado para la partida %s", gid)

    async def set_mode(self, mode: str) -> None:
        self.mode = mode
        await self.update(self.match, force=True)
        self._persist(self.match)  # el objetivo elegido es parte del registro de la partida

    async def set_augments(self, offered: list[Offered]) -> None:
        self.augments = offered
        await self.update(self.match, force=True)

    async def set_spell(self, pid: str, spell: str, cast_at: float | None) -> None:
        """Anota (o borra) el lanzamiento de un hechizo. `cast_at` en segundos de partida."""
        if cast_at is None:
            self.board.ready(pid, spell)
        else:
            self.board.cast(pid, spell, cast_at)
        await self.update(self.match, force=True)

    async def set_insight(self, pid: str, on: bool) -> None:
        self.board.set_insight(pid, on)
        await self.update(self.match, force=True)

    async def clear_spells(self) -> None:
        self.board.reset()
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
