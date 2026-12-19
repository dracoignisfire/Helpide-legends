"""Juzga items: los que YA compraste y los que estas PENSANDO comprar.

El armado greedy fija tus items primero, asi que una compra "mala" igual aparece en la Opcion A.
Esto la mide aparte: cuanto puntua, contra que la compara, y el motivo concreto de por que
flojea. No es una regla nueva, es la misma puntuacion mirada de otra forma.

Comprado y por comprar pasan por el MISMO `judge()`: si fueran dos caminos distintos, el
veredicto de antes de comprar no coincidiria con el de despues, que es justo lo que haria
inutil al consejo.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..static_data import Item, ItemRef
from .profiles import ARCHETYPE_LABELS, FRONTLINE, stat_gold
from .scoring import (
    DEFENSE_STATS,
    EFFECT_COUNTERS,
    EXCLUSIVE_STATS,
    MODE_LABELS,
    MODES,
    BuildState,
    Context,
    Pick,
    fit_share,
    is_damage_mode,
    is_defensive,
    score_item,
)
from .synergy import conflicts, explain

# De peor a mejor: ordenar veredictos es lo que hace "lo accionable primero" y lo que decide
# si vale la pena mencionar el otro modo.
VERDICT_ORDER = {"mejorable": 0, "ok": 1, "buena": 2}

# El veredicto es la POSICION del item en el ranking del motor, no su distancia al item #1:
# comparar contra el mejor hace que todo lo que no sea la primera opcion parezca malo, y entonces
# el veredicto no sirve de nada. La pregunta util es "¿lo habria comprado el motor?".
GOOD_RANK = 5    # cabe en los 5 huecos de la build
OK_SHARE = 0.35  # "en la conversacion" = primer tercio del pool (relativo, porque el pool varia
                 # mucho entre arquetipos: un mago elegible ~36 items, un tanque muchos menos)
# Las botas se comparan solo contra botas (5-7 opciones): con los umbrales del pool general
# cualquier bota saldria "buena".
BOOTS_GOOD, BOOTS_OK = 1, 2
# Debajo de esto el ítem casi no aporta stats que el arquetipo aproveche.
LOW_FIT = 0.4
# Debajo de esto el ítem no está subiendo el daño de forma apreciable (en tanto por uno).
LOW_GAIN = 0.05
# Stats que no hacen daño por si solas: multiplican lo que ya tengas. Un 60 % de velocidad de
# ataque con 0 de AD extra es oro parado, y eso hay que decirlo con nombre y apellido.
MULTIPLIER_STATS = frozenset({"as", "crit", "crit_dmg", "armor_pen", "lethality", "magic_pen",
                              "magic_pen_pct", "lifesteal", "omnivamp"})
# Cuánto tiene que valer el efecto de un componente contra este equipo para que la pieza se
# compre por sí sola (misma escala que `counter` en scoring: 0.5 ya es un counter claro).
PART_FX = 0.5


def _objetivo(ctx: Context) -> str:
    """"elegiste tanquear" solo si de verdad lo eligio; si no, el objetivo lo puso el motor."""
    verbo = MODES[ctx.mode].verb
    return f"elegiste {verbo}" if ctx.mode_confirmed else f"el objetivo sugerido es {verbo}"


def _warnings(item: Item, ctx: Context, others: list[Item], pick: Pick,
              would_buy: bool = False) -> list[str]:
    """Los peros, en orden de lo más concreto a lo más general.

    El primero es el que el jugador pidió poder leer: "no tiene sinergia con lo que ya tienes",
    pero con el ítem con el que se pisa y cuánto le cuesta.

    `would_buy` = el ítem entra en lo que el motor compraría (está entre los primeros del
    ranking). Entonces se callan los peros que hablan de la ELECCIÓN y no del ítem ("es
    defensivo y elegiste pegar"): el motor acababa de elegirlo él mismo, así que el aviso
    contradice la recomendación de al lado. En 60 partidas de prueba eso pasaba 171 veces, y a un
    Tryndamere en Luchar le ponía el mismo pero a los cuatro ítems de su propia build.
    Los peros sobre el ÍTEM (efecto repetido, penetración que se pisa, nada que multiplicar) se
    dicen igual: esos siguen siendo verdad aunque el ítem sea la mejor opción.
    """
    out: list[str] = []
    fit = fit_share(item, ctx)
    for c in conflicts(ctx, item, others):
        # El efecto repetido ya tiene su propia linea mas abajo, y decirlo dos veces (una como
        # "rinde un 5 % menos" y otra como "el efecto ya lo da X") se leia como dos problemas
        # distintos cuando es el mismo, y encima el porcentaje venia de anular ese mismo efecto.
        if item.effects & c.item.effects:
            continue
        out.append(f"Con {c.item.name} rinde un {abs(round(c.gain * 100))} % menos: {c.why}")
    if (pick.damage < LOW_GAIN and not item.is_boots
            and item.stats.keys() & MULTIPLIER_STATS):
        out.append("Es un ítem que multiplica, y ahora mismo no tienes mucho que multiplicar: "
                   "rinde más cuando ya llevas daño base")
    # El "encaja con el arquetipo" es la regla vieja (oro x peso), asi que solo se dice cuando el
    # modelo esta de acuerdo: si no, le diria "no te sirve el AP" a un campeon cuya R escala con AP.
    if (fit < LOW_FIT and not item.is_boots and not would_buy
            and pick.damage < 2 * LOW_GAIN and pick.survival < 2 * LOW_GAIN):
        out.append(f"Solo el {round(fit * 100)} % de su oro va a stats que aprovecha un "
                   f"{ARCHETYPE_LABELS[ctx.archetype]}")
    if any(o.effects & item.effects for o in others):
        quien = ", ".join(o.name for o in others if o.effects & item.effects)
        # Si el motor lo compraría igual, el efecto repetido no es un pero: es el dato de POR QUÉ
        # sigue valiendo (por las stats). Dicho como pero contradecía a la recomendación de al lado.
        out.append(f"El efecto ya lo da {quien}: este entra por sus stats, no por el efecto"
                   if would_buy else
                   f"Su efecto ya lo tenías con {quien}: el segundo aporta poco")
    if any(item.stats.get(k) and any(o.stats.get(k) for o in others) for k in EXCLUSIVE_STATS):
        out.append("Dos ítems de penetración porcentual se pisan entre sí")
    if (is_damage_mode(ctx.mode) and is_defensive(item) and ctx.archetype not in FRONTLINE
            and not would_buy):
        out.append(f"Es un ítem defensivo y {_objetivo(ctx)}")
    if not is_damage_mode(ctx.mode) and stat_gold(item.stats, DEFENSE_STATS) == 0 and not would_buy:
        out.append(f"No da nada de resistencias y {_objetivo(ctx)}")
    return out


@dataclass
class Verdict:
    """Un item puntuado como juicio: en que puesto quedo y contra que se comparo."""

    pick: Pick
    rank: int
    pool: int
    offered: bool  # el motor lo tiene en su pool de candidatos
    verdict: str   # buena | ok | mejorable
    alternative: Pick | None
    warnings: list[str]


def pool_for(ctx: Context, item: Item, pool: list[Item]) -> list[Item]:
    """Las botas se comparan contra botas; el resto contra el pool del motor.

    `candidates()` no devuelve botas, asi que sin esto una bota se mediria contra items de 3000
    de oro y siempre saldria ultima.
    """
    if item.is_boots:
        return [it for it in ctx.static.items.values() if it.is_boots]
    return pool


def judge(ctx: Context, item: Item, others: list[Item], pool: list[Item]) -> Verdict:
    """Puntua `item` con `others` ya en la build y lo ordena contra el resto del pool.

    Todo se puntua en el MISMO contexto (con los otros items que ya tenes) para que la
    comparacion sea justa: asi los efectos repetidos y la penetracion que se pisa cuentan.
    """
    bs = BuildState()
    for o in others:
        bs.add(o)
    ajenos = {o.id for o in others}
    rivales = [score_item(it, ctx, bs) for it in pool if it.id not in ajenos and it.id != item.id]
    mio = score_item(item, ctx, bs)
    ofrecido = item.is_boots or any(it.id == item.id for it in pool)
    ranking = sorted([*rivales, mio] if ofrecido else rivales, key=lambda p: -p.score)
    total = len(ranking) if ofrecido else len(ranking) + 1
    rank = ranking.index(mio) + 1 if ofrecido else total
    mejor = next((p for p in ranking if p.item.id != item.id), None)
    if not ofrecido:
        # No pasa el filtro de elegibilidad del arquetipo: el motor no lo ofreceria nunca.
        veredicto = "mejorable"
    else:
        bueno, aceptable = ((BOOTS_GOOD, BOOTS_OK) if item.is_boots
                            else (GOOD_RANK, max(GOOD_RANK, round(total * OK_SHARE))))
        veredicto = "buena" if rank <= bueno else "ok" if rank <= aceptable else "mejorable"
    # "Lo compraria el motor" = cabe en los huecos de la build (o es LA bota). Es el mismo corte
    # con el que se decide el veredicto, asi que el aviso no puede contradecir a la etiqueta.
    compraria = ofrecido and rank <= (BOOTS_GOOD if item.is_boots else GOOD_RANK)
    return Verdict(pick=mio, rank=rank, pool=total, offered=ofrecido, verdict=veredicto,
                   alternative=mejor if veredicto != "buena" else None,
                   warnings=_warnings(item, ctx, others, mio, compraria))


def _alt_out(pick: Pick | None) -> dict | None:
    if pick is None:
        return None
    return {"id": pick.item.id, "name": pick.item.name, "image": pick.item.image,
            "score": round(pick.score, 2), "reasons": pick.reasons}


def _base_out(v: Verdict, label: str, detail: dict | None = None) -> dict:
    it = v.pick.item
    return {"id": it.id, "name": it.name, "image": it.image, "gold": it.gold,
            "score": round(v.pick.score, 2), "rank": v.rank, "pool": v.pool,
            "verdict": v.verdict, "label": label, "reasons": v.pick.reasons,
            "damage": v.pick.damage, "survival": v.pick.survival, "timing": v.pick.timing,
            "warnings": v.warnings, "alternative": _alt_out(v.alternative), **(detail or {})}


def _donde(item: Item) -> str:
    return "entre las botas" if item.is_boots else "para tu campeón"


def _por_que_fuera(ctx: Context) -> str:
    """Por qué el ítem no está en el pool: la regla de elegibilidad o los datos del parche.

    Importa decir cuál: si el pool sale de partidas reales, el motivo no es que el ítem no
    encaje con el arquetipo (puede encajar perfecto), es que nadie lo compra en ese campeón.
    """
    if ctx.pool_ids is not None:
        return "casi nadie lo compra en tu campeón (no sale en los datos del parche)"
    return f"no encaja con lo que aprovecha un {ARCHETYPE_LABELS[ctx.archetype]}"


def _bought_label(v: Verdict, ctx: Context) -> str:
    if not v.offered:
        return f"El motor no lo ofrecería: {_por_que_fuera(ctx)}"
    if v.verdict == "buena":
        return f"Buena compra: el motor la tiene {v.rank}.ª de {v.pool} {_donde(v.pick.item)}"
    if v.verdict == "ok":
        return f"Sirve: va {v.rank}.ª de {v.pool}, no es lo primero que elegiría"
    return f"Va {v.rank}.ª de {v.pool} {_donde(v.pick.item)} contra este equipo"


def _planned_label(v: Verdict, ctx: Context) -> str:
    if not v.offered:
        return f"No lo compres: {_por_que_fuera(ctx)}"
    if v.verdict == "buena":
        return f"Cómpralo: es la {v.rank}.ª mejor opción de {v.pool} {_donde(v.pick.item)}"
    if v.verdict == "ok":
        return f"Se puede: va {v.rank}.ª de {v.pool}, hay mejores pero no es un error"
    return f"Mejor no: va {v.rank}.ª de {v.pool} {_donde(v.pick.item)} contra este equipo"


def review_purchases(ctx: Context, owned: list[Item], pool: list[Item]) -> list[dict]:
    """Un veredicto por cada ítem comprado, con la alternativa que el motor preferiría."""
    out = []
    for item in owned:
        otros = [o for o in owned if o.id != item.id]
        v = judge(ctx, item, otros, pool_for(ctx, item, pool))
        out.append(_base_out(v, _bought_label(v, ctx), explain(ctx, item, otros)))
    out.sort(key=lambda r: VERDICT_ORDER.get(str(r["verdict"]), 9))  # lo peor primero: es accionable
    return out


def evaluate_item(ctx: Context, item: Item, owned: list[Item], pool: list[Item]) -> dict:
    """Veredicto de un ítem que el jugador está PENSANDO comprar.

    Si ya lo tiene, se juzga sin contarlo dos veces (sale de `owned`): asi la respuesta es la
    misma antes y despues de comprarlo.
    """
    otros = [o for o in owned if o.id != item.id]
    v = judge(ctx, item, otros, pool_for(ctx, item, pool))
    return {**_base_out(v, _planned_label(v, ctx), explain(ctx, item, otros)),
            "owned": any(o.id == item.id for o in owned),
            "mode": ctx.mode, "modeLabel": MODE_LABELS[ctx.mode],
            "archetypeLabel": ARCHETYPE_LABELS[ctx.archetype]}


def _part_counters(ctx: Context, ref: ItemRef) -> list[tuple[float, str]]:
    """Lo que la pieza YA aporta contra este equipo, de mayor a menor."""
    out = []
    for fx in sorted(ref.effects):
        fn = EFFECT_COUNTERS.get(fx)
        if fn is None:
            continue
        value, why = fn(ctx.enemy)
        if value > 0.05:
            out.append((value, why))
    out.sort(key=lambda r: -r[0])
    return out


def _component_label(v: Verdict | None, ctx: Context, ya: str = "") -> str:
    if ya:
        # El efecto que importa lo tiene YA la pieza: es el caso de la Cota de Espinas contra un
        # equipo que se cura. Da igual que el item final no sea el que el motor armaria.
        destino = f" El ítem final ({v.pick.item.name}) no es lo que armaría." if v is not None else ""
        return f"Se puede: esta pieza ya te da {ya[:1].lower()}{ya[1:]}.{destino}"
    if v is None:
        return "Mejor no: con esta pieza no armas nada que el motor te recomiende"
    nombre = v.pick.item.name
    if not v.offered:
        return f"Mejor no: lleva a {nombre}, y {_por_que_fuera(ctx)}"
    if v.verdict == "buena":
        return f"Cómpralo: es el camino a {nombre}, la {v.rank}.ª mejor opción de {v.pool}"
    if v.verdict == "ok":
        return f"Se puede: lleva a {nombre}, que va {v.rank}.ª de {v.pool}"
    return f"Mejor no: lo mejor que armas con él es {nombre}, y va {v.rank}.ª de {v.pool}"


def evaluate_component(ctx: Context, ref: ItemRef, destinos: list[Item], owned: list[Item],
                       pool: list[Item], top: int = 4) -> dict:
    """Veredicto de un COMPONENTE: vale lo que valga el ítem al que lleva.

    Un componente no se puede puntuar contra el pool (cuesta la mitad y le falta el efecto del
    ítem final), así que la pregunta útil es otra: ¿lo que armas con esto es lo que el motor te
    recomendaría? Cada destino se juzga con el mismo `judge()`, así que el veredicto de la pieza
    no puede contradecir al del ítem final cuando el jugador pregunte por él.

    Lo que sí es propio de la pieza son sus efectos: el Orbe del Olvido ya reduce curación a
    1600 de oro, y ese es justo el motivo para comprarlo suelto contra un equipo que se cura.
    """
    juicios = [judge(ctx, it, [o for o in owned if o.id != it.id], pool_for(ctx, it, pool))
               for it in destinos]
    juicios.sort(key=lambda v: (-VERDICT_ORDER[v.verdict], v.rank))
    mejor = juicios[0] if juicios else None
    veredicto = mejor.verdict if mejor is not None else "mejorable"
    fx = _part_counters(ctx, ref)
    # Una pieza que ya trae el efecto que hace falta vale la compra aunque su item final no sea
    # el que el motor elegiria: el Ejecutor contra un equipo que se cura se compra y se deja.
    ya = fx[0][1] if fx and fx[0][0] >= PART_FX and veredicto == "mejorable" else ""
    # Si el efecto ya lo dice la etiqueta, no se repite abajo como razón.
    reasons = [f"Ya desde esta pieza: {why[:1].lower()}{why[1:]}" for _, why in (fx[1:] if ya else fx)]
    if mejor is not None and veredicto != "mejorable" and mejor.pick.item.gold > ref.gold:
        reasons.append(f"Son {ref.gold} de los {mejor.pick.item.gold} de {mejor.pick.item.name}")
    return {"verdict": "ok" if ya else veredicto,
            "label": _component_label(mejor, ctx, ya),
            "reasons": reasons,
            "buildsInto": [_base_out(v, _planned_label(v, ctx),
                                     explain(ctx, v.pick.item, [o for o in owned
                                                                if o.id != v.pick.item.id]))
                           for v in juicios[:top]],
            "more": max(0, len(juicios) - top),
            "mode": ctx.mode, "modeLabel": MODE_LABELS[ctx.mode],
            "archetypeLabel": ARCHETYPE_LABELS[ctx.archetype]}
