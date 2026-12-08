"""Crawler de la fase 2: junta partidas de ARAM reales con Match-V5.

Semilla: RIOT_ID -> puuid (account-v1) -> ids de partidas de las colas 450 y 2400 -> por cada
partida nueva se guardan sus 10 participantes y sus puuids entran a la frontera (BFS). La frontera
vive en SQLite, asi que se puede cortar con Ctrl+C y seguir despues.

    docker compose --profile stats up -d crawler
    docker compose run --rm backend python -m app.stats.crawler --max-matches 200
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import sqlite3

from ..config import settings
from ..static_data import load_static_data
from .aggregate import aggregate
from .db import ARAM_QUEUES, connect, counts, enqueue, known_matches, mark_done, next_puuids, parse_match, save_match
from .riot import RiotClient

log = logging.getLogger(__name__)


async def crawl(conn: sqlite3.Connection, client: RiotClient, riot_id: str, max_matches: int,
                ids_per_player: int = 50) -> int:
    """Devuelve cuántas partidas nuevas se guardaron."""
    if not next_puuids(conn):
        seed = await client.puuid_by_riot_id(riot_id)
        if not seed:
            log.error("No encontré la cuenta %s en la región %s", riot_id, client.region)
            return 0
        enqueue(conn, [seed])
        log.info("Semilla: %s", riot_id)

    saved = 0
    while saved < max_matches:
        pending = next_puuids(conn)
        if not pending:
            log.info("Frontera vacía: no hay más jugadores por visitar")
            break
        puuid = pending[0]
        ids: list[str] = []
        for queue in ARAM_QUEUES:
            ids += await client.match_ids(puuid, queue, count=ids_per_player)
        mark_done(conn, puuid)
        ya_estan = known_matches(conn, ids)
        nuevos = [i for i in dict.fromkeys(ids) if i not in ya_estan]
        for match_id in nuevos:
            if saved >= max_matches:
                break
            raw = await client.match(match_id)
            parsed = parse_match(raw) if raw else None
            if parsed is None:
                continue
            save_match(conn, parsed)
            saved += 1
            if saved % 25 == 0:
                log.info("%d partidas nuevas (%s)", saved, counts(conn))
    return saved


async def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Junta partidas de ARAM para los priors de la fase 2")
    parser.add_argument("--max-matches", type=int, default=500, help="partidas nuevas por vuelta")
    parser.add_argument("--loop", action="store_true", help="seguir indefinidamente")
    parser.add_argument("--sleep", type=float, default=300.0, help="segundos entre vueltas con --loop")
    parser.add_argument("--aggregate-only", action="store_true", help="solo recalcular priors")
    args = parser.parse_args(argv)

    if not settings.riot_api_key:
        log.error("Falta RIOT_API_KEY: la fase 2 no arranca sin clave (la fase 1 funciona sin ella)")
        return 2
    if not settings.riot_id and not args.aggregate_only:
        log.error("Falta RIOT_ID (Nombre#TAG) para la semilla")
        return 2

    conn = connect(settings.stats_db_path)
    static = await load_static_data(settings.cache_dir, settings.locale, settings.ddragon_version)
    try:
        if args.aggregate_only:
            log.info("%s", aggregate(conn, static))
            return 0
        client = RiotClient(settings.riot_api_key, settings.riot_region)
        try:
            while True:
                saved = await crawl(conn, client, settings.riot_id, args.max_matches)
                log.info("Vuelta terminada: %d nuevas, base en %s", saved, counts(conn))
                if saved:
                    aggregate(conn, static)
                if not args.loop:
                    return 0
                await asyncio.sleep(args.sleep)
        finally:
            await client.aclose()
    finally:
        conn.close()


if __name__ == "__main__":
    code = 0
    with contextlib.suppress(KeyboardInterrupt):
        code = asyncio.run(main())
    raise SystemExit(code)
