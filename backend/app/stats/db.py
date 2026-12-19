"""SQLite de la fase 2: partidas crudas, frontera del crawler y priors agregados.

Una sola base en /cache/stats.sqlite. Las tablas crudas se llenan con el crawler; `prior` y
`champion_stat` se recalculan a partir de ellas (`aggregate`), asi que se pueden borrar sin perder nada.
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..engine.match import ARAM_QUEUES, RIFT_QUEUES

# Las colas vienen de engine/match.py a proposito: tenerlas dos veces garantiza que un dia el
# crawler baje una cola que el motor no reconoce, o al reves.
QUEUES_BY_MAP = {"aram": tuple(sorted(ARAM_QUEUES)), "rift": tuple(sorted(RIFT_QUEUES))}
WANTED_QUEUES = QUEUES_BY_MAP["aram"] + QUEUES_BY_MAP["rift"]
_PATCH = re.compile(r"^(\d+)\.(\d+)")

SCHEMA = """
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS match (
  id          TEXT    PRIMARY KEY,
  patch       TEXT    NOT NULL,
  queue       INTEGER NOT NULL,
  duration    INTEGER NOT NULL,
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS match_patch ON match(patch, queue);

CREATE TABLE IF NOT EXISTS participant (
  match_id  TEXT    NOT NULL,
  puuid     TEXT    NOT NULL,
  team      INTEGER NOT NULL,
  champion  TEXT    NOT NULL,
  items     TEXT    NOT NULL,
  win       INTEGER NOT NULL,
  PRIMARY KEY (match_id, puuid)
);
CREATE INDEX IF NOT EXISTS participant_champion ON participant(champion);

-- frontera del BFS: puuids por visitar
CREATE TABLE IF NOT EXISTS crawl_queue (
  puuid TEXT PRIMARY KEY,
  done  INTEGER NOT NULL DEFAULT 0
);

-- partidas por campeon y condicion, para poder calcular pick rate
CREATE TABLE IF NOT EXISTS champion_stat (
  patch     TEXT    NOT NULL,
  champion  TEXT    NOT NULL,
  cond      TEXT    NOT NULL,
  matches   INTEGER NOT NULL,
  wins      INTEGER NOT NULL,
  PRIMARY KEY (patch, champion, cond)
);

CREATE TABLE IF NOT EXISTS prior (
  patch     TEXT    NOT NULL,
  champion  TEXT    NOT NULL,
  item      INTEGER NOT NULL,
  cond      TEXT    NOT NULL,
  picks     INTEGER NOT NULL,
  wins      INTEGER NOT NULL,
  PRIMARY KEY (patch, champion, item, cond)
);
CREATE INDEX IF NOT EXISTS prior_lookup ON prior(patch, champion, cond);
"""


def patch_key(game_version: str) -> str:
    """'16.23.586.1234' -> '16.23'."""
    m = _PATCH.match(game_version or "")
    return f"{m.group(1)}.{m.group(2)}" if m else "0.0"


def connect(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


@dataclass(frozen=True)
class ParsedParticipant:
    puuid: str
    team: int
    champion: str
    items: tuple[int, ...]
    win: bool


@dataclass(frozen=True)
class ParsedMatch:
    id: str
    patch: str
    queue: int
    duration: int
    created_at: int
    participants: tuple[ParsedParticipant, ...]


def parse_match(raw: dict) -> ParsedMatch | None:
    """Match-V5 -> ParsedMatch. Devuelve None si no es ARAM o viene incompleta."""
    info = raw.get("info") or {}
    meta = raw.get("metadata") or {}
    match_id = str(meta.get("matchId") or "")
    queue = info.get("queueId")
    parts = info.get("participants") or []
    if not match_id or queue not in WANTED_QUEUES or len(parts) != 10:
        return None
    out = []
    for p in parts:
        champ = p.get("championName")
        puuid = p.get("puuid")
        if not champ or not puuid:
            return None
        items = tuple(int(p.get(f"item{i}") or 0) for i in range(7))
        out.append(ParsedParticipant(puuid=str(puuid), team=int(p.get("teamId") or 0),
                                     champion=str(champ), items=tuple(i for i in items if i),
                                     win=bool(p.get("win"))))
    return ParsedMatch(id=match_id, patch=patch_key(str(info.get("gameVersion") or "")),
                       queue=int(queue), duration=int(info.get("gameDuration") or 0),
                       created_at=int(info.get("gameCreation") or 0), participants=tuple(out))


def save_match(conn: sqlite3.Connection, m: ParsedMatch) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO match (id, patch, queue, duration, created_at) "
                     "VALUES (?, ?, ?, ?, ?)", (m.id, m.patch, m.queue, m.duration, m.created_at))
        conn.executemany(
            "INSERT OR REPLACE INTO participant (match_id, puuid, team, champion, items, win) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(m.id, p.puuid, p.team, p.champion, json.dumps(list(p.items)), int(p.win))
             for p in m.participants])
        conn.executemany("INSERT OR IGNORE INTO crawl_queue (puuid) VALUES (?)",
                         [(p.puuid,) for p in m.participants])


def known_matches(conn: sqlite3.Connection, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT id FROM match WHERE id IN ({marks})", ids)
    return {r["id"] for r in rows}


def enqueue(conn: sqlite3.Connection, puuids: list[str]) -> None:
    with conn:
        conn.executemany("INSERT OR IGNORE INTO crawl_queue (puuid) VALUES (?)", [(p,) for p in puuids])


def next_puuids(conn: sqlite3.Connection, limit: int = 1) -> list[str]:
    rows = conn.execute("SELECT puuid FROM crawl_queue WHERE done = 0 LIMIT ?", (limit,))
    return [r["puuid"] for r in rows]


def mark_done(conn: sqlite3.Connection, puuid: str) -> None:
    with conn:
        conn.execute("UPDATE crawl_queue SET done = 1 WHERE puuid = ?", (puuid,))


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    one = conn.execute(
        "SELECT (SELECT COUNT(*) FROM match) AS matches,"
        " (SELECT COUNT(*) FROM participant) AS participants,"
        " (SELECT COUNT(*) FROM crawl_queue WHERE done = 0) AS pending,"
        " (SELECT COUNT(*) FROM prior) AS priors").fetchone()
    return dict(one)


def iter_matches(conn: sqlite3.Connection, since: int = 0):
    """(match, [participantes]) para el agregado, ordenado por fecha."""
    for m in conn.execute("SELECT * FROM match WHERE created_at >= ? ORDER BY created_at", (since,)):
        rows = conn.execute("SELECT * FROM participant WHERE match_id = ?", (m["id"],)).fetchall()
        if len(rows) == 10:
            yield m, rows


def write_aggregates(conn: sqlite3.Connection, champion_stat: dict, prior: dict) -> None:
    with conn:
        conn.execute("DELETE FROM champion_stat")
        conn.execute("DELETE FROM prior")
        conn.executemany("INSERT INTO champion_stat (patch, champion, cond, matches, wins) VALUES (?,?,?,?,?)",
                         [(p, c, cond, v[0], v[1]) for (p, c, cond), v in champion_stat.items()])
        conn.executemany("INSERT INTO prior (patch, champion, item, cond, picks, wins) VALUES (?,?,?,?,?,?)",
                         [(p, c, i, cond, v[0], v[1]) for (p, c, i, cond), v in prior.items()])
