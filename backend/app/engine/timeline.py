"""Histórico de compras de la partida en curso.

El Live Client solo dice que tiene cada jugador AHORA, no cuando lo compro. Asi que el hub
observa el estado ~1 Hz y anota la primera vez que ve cada item. Con eso se reconstruye el orden
de compra de los 10 jugadores.

Dos cosas a tener en cuenta:
- Los componentes desaparecen al combinarse. El evento se guarda igual: es justo lo que interesa
  para ver como se armo cada build.
- Se indexa por `pid` (el riotId), NUNCA por campeon: en ARAM puede haber el mismo campeon en
  los dos equipos.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .match import Match, Player

# Si la primera observacion de la partida llega despues de esto, el historico empieza incompleto
# (por ejemplo si se reinicio el backend a mitad de partida).
LATE_START = 90.0


def player_name(pid: str) -> str:
    """El nombre del jugador a partir del pid, o "" si ese pid no es un nombre.

    El pid ES el riotId cuando el Live Client lo publica ("Draco Ignisfire#LAN"), pero cuando no
    lo hay se sintetiza uno con el bando y el campeon ("enemy:Zed") para no perder la fila. Eso
    no es un nombre y no se puede pintar como si lo fuera, asi que el unico sitio que conoce la
    diferencia es este.
    """
    return pid if "#" in pid else ""
# Un salto hacia atras en el reloj mayor que esto significa partida nueva.
CLOCK_REWIND = 30.0


@dataclass(frozen=True)
class Purchase:
    at: float
    pid: str
    champion: str
    side: str  # me | ally | enemy
    item: int


@dataclass
class Timeline:
    events: list[Purchase] = field(default_factory=list)
    from_start: bool = True
    # Conteo por item, no un set: un jugador puede llevar dos componentes iguales, y puede
    # recomprar uno despues de combinarlo. Con un set lo primero se contaba doble y lo
    # segundo no se contaba nunca.
    _seen: dict[str, Counter[int]] = field(default_factory=dict)
    _last_time: float = 0.0
    _started: bool = False

    def reset(self) -> None:
        self.events.clear()
        self._seen.clear()
        self._last_time = 0.0
        self._started = False
        self.from_start = True

    def observe(self, match: Match) -> bool:
        """Anota lo nuevo. Devuelve True si hubo algun cambio."""
        if match.phase != "in_game":
            # Fuera de partida se limpia, para no mezclar dos partidas en el mismo histórico.
            if self._started:
                self.reset()
            return False
        now = match.game_time
        if self._started and now < self._last_time - CLOCK_REWIND:
            self.reset()  # el reloj retrocedió: es otra partida
        if not self._started:
            self._started = True
            self.from_start = now <= LATE_START
        self._last_time = now

        changed = False
        for side, players in (("me", [match.me] if match.me else []),
                              ("ally", match.allies), ("enemy", match.enemies)):
            for p in players:
                changed |= self._observe_player(p, side, now)
        return changed

    def _observe_player(self, p: Player, side: str, now: float) -> bool:
        pid = p.pid or f"{side}:{p.key}"
        actual = Counter(p.items)
        previo = self._seen.get(pid, Counter())
        nuevos: list[int] = []
        for item, n in sorted(actual.items()):
            nuevos += [item] * max(0, n - previo[item])
        # Se guarda el conteo actual (no el maximo historico): si un componente desaparece al
        # combinarse y mas tarde se vuelve a comprar, eso cuenta como compra nueva.
        self._seen[pid] = actual
        if not nuevos:
            return False
        self.events.extend(Purchase(at=now, pid=pid, champion=p.key, side=side, item=i)
                           for i in nuevos)
        return True
