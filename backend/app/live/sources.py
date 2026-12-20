"""Fuentes en vivo, SOLO LECTURA. Solo depende de httpx + stdlib (lo reutiliza bridge/bridge.py)."""
from __future__ import annotations

import base64
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import httpx

LIVE_PORT = 2999
# El historial del cliente solo se consulta fuera de partida y como maximo cada tantos segundos:
# sirve para completar el win/loss de lo ya guardado, no hace falta a 1 Hz.
RECENT_EVERY = 30.0
# Lo unico que se guarda de las estadisticas finales de cada jugador. Es una lista blanca a
# proposito: el bloque `stats` de la LCU trae ~100 claves y el snapshot viaja por /api/ingest.
STAT_KEYS = (
    "win", "kills", "deaths", "assists", "champLevel", "goldEarned", "goldSpent",
    "totalDamageDealtToChampions", "physicalDamageDealtToChampions",
    "magicDamageDealtToChampions", "trueDamageDealtToChampions",
    "totalDamageTaken", "damageSelfMitigated", "totalHeal", "totalUnitsHealed",
    "totalHealsOnTeammates", "totalDamageShieldedOnTeammates",
    "timeCCingOthers", "totalTimeCrowdControlDealt", "visionScore", "totalMinionsKilled",
    "largestKillingSpree", "largestMultiKill",
    "item0", "item1", "item2", "item3", "item4", "item5", "item6",
)
NOT_IN_GAME = frozenset({"None", "Lobby", "Matchmaking", "ReadyCheck", "ChampSelect",
                         "WaitingForStats", "PreEndOfGame", "EndOfGame", "TerminatedInError"})


@dataclass
class RawSnapshot:
    lcu_phase: str | None = None
    lcu_queue_id: int | None = None
    lcu_game_mode: str | None = None
    lcu_game_id: int | None = None
    # El mapa, que en seleccion de campeon es el unico sitio de donde sale: ahi el Live Client
    # (puerto 2999) todavia no existe y `mapNumber` no esta disponible.
    lcu_map_id: int | None = None
    champ_select: dict | None = None
    live: dict | None = None
    # [(gameId, gano)] de las ultimas partidas, para completar resultados ya guardados
    lcu_results: list | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RawSnapshot:
        return cls(**{f.name: data.get(f.name) for f in fields(cls)})


def read_lockfile(path: str) -> tuple[int, str] | None:
    """Formato: LeagueClient:<pid>:<puerto>:<contrasena>:https"""
    try:
        with Path(path).open(encoding="utf-8") as fh:
            parts = fh.read().strip().split(":")
        return int(parts[2]), parts[3]
    except (OSError, IndexError, ValueError):
        return None


def trim_game(g: Any) -> dict | None:
    """Una partida de la LCU recortada a lo que el analisis necesita.

    El puuid no se copia: para cruzar los jugadores basta el campeon y el equipo, que es lo que
    ya guarda el historial propio.
    """
    if not isinstance(g, dict) or not isinstance(gid := g.get("gameId"), int):
        return None
    parts = []
    for p in g.get("participants") or []:
        if not isinstance(p, dict):
            continue
        # La LCU anida las estadisticas en `stats`; Match-V5 las pone planas en el participante.
        # Se leen de donde esten para no depender de cual de los dos esquemas devuelva el cliente.
        crudo = p.get("stats")
        st: dict = crudo if isinstance(crudo, dict) else p
        parts.append({"participantId": p.get("participantId"), "championId": p.get("championId"),
                      "championName": p.get("championName"), "teamId": p.get("teamId"),
                      "stats": {k: st[k] for k in STAT_KEYS if k in st}})
    ids = []
    for i in g.get("participantIdentities") or []:
        if not isinstance(i, dict):
            continue
        jugador = i.get("player")
        pl: dict = jugador if isinstance(jugador, dict) else {}
        ids.append({"participantId": i.get("participantId"),
                    "gameName": pl.get("gameName"), "tagLine": pl.get("tagLine"),
                    "summonerName": pl.get("summonerName")})
    # Match-V5 no trae participantIdentities: el riotId va en el propio participante.
    if not ids:
        ids = [{"participantId": p.get("participantId"), "gameName": p.get("riotIdGameName"),
                "tagLine": p.get("riotIdTagline") or p.get("riotIdTagLine"),
                "summonerName": p.get("summonerName")}
               for p in g.get("participants") or [] if isinstance(p, dict)]
    return {"gameId": gid, "gameCreation": g.get("gameCreation"),
            "gameDuration": g.get("gameDuration"), "gameMode": g.get("gameMode"),
            "queueId": g.get("queueId"), "mapId": g.get("mapId"),
            "participants": parts, "participantIdentities": ids}


class DirectSource:
    def __init__(self, host: str, lockfile_path: str, timeout: float = 1.5,
                 client: httpx.AsyncClient | None = None) -> None:
        self.host = host
        self.lockfile_path = lockfile_path
        # verify=False: Riot firma la LCU con un certificado propio.
        self.client = client or httpx.AsyncClient(verify=False, timeout=timeout)
        self._recent_at = 0.0

    async def _get(self, url: str, headers: dict | None = None) -> Any:
        resp = await self.client.get(url, headers=headers)
        return resp.json() if resp.status_code == 200 else None

    async def fetch(self) -> RawSnapshot:
        snap = RawSnapshot()
        lock = read_lockfile(self.lockfile_path)
        if lock:
            port, password = lock
            token = base64.b64encode(f"riot:{password}".encode()).decode()
            # La LCU exige Host: 127.0.0.1:<puerto> (se protege de DNS rebinding) y devuelve 403
            # a cualquier otro valor, aunque las credenciales esten bien. Al entrar por
            # host.docker.internal httpx pondria ese nombre, asi que hay que forzarlo.
            headers = {"Authorization": f"Basic {token}", "Host": f"127.0.0.1:{port}"}
            base = f"https://{self.host}:{port}"
            try:
                phase = await self._get(f"{base}/lol-gameflow/v1/gameflow-phase", headers)
                snap.lcu_phase = phase if isinstance(phase, str) else None
                session = await self._get(f"{base}/lol-gameflow/v1/session", headers)
                if isinstance(session, dict):
                    game_data = session.get("gameData") or {}
                    queue = game_data.get("queue") or {}
                    snap.lcu_queue_id = queue.get("id")
                    snap.lcu_game_mode = queue.get("gameMode")
                    mapa = (session.get("map") or {}).get("id") or queue.get("mapId")
                    snap.lcu_map_id = int(mapa) if isinstance(mapa, int) else None
                    gid = game_data.get("gameId")
                    snap.lcu_game_id = int(gid) if isinstance(gid, int) and gid > 0 else None
                if snap.lcu_phase == "ChampSelect":
                    snap.champ_select = await self._get(f"{base}/lol-champ-select/v1/session", headers)
                if snap.lcu_phase in NOT_IN_GAME and time.monotonic() - self._recent_at > RECENT_EVERY:
                    self._recent_at = time.monotonic()
                    snap.lcu_results = await self._recent_results(base, headers)
            except (httpx.HTTPError, ValueError):
                pass
        try:
            base = f"https://{self.host}:{LIVE_PORT}/liveclientdata"
            players = await self._get(f"{base}/playerlist")
            if isinstance(players, list) and players:
                name = await self._get(f"{base}/activeplayername")
                game = await self._get(f"{base}/gamestats")
                snap.live = {"activePlayerName": name if isinstance(name, str) else "",
                             "allPlayers": players, "gameData": game if isinstance(game, dict) else {}}
        except (httpx.HTTPError, ValueError):
            pass
        return snap

    async def game_detail(self, game_id: str) -> dict | None:
        """Las estadisticas finales de UNA partida ya jugada, del historial del propio cliente.

        Es el mismo GET de solo lectura que el resto: /lol-match-history/v1/games/<id>. Solo se
        pide para partidas que ya estan en el historial propio y a las que todavia les falta el
        resumen, asi que es una vez por partida y nunca durante el juego.
        """
        lock = read_lockfile(self.lockfile_path)
        if lock is None or not game_id.isdigit():
            return None
        port, password = lock
        token = base64.b64encode(f"riot:{password}".encode()).decode()
        headers = {"Authorization": f"Basic {token}", "Host": f"127.0.0.1:{port}"}
        try:
            data = await self._get(f"https://{self.host}:{port}/lol-match-history/v1/games/{game_id}",
                                   headers)
        except (httpx.HTTPError, ValueError):
            return None
        return trim_game(data)

    async def _recent_results(self, base: str, headers: dict) -> list | None:
        """[(gameId, gano)] de las ultimas partidas segun el propio cliente."""
        data = await self._get(
            f"{base}/lol-match-history/v1/products/lol/current-summoner/matches"
            "?begIndex=0&endIndex=20", headers)
        games = ((data or {}).get("games") or {}).get("games") if isinstance(data, dict) else None
        if not isinstance(games, list):
            return None
        out = []
        for g in games:
            gid = g.get("gameId") if isinstance(g, dict) else None
            parts = g.get("participants") or [] if isinstance(g, dict) else []
            win = (parts[0].get("stats") or {}).get("win") if parts else None
            if isinstance(gid, int) and isinstance(win, bool):
                out.append([gid, win])
        return out or None

    async def aclose(self) -> None:
        await self.client.aclose()


class PushSource:
    """Recibe snapshots del puente nativo via POST /api/ingest."""

    def __init__(self, max_age: float = 5.0) -> None:
        self._raw, self._at, self.max_age = RawSnapshot(), 0.0, max_age

    def push(self, raw: RawSnapshot) -> None:
        self._raw, self._at = raw, time.monotonic()

    async def fetch(self) -> RawSnapshot:
        return self._raw if time.monotonic() - self._at <= self.max_age else RawSnapshot()

    async def aclose(self) -> None:
        return None


def _spell(key: str) -> dict:
    """Como publica el Live Client un hechizo: el nombre crudo trae la clave y no es traducible."""
    return {"displayName": key, "rawDisplayName": f"GeneratedTip_SummonerSpell_{key}_DisplayName",
            "rawDescription": f"GeneratedTip_SummonerSpell_{key}_Description"}


def _demo(riot_id: str, key: str, team: str, spells: tuple[str, str] = ("SummonerFlash", "SummonerSnowball")) -> dict:
    return {"riotId": riot_id, "summonerName": riot_id, "championName": key,
            "rawChampionName": f"game_character_displayname_{key}", "team": team, "items": [],
            "summonerSpells": {"summonerSpellOne": _spell(spells[0]),
                               "summonerSpellTwo": _spell(spells[1])}}


DEMO_LIVE = {
    "activePlayerName": "Tu#DEMO",
    "gameData": {"gameMode": "ARAM", "mapNumber": 12, "gameTime": 30.0},
    "allPlayers": [
        _demo("Tu#DEMO", "Sett", "ORDER"), _demo("A1#A", "Lux", "ORDER"),
        _demo("A2#A", "Sona", "ORDER", ("SummonerHeal", "SummonerSnowball")),
        _demo("A3#A", "Ezreal", "ORDER"), _demo("A4#A", "Ziggs", "ORDER"),
        _demo("R1#B", "Soraka", "CHAOS", ("SummonerBarrier", "SummonerSnowball")),
        _demo("R2#B", "Darius", "CHAOS"), _demo("R3#B", "Malphite", "CHAOS"),
        _demo("R4#B", "Brand", "CHAOS", ("SummonerDot", "SummonerSnowball")),
        _demo("R5#B", "Caitlyn", "CHAOS", ("SummonerHeal", "SummonerFlash")),
    ],
}


class DemoSource:
    async def fetch(self) -> RawSnapshot:
        return RawSnapshot(lcu_phase="InProgress", lcu_queue_id=450, lcu_game_mode="ARAM",
                           lcu_map_id=12, live=DEMO_LIVE)

    async def aclose(self) -> None:
        return None


def make_source(cfg: Any) -> DirectSource | PushSource | DemoSource:
    if cfg.live_source == "push":
        return PushSource()
    if cfg.live_source == "demo":
        return DemoSource()
    return DirectSource(cfg.live_host, cfg.lockfile_path)
