"""Mide si la build recomendada gana mas, con las partidas reales de /cache/stats.sqlite.

Para cada participante se reconstruye la Opcion A con sus 4 aliados y sus 5 enemigos (solo
campeones: nunca los items finales del rival, eso seria trampa) y se cuenta cuantos de los 6
items recomendados termino teniendo. Despues compara el winrate de los que coinciden en >=4
contra el de los demas.

Por defecto corre con las REGLAS SOLAS (sin priors de SQLite) para que no haya fuga: los priors
salen de estas mismas partidas. Con --with-priors el numero sube pero ya no mide nada honesto.
Ver docs/backtest.md.

    docker compose run --rm backend python -m app.stats.backtest
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field

from ..config import settings
from ..engine.match import Player
from ..engine.recommender import recommend
from ..engine.scoring import MODES
from ..static_data import StaticData, load_static_data
from .db import connect, iter_matches
from .priors import SqlitePriors

log = logging.getLogger(__name__)
Z95 = 1.96


@dataclass
class Group:
    n: int = 0
    wins: int = 0

    @property
    def winrate(self) -> float:
        return self.wins / self.n if self.n else 0.0

    def add(self, win: bool) -> None:
        self.n += 1
        self.wins += int(win)


@dataclass
class Tally:
    follows: Group = field(default_factory=Group)
    rest: Group = field(default_factory=Group)

    @property
    def delta(self) -> float:
        return self.follows.winrate - self.rest.winrate

    @property
    def ci95(self) -> float:
        a, b = self.follows, self.rest
        if not a.n or not b.n:
            return 0.0
        pa, pb = a.winrate, b.winrate
        return Z95 * math.sqrt(pa * (1 - pa) / a.n + pb * (1 - pb) / b.n)


def _recommended_ids(static: StaticData, me: Player, allies: list[Player], enemies: list[Player],
                     mode: str | None, priors: SqlitePriors | None) -> set[int]:
    rec = recommend(static, me, allies, enemies, mode, priors)
    build = rec["builds"][0]
    ids = {it["id"] for it in build["items"]}
    if build["boots"]:
        ids.add(build["boots"]["id"])
    return ids


def run(conn: sqlite3.Connection, static: StaticData, *, threshold: int = 4, mode: str | None = None,
        champion: str | None = None, duration: tuple[int, int] | None = None,
        priors: SqlitePriors | None = None) -> tuple[Tally, dict[str, Tally]]:
    total = Tally()
    per_champ: dict[str, Tally] = defaultdict(Tally)
    for match, rows in iter_matches(conn):
        if duration and not (duration[0] <= int(match["duration"]) <= duration[1]):
            continue
        by_team: dict[int, list] = defaultdict(list)
        for r in rows:
            by_team[int(r["team"])].append(r)
        for r in rows:
            champ = r["champion"]
            if champion and champ != champion:
                continue
            if champ not in static.champions:
                continue
            team = int(r["team"])
            allies = [Player(o["champion"]) for o in by_team[team] if o["puuid"] != r["puuid"]]
            enemies = [Player(o["champion"]) for t, members in by_team.items() if t != team
                       for o in members]
            try:
                final = {int(i) for i in json.loads(r["items"]) if int(i) in static.items}
            except (TypeError, ValueError):
                continue
            if not final:
                continue
            wanted = _recommended_ids(static, Player(champ), allies, enemies, mode, priors)
            win = bool(int(r["win"]))
            group = total.follows if len(wanted & final) >= threshold else total.rest
            group.add(win)
            champ_tally = per_champ[champ]
            (champ_tally.follows if len(wanted & final) >= threshold else champ_tally.rest).add(win)
    return total, dict(per_champ)


def _row(name: str, g: Group, other: Group) -> str:
    delta = g.winrate - other.winrate
    return (f"| {name} | {g.n} | {g.winrate * 100:.1f} % | "
            f"{delta * 100:+.1f} pp |")


def markdown(total: Tally, per_champ: dict[str, Tally], threshold: int, min_matches: int,
             per_champion: bool) -> str:
    out = ["| Grupo | Participantes | Winrate | Δ vs. el resto | IC 95 % |",
           "|---|---|---|---|---|",
           _row(f"Coincide ≥{threshold}/6", total.follows, total.rest) + f" ±{total.ci95 * 100:.1f} pp |",
           _row("El resto", total.rest, total.follows) + " — |"]
    if per_champion:
        out += ["", f"### Por campeón (mínimo {min_matches} participantes en el grupo que coincide)", "",
                "| Campeón | Coincide | WR coincide | WR resto | Δ |", "|---|---|---|---|---|"]
        rows = [(c, t) for c, t in per_champ.items() if t.follows.n >= min_matches]
        for champ, t in sorted(rows, key=lambda kv: -kv[1].delta):
            out.append(f"| {champ} | {t.follows.n} | {t.follows.winrate * 100:.1f} % | "
                       f"{t.rest.winrate * 100:.1f} % | {t.delta * 100:+.1f} pp |")
        if not rows:
            out.append("| — | — | — | — | — |")
    return "\n".join(out)


def _duration(text: str | None) -> tuple[int, int] | None:
    if not text:
        return None
    low, _, high = text.partition("-")
    return (int(low), int(high or low))


async def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Backtesting de la build recomendada")
    parser.add_argument("--match", type=int, default=4, dest="threshold",
                        help="coincidencias mínimas de 6 para contar como 'sigue la recomendación'")
    parser.add_argument("--duration", default=None, help="rango en segundos, p. ej. 900-1500")
    parser.add_argument("--mode", choices=list(MODES), default=None,
                        help="forzar un objetivo; por defecto usa el que sugiere el motor")
    parser.add_argument("--champion", default=None, help="un solo campeón (id de Data Dragon)")
    parser.add_argument("--per-champion", action="store_true")
    parser.add_argument("--min-matches", type=int, default=100, help="muestra mínima por campeón")
    parser.add_argument("--with-priors", action="store_true",
                        help="incluir los priors de SQLite: sube el número pero hay fuga de datos")
    args = parser.parse_args(argv)

    conn = connect(settings.stats_db_path)
    try:
        if not conn.execute("SELECT COUNT(*) FROM match").fetchone()[0]:
            log.error("No hay partidas en %s: corre primero el crawler", settings.stats_db_path)
            return 2
        static = await load_static_data(settings.cache_dir, settings.locale, settings.ddragon_version)
        priors = SqlitePriors(settings.stats_db_path) if args.with_priors else None
        if priors:
            log.warning("--with-priors: los priors salen de estas mismas partidas, el número infla")
        total, per_champ = run(conn, static, threshold=args.threshold, mode=args.mode,
                               champion=args.champion, duration=_duration(args.duration), priors=priors)
    finally:
        conn.close()
    print(markdown(total, per_champ, args.threshold, args.min_matches, args.per_champion))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
