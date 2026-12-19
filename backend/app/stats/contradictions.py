"""Cuenta las veces que el motor se contradice a si mismo. Offline, sin red.

La regla es que ningun texto puede contradecir la recomendacion de al lado, y es la que mas veces
se ha roto. Un numero es mejor que una impresion: esto arma builds para muchas combinaciones
reales de campeones y cuenta cada clase de contradiccion, para poder comparar antes y despues de
tocar el motor.

    docker compose run --rm --no-deps backend python -m app.stats.contradictions
    docker compose run --rm --no-deps backend python -m app.stats.contradictions --games 200

Las clases que mide, y por que cada una es una contradiccion:

- choque_dentro_de_la_build: el motor dice "con X rinde menos" de dos items que acaba de poner
  juntos en la misma build.
- recomendado_con_avisos: un item de la build recomendada lleva un "pero".
- recomienda_lo_que_criticaria: un item de la build que su propio `judge()` llama "mejorable".
- hueco_sin_nada_que_comprar: anuncia que falta algo y no ofrece con que cubrirlo.
- opcion_A_sin_sinergias: la build abierta por defecto no explica ninguna multiplicacion.
- A_y_B_casi_iguales: dos "opciones" que comparten 4 de 5 items.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import itertools
import random

from ..config import settings
from ..engine.match import Player
from ..engine.recommender import recommend, situation
from ..engine.review import judge, pool_for
from ..engine.scoring import candidates
from ..static_data import load_static_data
from .priors import SqlitePriors

CLASSES = ("choque_dentro_de_la_build", "recomendado_con_avisos", "recomienda_lo_que_criticaria",
           "hueco_sin_nada_que_comprar", "opcion_A_sin_sinergias", "A_y_B_casi_iguales")


def _check(static, priors, keys: list[str], rng: random.Random,
           cuenta: collections.Counter, ejemplos: dict[str, list[str]]) -> None:
    elegidos = rng.sample(keys, 10)
    me, allies, enemies = elegidos[0], elegidos[1:5], elegidos[5:]
    minuto = rng.choice([None, 3.0, 9.0, 16.0])
    rec = recommend(static, Player(me), [Player(a) for a in allies],
                    [Player(e) for e in enemies], None, priors, minuto)
    s = situation(static, Player(me), [Player(a) for a in allies],
                  [Player(e) for e in enemies], None, priors, minuto)
    ctx = s.context()
    pool = candidates(ctx)
    a = rec["builds"][0]
    en_a = {it["id"]: it for it in a["items"]}
    if a["boots"]:
        en_a[a["boots"]["id"]] = a["boots"]

    for it in a["items"]:
        for c in it.get("conflicts") or []:
            if c["id"] in en_a:
                cuenta["choque_dentro_de_la_build"] += 1
                ejemplos["choque_dentro_de_la_build"].append(
                    f"{me}: {it['name']} + {c['name']} -> {c['why']}")

    objetos = [static.items[i] for i in en_a if i in static.items]
    for obj in objetos:
        otros = [o for o in objetos if o.id != obj.id]
        v = judge(ctx, obj, otros, pool_for(ctx, obj, pool))
        if v.verdict == "mejorable":
            cuenta["recomienda_lo_que_criticaria"] += 1
            ejemplos["recomienda_lo_que_criticaria"].append(
                f"{me} [{rec['mode']}]: {obj.name} -> puesto {v.rank}/{v.pool}")
        if v.warnings:
            cuenta["recomendado_con_avisos"] += 1
            ejemplos["recomendado_con_avisos"].append(
                f"{me} [{rec['mode']}]: {obj.name} -> {v.warnings[0]}")

    if rec["gaps"] and not rec["situational"]:
        cuenta["hueco_sin_nada_que_comprar"] += 1
        ejemplos["hueco_sin_nada_que_comprar"].append(f"{me}: {rec['gaps'][0]}")
    if not any(it.get("synergies") for it in a["items"]):
        cuenta["opcion_A_sin_sinergias"] += 1
        ejemplos["opcion_A_sin_sinergias"].append(f"{me} [{rec['mode']}]")
    # Solo las que se presentan COMO variante: la tercera build es el contraste, y que comparta
    # items con la primera es lo normal.
    for b in rec["builds"][1:]:
        if "variante" not in b["title"]:
            continue
        compartidos = len({it["id"] for it in a["items"]} & {it["id"] for it in b["items"]})
        if compartidos >= 4:
            cuenta["A_y_B_casi_iguales"] += 1


async def main() -> None:
    ap = argparse.ArgumentParser(description="Cuenta contradicciones del motor consigo mismo")
    ap.add_argument("--games", type=int, default=60, help="combinaciones a probar")
    ap.add_argument("--seed", type=int, default=7, help="para que dos corridas sean comparables")
    ap.add_argument("--examples", type=int, default=5, help="ejemplos por clase")
    args = ap.parse_args()

    static = await load_static_data(settings.cache_dir, settings.locale, settings.ddragon_version)
    priors = SqlitePriors(settings.stats_db_path)
    keys = sorted(static.champions)
    rng = random.Random(args.seed)
    cuenta: collections.Counter = collections.Counter()
    ejemplos: dict[str, list[str]] = collections.defaultdict(list)
    for _ in range(args.games):
        _check(static, priors, keys, rng, cuenta, ejemplos)

    print(f"=== {args.games} partidas sinteticas, semilla {args.seed} ===")
    print(f"parche {static.version} | priors: {'si' if priors.available else 'no'} | "
          f"partida de {priors.game_minutes() or '?'} min")
    for clase in CLASSES:
        print(f"{cuenta[clase]:6}  {clase}")
    for clase in CLASSES:
        muestras = list(itertools.islice(ejemplos[clase], args.examples))
        if muestras:
            print(f"\n--- {clase}")
            for e in muestras:
                print(f"    {e}")


if __name__ == "__main__":
    asyncio.run(main())
