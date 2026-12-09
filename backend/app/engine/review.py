"""Juzga los items que YA compraste contra lo que el motor habria elegido.

El armado greedy fija tus items primero, asi que una compra "mala" igual aparece en la Opcion A.
Esto la mide aparte: cuanto puntua, contra que la compara, y el motivo concreto de por que
flojea. No es una regla nueva, es la misma puntuacion mirada de otra forma.
"""
from __future__ import annotations

from ..static_data import Item
from .profiles import ARCHETYPE_LABELS, FRONTLINE, GOLD_VALUE, stat_gold
from .scoring import DEFENSE_STATS, EXCLUSIVE_STATS, BuildState, Context, is_defensive, score_item

# El veredicto es la POSICION del item en el ranking del motor, no su distancia al item #1:
# comparar contra el mejor hace que todo lo que no sea la primera opcion parezca malo, y entonces
# el veredicto no sirve de nada. La pregunta util es "¿lo habria comprado el motor?".
GOOD_RANK = 5    # cabe en los 5 huecos de la build
OK_SHARE = 0.35  # "en la conversacion" = primer tercio del pool (relativo, porque el pool varia
                 # mucho entre arquetipos: un mago elegible ~36 items, un tanque muchos menos)
# Debajo de esto el ítem casi no aporta stats que el arquetipo aproveche.
LOW_FIT = 0.4


def _valued_share(item: Item, ctx: Context) -> float:
    total = stat_gold(item.stats)
    if total <= 0:
        return 0.0
    valued = sum(GOLD_VALUE.get(k, 0.0) * v for k, v in item.stats.items() if ctx.weights.get(k, 0) > 0)
    return valued / total


def _warnings(item: Item, ctx: Context, others: list[Item], counter: float) -> list[str]:
    out: list[str] = []
    fit = _valued_share(item, ctx)
    if fit < LOW_FIT and not item.is_boots:
        out.append(f"Solo el {round(fit * 100)} % de su oro va a stats que aprovecha un "
                   f"{ARCHETYPE_LABELS[ctx.archetype]}")
    repetidos = sorted({fx for o in others for fx in (o.effects & item.effects)})
    if repetidos:
        quien = ", ".join(o.name for o in others if o.effects & item.effects)
        out.append(f"Su efecto ya lo tenías con {quien}: el segundo aporta poco")
    if any(item.stats.get(k) and any(o.stats.get(k) for o in others) for k in EXCLUSIVE_STATS):
        out.append("Dos ítems de penetración porcentual se pisan entre sí")
    if ctx.mode == "damage" and is_defensive(item) and ctx.archetype not in FRONTLINE:
        out.append("Es un ítem defensivo y elegiste hacer daño")
    if ctx.mode == "tank" and stat_gold(item.stats, DEFENSE_STATS) == 0:
        out.append("No da nada de resistencias y elegiste aguantar")
    if counter <= 0.05 and not item.is_boots:
        out.append("No aporta nada específico contra este equipo enemigo")
    return out


def review_purchases(ctx: Context, owned: list[Item], pool: list[Item]) -> list[dict]:
    """Un veredicto por cada ítem comprado, con la alternativa que el motor preferiría."""
    if not owned:
        return []
    owned_ids = {i.id for i in owned}
    out = []
    for item in owned:
        otros = [o for o in owned if o.id != item.id]
        bs = BuildState()
        for o in otros:
            bs.add(o)
        # Se puntua todo el pool en el MISMO contexto (con los otros items que ya tenes), para que
        # la comparacion sea justa: asi los efectos repetidos y la penetracion que se pisa cuentan.
        ranking = [score_item(it, ctx, bs) for it in pool if it.id not in owned_ids or it.id == item.id]
        ranking.sort(key=lambda p: -p.score)
        pick = next((p for p in ranking if p.item.id == item.id), None)
        mejor = next((p for p in ranking if p.item.id not in owned_ids), None)
        if pick is None:
            # No pasa el filtro de elegibilidad del arquetipo: el motor no lo ofreceria nunca.
            pick = score_item(item, ctx, bs)
            rank, total = len(ranking) + 1, len(ranking) + 1
            verdict = "mejorable"
            label = f"El motor no lo ofrecería a un {ARCHETYPE_LABELS[ctx.archetype]}"
        else:
            rank, total = ranking.index(pick) + 1, len(ranking)
            ok_hasta = max(GOOD_RANK, round(total * OK_SHARE))
            if rank <= GOOD_RANK:
                verdict = "buena"
                label = f"Buena compra: el motor la tiene {rank}.ª de {total} para tu campeón"
            elif rank <= ok_hasta:
                verdict = "ok"
                label = f"Sirve: va {rank}.ª de {total}, no es lo primero que elegiría"
            else:
                verdict = "mejorable"
                label = f"Va {rank}.ª de {total} para tu campeón contra este equipo"
        out.append({
            "id": item.id, "name": item.name, "image": item.image, "gold": item.gold,
            "score": round(pick.score, 2), "rank": rank, "pool": total,
            "verdict": verdict, "label": label, "reasons": pick.reasons,
            "warnings": _warnings(item, ctx, otros, pick.counter),
            "alternative": ({"id": mejor.item.id, "name": mejor.item.name, "image": mejor.item.image,
                             "score": round(mejor.score, 2), "reasons": mejor.reasons}
                            if mejor is not None and verdict != "buena" else None),
        })
    orden = {"mejorable": 0, "ok": 1, "buena": 2}
    out.sort(key=lambda r: orden.get(str(r["verdict"]), 9))  # lo peor primero: es lo accionable
    return out
