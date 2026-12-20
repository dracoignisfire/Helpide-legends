"""Snapshot normalizado de la partida, independiente de la fuente."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..live.sources import RawSnapshot

if TYPE_CHECKING:
    from ..static_data import StaticData

ARAM_MODES = {"ARAM", "KIWI"}  # KIWI = ARAM: Mayhem
ARAM_QUEUES = {450, 2400}
MAYHEM_MODES, MAYHEM_QUEUES = {"KIWI"}, {2400}
# Grieta del Invocador: normales (ciega 430, draft 400, swiftplay/quickplay 480/490),
# clasificatorias (solo 420, flexible 440), Clash (700) y herramienta de practica (3140).
RIFT_MODES = {"CLASSIC", "PRACTICETOOL", "TUTORIAL"}
RIFT_QUEUES = {400, 410, 420, 430, 440, 480, 490, 700, 3140}
# Como se llama el rol en cada sitio. El Live Client y Match-V5 usan MIDDLE/BOTTOM/UTILITY; la
# seleccion de campeon de la LCU usa middle/bottom/utility en minuscula. Se normaliza aqui porque
# es el unico sitio por el que entran los datos.
ROLES = {"TOP": "top", "JUNGLE": "jungla", "MIDDLE": "medio", "BOTTOM": "tirador",
         "UTILITY": "soporte", "SUPPORT": "soporte", "MID": "medio", "ADC": "tirador",
         "BOT": "tirador", "AFLOAT": ""}


def role_of(value: Any) -> str:
    """El rol normalizado, o "" si el cliente no lo dice (en ARAM nunca lo dice)."""
    if not value:
        return ""
    return ROLES.get(str(value).strip().upper(), "")


@dataclass(frozen=True)
class Player:
    key: str
    items: tuple[int, ...] = ()
    # riotId del Live Client. En ARAM el mismo campeon puede estar en los dos equipos, asi que
    # el historico se indexa por esto y nunca por `key`.
    pid: str = ""
    # Rol asignado: solo existe en la Grieta ("top", "jungla", "medio", "tirador", "soporte").
    role: str = ""
    # Sus dos hechizos de invocador, con la clave de Data Dragon ("SummonerFlash"). Vacio
    # mientras el cliente no los publique (los enemigos en seleccion de campeon de ARAM).
    spells: tuple[str, ...] = ()


@dataclass
class Match:
    phase: str = "waiting"  # waiting | loading | champ_select | in_game | manual
    game_mode: str | None = None
    queue_id: int | None = None
    map_id: int | None = None
    me: Player | None = None
    allies: list[Player] = field(default_factory=list)
    enemies: list[Player] = field(default_factory=list)
    bench: list[str] = field(default_factory=list)
    game_time: float = 0.0
    game_id: str | None = None  # gameId de la LCU: el mismo de Match-V5

    @property
    def is_aram(self) -> bool:
        return self.game_mode in ARAM_MODES or self.queue_id in ARAM_QUEUES or self.map_id == 12

    @property
    def is_rift(self) -> bool:
        return (self.game_mode in RIFT_MODES or self.queue_id in RIFT_QUEUES
                or self.map_id == 11)

    @property
    def map_key(self) -> str:
        """En que mapa se juega: decide la tienda y si valen los multiplicadores de ARAM.

        El mapa manda sobre el modo y la cola porque es el dato que no miente: una cola nueva o
        un modo raro pueden no estar en las listas, pero `mapNumber` lo da el propio juego. Sin
        ninguno de los tres se asume ARAM, que es para lo que nacio la app.
        """
        if self.map_id == 11:
            return "rift"
        if self.map_id == 12:
            return "aram"
        return "rift" if self.is_rift and not self.is_aram else "aram"

    @property
    def is_mayhem(self) -> bool:
        return self.game_mode in MAYHEM_MODES or self.queue_id in MAYHEM_QUEUES

    def signature(self) -> tuple:
        return (self.phase, self.game_mode, self.queue_id, self.me,
                tuple(self.allies), tuple(self.enemies), tuple(self.bench))


def _spells(raw: Any, static: StaticData) -> tuple[str, ...]:
    """Los hechizos de invocador del Live Client, en claves de Data Dragon.

    Llegan como {"summonerSpellOne": {...}, "summonerSpellTwo": {...}} y de cada uno interesa
    `rawDisplayName` ("GeneratedTip_SummonerSpell_SummonerFlash_DisplayName"), que trae la clave
    dentro y no depende del idioma; `displayName` queda de respaldo.
    """
    if not isinstance(raw, dict):
        return ()
    out = []
    for slot in ("summonerSpellOne", "summonerSpellTwo"):
        datos = raw.get(slot)
        if not isinstance(datos, dict):
            continue
        sp = (static.spell_of(datos.get("rawDisplayName"))
              or static.spell_of(datos.get("rawDescription"))
              or static.spell_of(datos.get("displayName")))
        if sp is not None:
            out.append(sp.key)
    return tuple(out)


def _player(p: dict, static: StaticData) -> Player:
    key = static.champion_key(p.get("rawChampionName")) or static.champion_key(p.get("championName"))
    items = tuple(int(i["itemID"]) for i in (p.get("items") or []) if isinstance(i, dict) and i.get("itemID"))
    pid = str(p.get("riotId") or p.get("summonerName") or "")
    # El Live Client publica `position` en la Grieta y una cadena vacia en ARAM.
    return Player(key or str(p.get("championName") or "?"), items, pid,
                  role_of(p.get("position") or p.get("teamPosition")),
                  _spells(p.get("summonerSpells"), static))


def _from_live(raw: RawSnapshot, live: dict, players: list, static: StaticData) -> Match:
    me_id = str(live.get("activePlayerName") or "")

    def is_me(p: dict) -> bool:
        ids = {p.get("riotId"), p.get("summonerName"), f"{p.get('riotIdGameName')}#{p.get('riotIdTagLine')}"}
        return bool(me_id) and me_id in ids

    me_raw = next((p for p in players if is_me(p)), None)
    my_team = (me_raw or {}).get("team", "ORDER")
    game = live.get("gameData") or {}
    return Match(
        phase="in_game", game_mode=game.get("gameMode") or raw.lcu_game_mode, queue_id=raw.lcu_queue_id,
        map_id=game.get("mapNumber") or raw.lcu_map_id,
        game_id=str(raw.lcu_game_id) if raw.lcu_game_id else None,
        me=_player(me_raw, static) if me_raw else None,
        allies=[_player(p, static) for p in players if p.get("team") == my_team and p is not me_raw],
        enemies=[_player(p, static) for p in players if p.get("team") != my_team],
        game_time=float(game.get("gameTime") or 0.0),
    )


def _from_champ_select(raw: RawSnapshot, cs: dict, static: StaticData) -> Match:
    local = cs.get("localPlayerCellId")
    team = [m for m in (cs.get("myTeam") or []) if isinstance(m, dict)]
    me_raw = next((m for m in team if m.get("cellId") == local), None)

    def key(cid: Any) -> str | None:
        try:
            return static.champion_key(int(cid)) if cid else None
        except (TypeError, ValueError):
            return None

    def spells(m: dict) -> tuple[str, ...]:
        """spell1Id/spell2Id de la seleccion de campeon: enteros, no nombres."""
        out = []
        for campo in ("spell1Id", "spell2Id"):
            try:
                sp = static.spell_of(int(m.get(campo) or 0))
            except (TypeError, ValueError):
                sp = None
            if sp is not None:
                out.append(sp.key)
        return tuple(out)

    me_key = key((me_raw or {}).get("championId"))
    allies = [Player(k, role=role_of(m.get("assignedPosition")), spells=spells(m))
              for m in team if m is not me_raw and (k := key(m.get("championId")))]
    bench_raw = cs.get("benchChampions") or [{"championId": c} for c in (cs.get("benchChampionIds") or [])]
    bench = [k for b in bench_raw if isinstance(b, dict) and (k := key(b.get("championId")))]
    return Match(phase="champ_select", game_mode=raw.lcu_game_mode, queue_id=raw.lcu_queue_id,
                 map_id=raw.lcu_map_id,
                 me=Player(me_key, role=role_of((me_raw or {}).get("assignedPosition")),
                           spells=spells(me_raw or {}))
                 if me_key else None,
                 allies=allies, bench=bench)


def match_from_raw(raw: RawSnapshot, static: StaticData) -> Match:
    live = raw.live or {}
    players = live.get("allPlayers") or []
    if isinstance(players, list) and players:
        return _from_live(raw, live, players, static)
    if raw.lcu_phase == "ChampSelect":
        # Sin sesion (403, timeout o cambio de esquema) igual se reporta la fase: si cayera al
        # Match() de abajo la UI diria "esperando partida", que es indistinguible de no jugar.
        if isinstance(raw.champ_select, dict):
            return _from_champ_select(raw, raw.champ_select, static)
        return Match(phase="champ_select", game_mode=raw.lcu_game_mode,
                     queue_id=raw.lcu_queue_id, map_id=raw.lcu_map_id)
    if raw.lcu_phase in ("GameStart", "InProgress"):
        return Match(phase="loading", game_mode=raw.lcu_game_mode, queue_id=raw.lcu_queue_id,
                     map_id=raw.lcu_map_id)
    return Match()
