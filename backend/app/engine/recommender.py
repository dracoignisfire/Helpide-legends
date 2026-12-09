"""Perfila equipos, sugiere modo y arma las opciones de build para la UI."""
from __future__ import annotations

import time

from ..static_data import StaticData
from . import augments as augments_engine
from .champselect import rank_bench
from .match import Match, Player
from .priors import PriorResult, Priors
from .profiles import (
    ARCHETYPE_LABELS,
    FRONTLINE,
    SQUISHY,
    TeamProfile,
    archetype_of,
    enemy_conditions,
    physical_share,
    team_profile,
)
from .review import review_purchases
from .scoring import MODE_LABELS, Context, Pick, assemble, best_boots, candidates, situational, weights_for
from .timeline import Timeline

_PROFILE_LABELS = {
    "healing": "Mucha curación", "shields": "Muchos escudos", "cc": "Mucho control",
    "burst": "Daño explosivo", "poke": "Poke a distancia", "tank": "Mucha primera línea",
    "autos": "Dependen de autoataques", "crit": "Daño crítico",
}


def suggest_mode(archetype: str, allies: list[Player], static: StaticData) -> tuple[str, str]:
    frontline = [c.name for p in allies
                 if (c := static.champions.get(p.key)) and archetype_of(c, static) in FRONTLINE]
    if archetype == "tank":
        if len(frontline) >= 2:
            return "damage", f"Ya tienen primera línea ({', '.join(frontline)}): puedes ir a daño."
        return "tank", "Eres la primera línea del equipo."
    if archetype in FRONTLINE and not frontline:
        return "tank", "Tu equipo no tiene primera línea: te toca aguantar."
    if archetype in SQUISHY:
        return "damage", "Tu campeón rinde más haciendo daño desde atrás."
    return "damage", f"Ya tienen quien aguante ({', '.join(frontline)})."


def priors_for(static: StaticData, key: str) -> dict[int, float]:
    return {iid: 1.0 for name in static.core_builds.get(key, []) if (iid := static.item_id(name)) is not None}


def ref_out(static: StaticData, item_id: int) -> dict | None:
    """Un id de item -> lo minimo para pintarlo. Resuelve tambien componentes."""
    ref = static.refs.get(item_id)
    if ref is None:
        return None
    return {"id": ref.id, "name": ref.name, "image": ref.image, "gold": ref.gold,
            "isComponent": not ref.is_final}


def recipe_out(static: StaticData, item_id: int) -> list[dict]:
    """La receta directa (el `from` de Data Dragon), ordenada de mas caro a mas barato."""
    ref = static.refs.get(item_id)
    if ref is None:
        return []
    parts = [out for c in ref.components if (out := ref_out(static, c)) is not None]
    parts.sort(key=lambda c: -c["gold"])
    return parts


def owned_out(static: StaticData, items: tuple[int, ...]) -> list[dict]:
    """Todo lo que el jugador lleva encima, componentes incluidos; sin consumibles.

    Antes se filtraba por static.items (solo finales) y los componentes desaparecian: un Galio
    con botas + Brazal Cristalino + un item final se veia con un solo item.
    """
    out = []
    for i in items:
        ref = static.refs.get(i)
        if ref is None or ref.is_consumable:
            continue
        if (entry := ref_out(static, i)) is not None:
            out.append(entry)
    out.sort(key=lambda c: (c["isComponent"], -c["gold"]))
    return out


def pick_out(static: StaticData, p: Pick | None) -> dict | None:
    if p is None:
        return None
    return {"id": p.item.id, "name": p.item.name, "image": p.item.image, "gold": p.item.gold,
            "score": round(p.score, 2), "reasons": p.reasons, "owned": p.owned,
            "recipe": recipe_out(static, p.item.id)}


def build_out(static: StaticData, title: str, boots: Pick | None, picks: list[Pick]) -> dict:
    gold = sum(p.item.gold for p in picks) + (boots.item.gold if boots else 0)
    return {"title": title, "boots": pick_out(static, boots),
            "items": [pick_out(static, p) for p in picks], "totalGold": gold}


def profile_out(tp: TeamProfile, enemy: bool) -> dict:
    out: dict = {"adShare": tp.ad_share, "apShare": tp.ap_share,
                 **{d: getattr(tp, d) for d in _PROFILE_LABELS}, "highlights": []}
    if tp.size == 0:
        out["highlights"] = ["Enemigos desconocidos hasta que cargue la partida." if enemy
                             else "Sin aliados todavía."]
        return out
    hl = [f"Daño: {round(tp.ad_share * 100)}% físico / {round(tp.ap_share * 100)}% mágico"]
    hl += [f"{label}: {', '.join(tp.top[d])}" for d, label in _PROFILE_LABELS.items()
           if getattr(tp, d) >= 0.45 and tp.top.get(d)]
    out["highlights"] = hl
    return out


def champ_out(static: StaticData, p: Player, is_me: bool = False) -> dict:
    items = owned_out(static, p.items)
    c = static.champions.get(p.key)
    if c is None:
        return {"key": p.key, "name": p.key, "image": "", "archetype": "", "archetypeLabel": "",
                "aram": {}, "items": items, "isMe": is_me}
    arche = archetype_of(c, static)
    return {"key": c.key, "name": c.name, "image": c.image, "archetype": arche,
            "archetypeLabel": ARCHETYPE_LABELS[arche], "aram": c.aram, "items": items, "isMe": is_me}


def recommend(static: StaticData, me: Player, allies: list[Player], enemies: list[Player],
              mode: str | None = None, priors: Priors | None = None) -> dict:
    champ = static.champions[me.key]
    arche = archetype_of(champ, static)
    enemy, ally = team_profile(enemies, static), team_profile(allies, static)
    suggested, reason = suggest_mode(arche, allies, static)
    active = mode if mode in MODE_LABELS else suggested
    physical = physical_share(champ, static)
    data = priors.for_champion(static.version, champ.key, enemy_conditions(enemy)) if priors else None
    data = data or PriorResult(weights=priors_for(static, champ.key))
    owned = [static.items[i] for i in me.items if i in static.items]
    owned_boots = [i for i in owned if i.is_boots]
    owned_main = [i for i in owned if not i.is_boots]

    def ctx_for(m: str) -> Context:
        return Context(static=static, me=champ, archetype=arche, mode=m, enemy=enemy, ally=ally,
                       weights=weights_for(arche, m, physical), priors=data.weights,
                       prior_reasons=data.reasons, pool_ids=data.pool_ids)

    ctx = ctx_for(active)
    pool = candidates(ctx)
    main = assemble(ctx, pool, owned_main)
    builds = [build_out(static, f"Opción A · {MODE_LABELS[active]}", best_boots(ctx, owned_boots), main)]
    first_new = next((p for p in main if not p.owned), None)
    if first_new is not None:
        variant = assemble(ctx, pool, owned_main, exclude={first_new.item.id})
        if {p.item.id for p in variant} != {p.item.id for p in main}:
            builds.append(build_out(static, f"Opción B · {MODE_LABELS[active]} (variante)",
                                    best_boots(ctx, owned_boots), variant))
    other = "damage" if active == "tank" else "tank"
    octx = ctx_for(other)
    builds.append(build_out(static, f"Si prefieres {MODE_LABELS[other].lower()}",
                            best_boots(octx, owned_boots), assemble(octx, candidates(octx), owned_main)))
    return {
        "mode": active, "suggestedMode": suggested, "suggestedReason": reason,
        "archetype": arche, "archetypeLabel": ARCHETYPE_LABELS[arche], "builds": builds,
        "situational": [pick_out(static, p) for p in situational(ctx, pool, main)],
        "purchases": review_purchases(ctx, owned_main, pool),
        "nextItem": pick_out(static, first_new), "enemyProfile": profile_out(enemy, True),
        "allyProfile": profile_out(ally, False), "knownEnemies": len(enemies),
        # de donde salio el prior, para que la UI pueda decirlo
        "priorsSource": "stats" if data.reasons else "reglas",
        "statsPool": data.pool_ids is not None,
        "priorsPatch": data.patch,
    }


def timeline_out(static: StaticData, timeline: Timeline | None) -> dict:
    if timeline is None or not timeline.events:
        return {"fromStart": True, "events": []}
    eventos = []
    for e in timeline.events:
        ref = static.refs.get(e.item)
        if ref is None or ref.is_consumable:
            continue  # pociones y Porogalletas no cuentan como "se armó la build"
        champ = static.champions.get(e.champion)
        eventos.append({"at": round(e.at, 1), "pid": e.pid, "side": e.side,
                        "champion": champ.name if champ else e.champion,
                        "item": {"id": ref.id, "name": ref.name, "image": ref.image,
                                 "gold": ref.gold, "isComponent": not ref.is_final}})
    return {"fromStart": timeline.from_start, "events": eventos}


def build_state(match: Match, static: StaticData, mode: str | None,
                augments: list[augments_engine.Offered] | None = None,
                priors: Priors | None = None, timeline: Timeline | None = None) -> dict:
    state: dict = {
        "status": match.phase, "patch": static.version, "isAram": match.is_aram, "isMayhem": match.is_mayhem,
        "gameMode": match.game_mode, "queueId": match.queue_id, "mode": mode,
        "modeConfirmed": mode is not None, "me": None, "allies": [], "enemies": [], "bench": [],
        "benchRanking": [], "augments": [], "timeline": timeline_out(static, timeline),
        "recommendation": None, "message": "", "updatedAt": time.time(),
    }
    if match.phase == "waiting":
        state["message"] = "Esperando una partida de ARAM… Abre League of Legends o usa el modo manual."
        return state
    if match.phase == "loading":
        state["message"] = "Cargando la partida…"
        return state
    if match.me is None or match.me.key not in static.champions:
        state["message"] = "Todavía no se sabe tu campeón."
        return state
    notes = []
    if match.is_mayhem:
        notes.append("ARAM: Mayhem: los aumentos no tienen API oficial. Anótalos en el panel "
                     "para que los rankee; la build de ítems no los tiene en cuenta.")
    if match.phase in ("champ_select", "in_game") and not match.is_aram:
        notes.append("Esta partida no parece ARAM: las sugerencias asumen reglas de ARAM.")
    if match.phase == "champ_select":
        notes.append("Los enemigos se conocen al cargar: por ahora es una build base según tu equipo.")
    state["message"] = " ".join(notes)
    rec = recommend(static, match.me, match.allies, match.enemies, mode, priors)
    state.update(
        me=champ_out(static, match.me, True),
        allies=[champ_out(static, p) for p in match.allies],
        enemies=[champ_out(static, p) for p in match.enemies],
        bench=[champ_out(static, Player(k)) for k in match.bench],
        recommendation=rec,
    )
    if match.bench:
        state["benchRanking"] = rank_bench(static, match.me, match.allies, match.bench)
    if match.is_mayhem and augments:
        state["augments"] = augments_engine.rank(augments, static, rec["archetype"], rec["mode"],
                                                 team_profile(match.enemies, static))
    return state
