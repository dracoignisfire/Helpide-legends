"""Fuentes en vivo, SOLO LECTURA. Solo depende de httpx + stdlib (lo reutiliza bridge/bridge.py)."""
from __future__ import annotations

import base64
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

import httpx

LIVE_PORT = 2999


@dataclass
class RawSnapshot:
    lcu_phase: str | None = None
    lcu_queue_id: int | None = None
    lcu_game_mode: str | None = None
    champ_select: dict | None = None
    live: dict | None = None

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


class DirectSource:
    def __init__(self, host: str, lockfile_path: str, timeout: float = 1.5,
                 client: httpx.AsyncClient | None = None) -> None:
        self.host = host
        self.lockfile_path = lockfile_path
        # verify=False: Riot firma la LCU con un certificado propio.
        self.client = client or httpx.AsyncClient(verify=False, timeout=timeout)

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
                    queue = (session.get("gameData") or {}).get("queue") or {}
                    snap.lcu_queue_id = queue.get("id")
                    snap.lcu_game_mode = queue.get("gameMode")
                if snap.lcu_phase == "ChampSelect":
                    snap.champ_select = await self._get(f"{base}/lol-champ-select/v1/session", headers)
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


def _demo(riot_id: str, key: str, team: str) -> dict:
    return {"riotId": riot_id, "summonerName": riot_id, "championName": key,
            "rawChampionName": f"game_character_displayname_{key}", "team": team, "items": []}


DEMO_LIVE = {
    "activePlayerName": "Tu#DEMO",
    "gameData": {"gameMode": "ARAM", "mapNumber": 12, "gameTime": 30.0},
    "allPlayers": [
        _demo("Tu#DEMO", "Sett", "ORDER"), _demo("A1#A", "Lux", "ORDER"), _demo("A2#A", "Sona", "ORDER"),
        _demo("A3#A", "Ezreal", "ORDER"), _demo("A4#A", "Ziggs", "ORDER"),
        _demo("R1#B", "Soraka", "CHAOS"), _demo("R2#B", "Darius", "CHAOS"), _demo("R3#B", "Malphite", "CHAOS"),
        _demo("R4#B", "Brand", "CHAOS"), _demo("R5#B", "Caitlyn", "CHAOS"),
    ],
}


class DemoSource:
    async def fetch(self) -> RawSnapshot:
        return RawSnapshot(lcu_phase="InProgress", lcu_queue_id=450, lcu_game_mode="ARAM", live=DEMO_LIVE)

    async def aclose(self) -> None:
        return None


def make_source(cfg: Any) -> DirectSource | PushSource | DemoSource:
    if cfg.live_source == "push":
        return PushSource()
    if cfg.live_source == "demo":
        return DemoSource()
    return DirectSource(cfg.live_host, cfg.lockfile_path)
