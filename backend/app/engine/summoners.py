"""El reloj de los hechizos de invocador de los diez jugadores.

Que sale de la API y que no:

- QUIEN lleva que hechizo: lo publica el cliente. En partida, el Live Client trae
  `summonerSpells` de cada jugador; en seleccion de campeon, la LCU trae `spell1Id`/`spell2Id`
  de los aliados. Eso se parsea en engine/match.py y llega en `Player.spells`.
- CUANTO dura cada uno: la ficha de Data Dragon (`SummonerSpell.cooldown`), ajustada por la
  aceleracion que la app puede ver: la de los items que el jugador lleva encima (las Botas de
  Lucidez dan 10 y el Live Client ya dice que las compro) y la del mapa, si la hubiera.
- CUANDO lo lanzo: NINGUNA API lo dice, ni para los enemigos ni para los aliados. El puerto 2999
  publica el marcador, los items y los eventos de la partida, pero no el estado de los hechizos
  de nadie. Asi que el reloj lo arranca el jugador con un clic, igual que los aumentos de Mayhem:
  la app no averigua nada que el jugador no haya visto, solo le lleva la cuenta.

El lanzamiento se guarda en tiempo de PARTIDA, no en hora del reloj de pared: asi recargar la
pagina, abrirla en el celular o reiniciar el backend no pierde ni descuadra los tiempos.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..static_data import MAP_LABELS
from .match import Match, Player
from .timeline import CLOCK_REWIND, player_name

if TYPE_CHECKING:
    from ..static_data import StaticData


def players_of(match: Match) -> list[tuple[str, Player]]:
    """Los jugadores con su bando, en el orden en que se enseñan."""
    return [(side, p)
            for side, players in (("me", [match.me] if match.me else []),
                                  ("ally", match.allies), ("enemy", match.enemies))
            for p in players]


def pid_of(side: str, p: Player) -> str:
    """El mismo pid sintetico que usa el histórico: sin riotId no se pierde la fila."""
    return p.pid or f"{side}:{p.key}"


@dataclass
class SpellBoard:
    """Lo único que la app no puede leer: cuándo se lanzó cada hechizo, y quién lleva la runa.

    Los tiempos son de partida (segundos de `gameTime`). Se borra todo al salir de la partida y
    cuando el reloj retrocede, con la misma regla que el histórico de compras: dos partidas no
    pueden compartir relojes.
    """

    casts: dict[tuple[str, str], float] = field(default_factory=dict)
    # Perspicacia Cósmica no se puede ver de los demás (no es una runa principal y el Live Client
    # solo publica el árbol): es una casilla que marca el jugador si la dedujo.
    insight: set[str] = field(default_factory=set)
    _last_time: float = 0.0
    _started: bool = False

    def reset(self) -> None:
        self.casts.clear()
        self.insight.clear()
        self._last_time = 0.0
        self._started = False

    def observe(self, match: Match) -> bool:
        """Sigue el reloj de la partida. Devuelve True si hubo que borrar los tiempos."""
        if match.phase != "in_game":
            if self._started:
                self.reset()
                return True
            return False
        now = match.game_time
        if self._started and now < self._last_time - CLOCK_REWIND:
            self.reset()  # el reloj retrocedió: es otra partida
            self._started, self._last_time = True, now
            return True
        self._started, self._last_time = True, now
        return False

    def cast(self, pid: str, spell: str, at: float) -> None:
        self.casts[(pid, spell)] = max(0.0, at)

    def ready(self, pid: str, spell: str) -> None:
        self.casts.pop((pid, spell), None)

    def set_insight(self, pid: str, on: bool) -> None:
        self.insight.add(pid) if on else self.insight.discard(pid)


def map_haste(static: StaticData, map_key: str) -> float:
    """Aceleración que regala el mapa. Sale de data/summoner_overrides.json: ninguna API la da."""
    haste = static.summoner_overrides.get("haste")
    valor = haste.get(map_key) if isinstance(haste, dict) else None
    return float(valor) if isinstance(valor, (int, float)) else 0.0


def cooldown_of(spell_cd: float, haste: float) -> float:
    """La fórmula de siempre: 100 de aceleración = la mitad de espera."""
    return spell_cd * 100.0 / (100.0 + haste) if haste > -100.0 else spell_cd


def haste_of(static: StaticData, p: Player, pid: str, board: SpellBoard,
             map_key: str) -> tuple[float, list[str]]:
    """Toda la aceleración que la app puede justificar, y de dónde sale cada punto."""
    fuentes = list(static.spell_haste_of(p.items))
    if static.insight is not None and pid in board.insight:
        fuentes.append((static.insight.name, static.insight.haste))
    if mapa := map_haste(static, map_key):
        fuentes.append((MAP_LABELS.get(map_key, map_key), mapa))
    total = sum(h for _, h in fuentes)
    return total, [f"{n} (+{h:g})" for n, h in fuentes]


def slots_of(static: StaticData, p: Player, pid: str, board: SpellBoard,
             map_key: str) -> list[dict]:
    """Los hechizos de un jugador con su tiempo y, si se marcó, cuándo vuelve.

    La aceleración se aplica al calcular, no al lanzar: si compra las Botas de Lucidez con el
    Destello en espera, lo que queda se recalcula, que es lo que hace el propio juego.
    """
    haste, porque = haste_of(static, p, pid, board, map_key)
    out = []
    for key in p.spells:
        sp = static.summoners.get(key)
        if sp is None or sp.cooldown <= 0:
            continue  # un hechizo de un modo que no conocemos: mejor no pintar un reloj falso
        cd = cooldown_of(sp.cooldown, haste)
        at = board.casts.get((pid, key))
        out.append({"key": key, "name": sp.name, "image": sp.image,
                    "cooldown": round(cd, 1), "baseCooldown": sp.cooldown,
                    "haste": round(haste, 1), "hasteWhy": porque,
                    "castAt": round(at, 1) if at is not None else None,
                    "readyAt": round(at + cd, 1) if at is not None else None})
    return out


def board_out(static: StaticData, match: Match, board: SpellBoard | None) -> dict:
    """El tablero completo tal como lo recibe la UI."""
    tablero = board or SpellBoard()
    filas = []
    for side, p in players_of(match):
        pid = pid_of(side, p)
        champ = static.champions.get(p.key)
        filas.append({
            "pid": pid, "side": side, "player": player_name(pid),
            "champion": p.key, "championName": champ.name if champ else p.key,
            "image": champ.image if champ else "", "role": p.role or None,
            "insight": pid in tablero.insight,
            "spells": slots_of(static, p, pid, tablero, match.map_key),
        })
    runa = static.insight
    return {"players": filas, "mapHaste": map_haste(static, match.map_key),
            "insightRune": {"name": runa.name, "haste": runa.haste} if runa else None,
            "known": any(f["spells"] for f in filas)}
