"""Historial de partidas jugadas: /cache/games.sqlite.

Separado de stats.sqlite a proposito. Esa base son datos de Match-V5 que el crawler puede volver
a bajar; esta son TUS partidas observadas en vivo y no hay forma de recuperarlas.

El id de partida sale del `gameId` de la LCU, que es el mismo de Match-V5 (LA1_<gameId>). Si no
esta disponible se sintetiza con la hora de la primera observacion, para que igual se guarde.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .engine.timeline import Timeline, player_name
from .postgame import PostGame
from .static_data import StaticData

log = logging.getLogger(__name__)

SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS game (
  id           TEXT    PRIMARY KEY,
  queue        INTEGER,
  game_mode    TEXT,
  my_champion  TEXT,
  my_pid       TEXT,
  mode_chosen  TEXT,
  from_start   INTEGER NOT NULL DEFAULT 1,
  started_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  win          INTEGER
);
CREATE INDEX IF NOT EXISTS game_recent ON game(started_at DESC);

CREATE TABLE IF NOT EXISTS game_participant (
  game_id   TEXT    NOT NULL,
  pid       TEXT    NOT NULL,
  champion  TEXT    NOT NULL,
  side      TEXT    NOT NULL,
  PRIMARY KEY (game_id, pid)
);

-- El marcador final que publica el cliente al terminar. Va aparte de `game` porque llega
-- despues (y puede no llegar nunca: el cliente solo guarda las ultimas partidas), asi que su
-- ausencia es justo lo que marca una partida como no analizable.
CREATE TABLE IF NOT EXISTS game_postgame (
  game_id     TEXT    PRIMARY KEY,
  version     INTEGER NOT NULL,
  captured_at INTEGER NOT NULL,
  payload     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS game_purchase (
  game_id   TEXT    NOT NULL,
  seq       INTEGER NOT NULL,
  at        REAL    NOT NULL,
  pid       TEXT    NOT NULL,
  champion  TEXT    NOT NULL,
  side      TEXT    NOT NULL,
  item      INTEGER NOT NULL,
  PRIMARY KEY (game_id, seq)
);
"""


@dataclass(frozen=True)
class GameKey:
    """Lo que identifica y describe una partida guardada."""

    id: str
    queue: int | None = None
    game_mode: str | None = None
    my_champion: str | None = None
    my_pid: str | None = None
    mode_chosen: str | None = None


class History:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(self.path, timeout=10)
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(SCHEMA)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # --- escritura ---

    def save(self, key: GameKey, timeline: Timeline, participants: list[tuple[str, str, str]]) -> None:
        """Guarda (o reemplaza) la partida. Se llama cada vez que aparecen compras nuevas.

        Las compras se reescriben completas: son unas decenas por partida, no vale la pena
        llevar un delta y arriesgar que queden a medias.
        """
        now = int(time.time())
        try:
            with self.conn as conn:
                row = conn.execute("SELECT started_at FROM game WHERE id = ?", (key.id,)).fetchone()
                started = int(row["started_at"]) if row else now
                conn.execute(
                    "INSERT INTO game (id, queue, game_mode, my_champion, my_pid, mode_chosen,"
                    " from_start, started_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(id) DO UPDATE SET queue=excluded.queue, game_mode=excluded.game_mode,"
                    " my_champion=excluded.my_champion, my_pid=excluded.my_pid,"
                    " mode_chosen=excluded.mode_chosen, from_start=excluded.from_start,"
                    " updated_at=excluded.updated_at",
                    (key.id, key.queue, key.game_mode, key.my_champion, key.my_pid, key.mode_chosen,
                     int(timeline.from_start), started, now))
                conn.executemany(
                    "INSERT OR REPLACE INTO game_participant (game_id, pid, champion, side)"
                    " VALUES (?,?,?,?)",
                    [(key.id, pid, champ, side) for pid, champ, side in participants])
                conn.execute("DELETE FROM game_purchase WHERE game_id = ?", (key.id,))
                conn.executemany(
                    "INSERT INTO game_purchase (game_id, seq, at, pid, champion, side, item)"
                    " VALUES (?,?,?,?,?,?,?)",
                    [(key.id, i, e.at, e.pid, e.champion, e.side, e.item)
                     for i, e in enumerate(timeline.events)])
        except sqlite3.Error as exc:
            log.warning("No se pudo guardar la partida %s: %s", key.id, exc)

    def set_results(self, results: dict[str, bool]) -> int:
        """Completa el win/loss de las partidas que lo tengan en blanco. Devuelve cuántas cambió."""
        if not results:
            return 0
        try:
            with self.conn as conn:
                cur = conn.executemany(
                    "UPDATE game SET win = ? WHERE id = ? AND win IS NULL",
                    [(int(win), gid) for gid, win in results.items()])
                return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
        except sqlite3.Error as exc:
            log.warning("No se pudo guardar el resultado: %s", exc)
            return 0

    def save_postgame(self, game_id: str, pg: PostGame) -> None:
        """Guarda el marcador final. Se reemplaza si ya estaba: el cliente es la fuente."""
        try:
            with self.conn as conn:
                conn.execute(
                    "INSERT INTO game_postgame (game_id, version, captured_at, payload)"
                    " VALUES (?,?,?,?) ON CONFLICT(game_id) DO UPDATE SET version=excluded.version,"
                    " captured_at=excluded.captured_at, payload=excluded.payload",
                    (game_id, pg.version, int(time.time()), pg.to_json()))
        except sqlite3.Error as exc:
            log.warning("No se pudo guardar el marcador de %s: %s", game_id, exc)

    def pending_postgame(self, ids: list[str]) -> list[str]:
        """De esos ids, los que estan en el historial y todavia no tienen marcador final."""
        if not ids:
            return []
        marcas = ",".join("?" * len(ids))
        try:
            rows = self.conn.execute(
                f"SELECT g.id FROM game g LEFT JOIN game_postgame pg ON pg.game_id = g.id"
                f" WHERE g.id IN ({marcas}) AND pg.game_id IS NULL"
                " ORDER BY g.started_at DESC", ids).fetchall()
        except sqlite3.Error as exc:
            log.warning("No se pudo mirar que partidas faltan: %s", exc)
            return []
        return [r["id"] for r in rows]

    # --- lectura ---

    def postgame(self, game_id: str) -> PostGame | None:
        try:
            row = self.conn.execute(
                "SELECT payload FROM game_postgame WHERE game_id = ?", (game_id,)).fetchone()
        except sqlite3.Error as exc:
            log.warning("No se pudo leer el marcador de %s: %s", game_id, exc)
            return None
        return PostGame.from_json(game_id, row["payload"]) if row else None

    def games(self, limit: int = 30) -> list[dict]:
        try:
            rows = self.conn.execute(
                "SELECT g.*, (SELECT COUNT(*) FROM game_purchase p WHERE p.game_id = g.id) AS purchases,"
                " (SELECT COUNT(*) FROM game_postgame pg WHERE pg.game_id = g.id) AS analyzed"
                " FROM game g ORDER BY g.started_at DESC LIMIT ?", (limit,)).fetchall()
        except sqlite3.Error as exc:
            log.warning("No se pudo leer el historial: %s", exc)
            return []
        return [{"id": r["id"], "queue": r["queue"], "gameMode": r["game_mode"],
                 "myChampion": r["my_champion"], "modeChosen": r["mode_chosen"],
                 "fromStart": bool(r["from_start"]), "startedAt": r["started_at"],
                 "win": None if r["win"] is None else bool(r["win"]),
                 # Sin marcador final la partida sale etiquetada: el analisis no se puede hacer.
                 "analyzed": bool(r["analyzed"]),
                 "purchases": r["purchases"]} for r in rows]

    def describe(self, game_id: str, static: StaticData) -> dict | None:
        """La partida con los ítems y campeones ya resueltos a nombre e imagen, lista para la UI.

        Los consumibles se guardan pero se filtran acá: en la base conviene tener el dato crudo.
        """
        data = self.game(game_id)
        if data is None:
            return None
        compras = []
        for row in data["purchases"]:
            ref = static.refs.get(int(row["item"]))
            # Sin ref no es una compra de build: `refs` tiene todo lo comprable del mapa 12, asi
            # que lo que falte es un abalorio o un consumible que no sale en la tienda (el 220013
            # que aparecia como id crudo son las Porogalletas).
            if ref is None or ref.is_consumable:
                continue
            champ = static.champions.get(row["champion"])
            compras.append({**row,
                            "itemName": ref.name,
                            "itemImage": ref.image,
                            "isComponent": not ref.is_final,
                            "championName": champ.name if champ else row["champion"],
                            "playerName": player_name(str(row["pid"]))})
        data["purchases"] = compras
        # Los nombres de los invocadores: los trae el Live Client en el riotId y son los mismos
        # que se ven en el marcador de la partida, asi que se pueden ensenar.
        data["participants"] = [{**pt, "playerName": player_name(str(pt["pid"])),
                                 "championName": (c.name if (c := static.champions.get(pt["champion"]))
                                                  else pt["champion"])}
                                for pt in data["participants"]]
        return data

    def game(self, game_id: str) -> dict | None:
        try:
            row = self.conn.execute("SELECT * FROM game WHERE id = ?", (game_id,)).fetchone()
            if row is None:
                return None
            purchases = self.conn.execute(
                "SELECT at, pid, champion, side, item FROM game_purchase WHERE game_id = ? ORDER BY seq",
                (game_id,)).fetchall()
            parts = self.conn.execute(
                "SELECT pid, champion, side FROM game_participant WHERE game_id = ?",
                (game_id,)).fetchall()
        except sqlite3.Error as exc:
            log.warning("No se pudo leer la partida %s: %s", game_id, exc)
            return None
        return {
            "id": row["id"], "queue": row["queue"], "gameMode": row["game_mode"],
            "myChampion": row["my_champion"], "myPid": row["my_pid"],
            "modeChosen": row["mode_chosen"], "fromStart": bool(row["from_start"]),
            "startedAt": row["started_at"],
            "win": None if row["win"] is None else bool(row["win"]),
            "participants": [{"pid": p["pid"], "champion": p["champion"], "side": p["side"]}
                             for p in parts],
            "purchases": [{"at": p["at"], "pid": p["pid"], "champion": p["champion"],
                           "side": p["side"], "item": p["item"]} for p in purchases],
        }
