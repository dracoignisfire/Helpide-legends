"""Recalcula `champion_stat` y `prior` a partir de las partidas crudas.

Para cada participante se mira el perfil del equipo RIVAL (curacion alta, AD>65 %, AP>65 %,
burst alto) con las mismas reglas que usa el recomendador (engine.profiles.enemy_conditions),
y se cuentan sus items tanto en global como dentro de cada condicion que aplique.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict

from ..engine.match import Player
from ..engine.profiles import enemy_conditions, team_profile
from ..static_data import StaticData
from .db import iter_matches, write_aggregates

log = logging.getLogger(__name__)


def _items(raw: str, static: StaticData) -> list[int]:
    """Solo items que el motor conoce: eso descarta pociones, centinelas y copias de otros modos."""
    try:
        ids = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [int(i) for i in ids if isinstance(i, int) and i in static.items]


def aggregate(conn: sqlite3.Connection, static: StaticData, since: int = 0) -> dict[str, int]:
    champion_stat: dict[tuple[str, str, str], list[int]] = defaultdict(lambda: [0, 0])
    prior: dict[tuple[str, str, int, str], list[int]] = defaultdict(lambda: [0, 0])
    matches = 0

    for match, rows in iter_matches(conn, since):
        matches += 1
        patch = match["patch"]
        by_team: dict[int, list] = defaultdict(list)
        for r in rows:
            by_team[int(r["team"])].append(r)
        conds_for_team = {
            team: enemy_conditions(team_profile(
                [Player(o["champion"]) for t, members in by_team.items() if t != team for o in members],
                static))
            for team in by_team
        }
        for r in rows:
            champ, win = r["champion"], int(r["win"])
            buckets = ("", *sorted(conds_for_team[int(r["team"])]))
            for cond in buckets:
                cell = champion_stat[(patch, champ, cond)]
                cell[0] += 1
                cell[1] += win
            for item in set(_items(r["items"], static)):
                for cond in buckets:
                    cell = prior[(patch, champ, item, cond)]
                    cell[0] += 1
                    cell[1] += win

    write_aggregates(conn, {k: tuple(v) for k, v in champion_stat.items()},
                     {k: tuple(v) for k, v in prior.items()})
    log.info("Agregado: %d partidas, %d filas de campeón, %d priors", matches, len(champion_stat), len(prior))
    return {"matches": matches, "champion_stat": len(champion_stat), "prior": len(prior)}
