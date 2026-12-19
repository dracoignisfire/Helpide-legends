"""Estadisticas FINALES de una partida ya jugada, leidas del historial del propio cliente.

Es el dato que le faltaba a la app para poder decir por que se gano o se perdio: durante la
partida solo se ve quien lleva que item, y al terminar la LCU publica el marcador completo
(bajas, oro, dano hecho y recibido, curacion, control) de los diez jugadores.

Se guarda tal cual en games.sqlite y el ANALISIS se calcula al leer, no al guardar: asi una
mejora del motor tambien mejora el resumen de las partidas viejas.

Nada de esto sale de leer memoria ni de la API de Riot: es el mismo GET de solo lectura a la
LCU con el que ya se completaba el win/loss.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from .static_data import StaticData

# Version del formato guardado. Si algun dia se capturan mas campos, las partidas viejas siguen
# teniendo los suyos y la UI puede decir que les falta lo nuevo en vez de mentir con ceros.
POSTGAME_VERSION = 1


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


@dataclass(frozen=True)
class Line:
    """Un jugador al terminar la partida."""

    champion: str          # clave de Data Dragon; "" si el parche no lo conoce
    team: int              # 100 | 200, como lo da el cliente
    win: bool
    name: str = ""         # riotId si el cliente lo publica
    kills: int = 0
    deaths: int = 0
    assists: int = 0
    level: int = 0
    gold: int = 0
    gold_spent: int = 0
    damage: int = 0        # a campeones
    physical: int = 0
    magic: int = 0
    true_damage: int = 0
    taken: int = 0
    mitigated: int = 0
    heal: int = 0          # curacion total, incluida la propia
    heal_allies: int = 0   # solo a aliados; 0 si el cliente no lo publica
    shielded: int = 0      # escudos a aliados; 0 si el cliente no lo publica
    cc: float = 0.0        # segundos controlando rivales
    minions: int = 0
    spree: int = 0
    items: tuple[int, ...] = ()

    @property
    def kda(self) -> float:
        return (self.kills + self.assists) / max(1, self.deaths)


@dataclass(frozen=True)
class PostGame:
    """El marcador final completo de una partida."""

    game_id: str
    version: int = POSTGAME_VERSION
    queue: int | None = None
    game_mode: str | None = None
    duration: int = 0          # segundos
    created: int = 0           # epoch ms, como lo da el cliente
    lines: tuple[Line, ...] = ()

    @property
    def minutes(self) -> float:
        return max(self.duration, 1) / 60.0

    def mine(self, champion: str | None, pid: str | None) -> Line | None:
        """Mi fila. El riotId manda; si no lo hay, el campeon que guardo el historial propio.

        En ARAM el mismo campeon puede estar en los dos equipos, asi que por campeon solo se
        acepta cuando hay uno solo con esa clave.
        """
        if pid:
            exacto = [ln for ln in self.lines if ln.name and ln.name == pid]
            if len(exacto) == 1:
                return exacto[0]
        if champion:
            calce = [ln for ln in self.lines if ln.champion == champion]
            if len(calce) == 1:
                return calce[0]
        return None

    def sides(self, line: Line) -> tuple[list[Line], list[Line]]:
        """(mi equipo, incluido yo | el equipo rival), visto desde `line`."""
        return ([ln for ln in self.lines if ln.team == line.team],
                [ln for ln in self.lines if ln.team != line.team])

    def to_json(self) -> str:
        return json.dumps({"version": self.version, "queue": self.queue,
                           "gameMode": self.game_mode, "duration": self.duration,
                           "created": self.created,
                           "lines": [asdict(ln) for ln in self.lines]})

    @classmethod
    def from_json(cls, game_id: str, text: str) -> PostGame | None:
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        campos = {f.name for f in fields(Line)} - {"items"}
        lineas = []
        for row in data.get("lines") or []:
            if not isinstance(row, dict):
                continue
            kw = {k: v for k, v in row.items() if k in campos}
            lineas.append(Line(items=tuple(_int(i) for i in (row.get("items") or ())), **kw))
        return cls(game_id=game_id, version=_int(data.get("version")), queue=data.get("queue"),
                   game_mode=data.get("gameMode"), duration=_int(data.get("duration")),
                   created=_int(data.get("created")), lines=tuple(lineas))


def _name_of(ident: dict) -> str:
    game_name, tag = ident.get("gameName"), ident.get("tagLine")
    if game_name and tag:
        return f"{game_name}#{tag}"
    return str(ident.get("summonerName") or "")


def parse_game(raw: dict, static: StaticData) -> PostGame | None:
    """Una partida recortada por `sources.trim_game` -> PostGame. None si no es utilizable.

    Se exige al menos una fila con dano o bajas: un remake o un bloque sin `stats` no sirve para
    analizar nada, y es mejor dejar la partida marcada como no analizable que guardar un
    marcador de ceros que parezca real.
    """
    if not isinstance(raw, dict) or not raw.get("gameId"):
        return None
    nombres = {_int(i.get("participantId")): _name_of(i)
               for i in raw.get("participantIdentities") or [] if isinstance(i, dict)}
    lineas = []
    for p in raw.get("participants") or []:
        if not isinstance(p, dict):
            continue
        crudo = p.get("stats")
        st: dict = crudo if isinstance(crudo, dict) else {}
        key = static.champion_key(p.get("championId")) or static.champion_key(p.get("championName"))
        items = tuple(iid for i in range(7) if (iid := _int(st.get(f"item{i}"))) > 0)
        lineas.append(Line(
            champion=key or "", team=_int(p.get("teamId")), win=bool(st.get("win")),
            name=nombres.get(_int(p.get("participantId")), ""),
            kills=_int(st.get("kills")), deaths=_int(st.get("deaths")),
            assists=_int(st.get("assists")), level=_int(st.get("champLevel")),
            gold=_int(st.get("goldEarned")), gold_spent=_int(st.get("goldSpent")),
            damage=_int(st.get("totalDamageDealtToChampions")),
            physical=_int(st.get("physicalDamageDealtToChampions")),
            magic=_int(st.get("magicDamageDealtToChampions")),
            true_damage=_int(st.get("trueDamageDealtToChampions")),
            taken=_int(st.get("totalDamageTaken")), mitigated=_int(st.get("damageSelfMitigated")),
            heal=_int(st.get("totalHeal")), heal_allies=_int(st.get("totalHealsOnTeammates")),
            shielded=_int(st.get("totalDamageShieldedOnTeammates")),
            cc=_float(st.get("timeCCingOthers")), minions=_int(st.get("totalMinionsKilled")),
            spree=_int(st.get("largestKillingSpree")), items=items))
    if not any(ln.damage or ln.kills for ln in lineas):
        return None
    return PostGame(game_id=str(raw["gameId"]), queue=raw.get("queueId"),
                    game_mode=raw.get("gameMode"), duration=_int(raw.get("gameDuration")),
                    created=_int(raw.get("gameCreation")), lines=tuple(lineas))


@dataclass
class Totals:
    """Lo mismo que una fila pero sumado por equipo, para poder comparar los dos lados."""

    kills: int = 0
    deaths: int = 0
    assists: int = 0
    gold: int = 0
    damage: int = 0
    physical: int = 0
    magic: int = 0
    true_damage: int = 0
    taken: int = 0
    mitigated: int = 0
    heal: int = 0
    heal_allies: int = 0
    shielded: int = 0
    cc: float = 0.0
    size: int = 0
    champions: list[str] = field(default_factory=list)

    @property
    def physical_share(self) -> float:
        """Que parte del dano a campeones de este equipo fue fisico.

        Es el dato REAL de la partida, no el perfil estimado: con esto se puede decir si las
        resistencias que se compraron eran las que tocaba.
        """
        total = self.physical + self.magic + self.true_damage
        return self.physical / total if total > 0 else 0.5


def totals(lines: list[Line] | tuple[Line, ...]) -> Totals:
    t = Totals()
    for ln in lines:
        t.kills += ln.kills
        t.deaths += ln.deaths
        t.assists += ln.assists
        t.gold += ln.gold
        t.damage += ln.damage
        t.physical += ln.physical
        t.magic += ln.magic
        t.true_damage += ln.true_damage
        t.taken += ln.taken
        t.mitigated += ln.mitigated
        t.heal += ln.heal
        t.heal_allies += ln.heal_allies
        t.shielded += ln.shielded
        t.cc += ln.cc
        t.size += 1
        t.champions.append(ln.champion)
    return t
