"""Perfila equipos, sugiere modo y arma las opciones de build para la UI."""
from __future__ import annotations

import time
from dataclasses import dataclass

from ..static_data import MAP_LABELS, Champion, Item, ItemRef, StaticData
from . import augments as augments_engine
from .champselect import rank_bench
from .match import Match, Player
from .priors import PriorResult, Priors
from .profiles import (
    ARCHETYPE_LABELS,
    FRONTLINE,
    TeamProfile,
    aram_mods,
    archetype_of,
    enemy_conditions,
    physical_share,
    team_profile,
)
from .review import VERDICT_ORDER, evaluate_component, evaluate_item, review_purchases
from .scoring import (
    GAME_MINUTES,
    MODE_LABELS,
    MODES,
    Context,
    Pick,
    assemble_with_boots,
    candidates,
    fallback_minutes,
    is_damage_mode,
    normalize_mode,
    situational,
    weights_for,
)
from .summoners import SpellBoard, board_out
from .synergy import actionable_gaps, explain, kit_summary
from .timeline import Timeline, player_name

_PROFILE_LABELS = {
    "healing": "Mucha curación", "shields": "Muchos escudos", "cc": "Mucho control",
    "burst": "Daño explosivo", "poke": "Poke a distancia", "tank": "Mucha primera línea",
    "autos": "Dependen de autoataques", "crit": "Daño crítico",
}


# El objetivo que le pega a cada arquetipo, con el motivo que se le ensena al jugador.
# Es el punto de partida; abajo se ajusta por lo que tenga el equipo y por lo duro que sea el
# enemigo, que es lo que de verdad decide en ARAM.
_BY_ARCHETYPE: dict[str, tuple[str, str]] = {
    "marksman": ("dps", "Tu daño está en los autoataques: rindes en peleas largas."),
    "on_hit": ("dps", "Vives de pegar seguido: velocidad de ataque y efectos al impactar."),
    "ad_assassin": ("burst", "Tu negocio es matar antes de que te respondan."),
    "ap_assassin": ("burst", "Tu negocio es matar antes de que te respondan."),
    "ap_mage": ("burst", "Tu daño entra de golpe, con el combo."),
    "ad_caster": ("burst", "Tu daño entra de golpe, con el combo."),
    "ad_bruiser": ("bruiser", "Peleas de cerca: necesitas pegar y aguantar a la vez."),
    "ap_bruiser": ("bruiser", "Peleas de cerca: necesitas pegar y aguantar a la vez."),
    "tank": ("tank", "Eres la primera línea del equipo."),
    "enchanter": ("tank", "Si sobrevives, tu equipo sigue curado y con escudos."),
}
# Desde aqui el equipo enemigo es lo bastante gordo como para que convenga ir a partirlo.
TANKY_ENEMY = 0.6
# Cuantos items tiene que cambiar la Opcion B para merecer ser otra opcion.
MIN_VARIANT = 2


# En la Grieta el rol pesa mas que el arquetipo: un Sett soporte no juega como un Sett top, y la
# build tampoco. Solo los roles donde el rol CAMBIA el objetivo; top y medio los decide el campeon.
_BY_ROLE: dict[str, tuple[str, str]] = {
    "soporte": ("tank", "Juegas de soporte: si sobrevives, tu equipo pelea con ventaja."),
    "tirador": ("dps", "Juegas de tirador: tu daño está en pegar seguido desde atrás."),
}


def suggest_mode(archetype: str, allies: list[Player], static: StaticData,
                 enemy: TeamProfile | None = None, role: str = "") -> tuple[str, str]:
    """Qué objetivo tiene sentido para este campeón, este equipo, este rival y tu rol."""
    frontline = [c.name for p in allies
                 if (c := static.champions.get(p.key)) and archetype_of(c, static) in FRONTLINE]
    mode, reason = _BY_ARCHETYPE.get(archetype, ("dps", "Tu campeón rinde haciendo daño."))
    if role in _BY_ROLE:
        mode, reason = _BY_ROLE[role]
    if archetype == "tank" and len(frontline) >= 2:
        return "bruiser", f"Ya tienen primera línea ({', '.join(frontline)}): puedes pegar más."
    if archetype in FRONTLINE and not frontline:
        return "tank", "Tu equipo no tiene primera línea: te toca aguantar."
    # Contra cinco gordos, reventar a uno no pasa: hay que derretirlos.
    if enemy is not None and enemy.tank >= TANKY_ENEMY and mode in ("burst", "dps", "bruiser"):
        quien = ", ".join(enemy.top.get("tank") or []) or "el equipo enemigo"
        return "antitank", f"El enemigo tiene mucha vida ({quien}): hay que derretirlos."
    return mode, reason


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


def pick_out(static: StaticData, p: Pick | None, detail: dict | None = None) -> dict | None:
    if p is None:
        return None
    return {"id": p.item.id, "name": p.item.name, "image": p.item.image, "gold": p.item.gold,
            "score": round(p.score, 2), "reasons": p.reasons, "owned": p.owned,
            "damage": p.damage, "survival": p.survival, "timing": p.timing,
            "recipe": recipe_out(static, p.item.id), **(detail or {})}


def build_out(static: StaticData, title: str, boots: Pick | None, picks: list[Pick],
              ctx: Context | None = None) -> dict:
    """Una build para la UI. Con `ctx` cada ítem trae además con qué se multiplica DENTRO de
    esta build: la sinergia depende de los compañeros, así que se calcula build por build."""
    gold = sum(p.item.gold for p in picks) + (boots.item.gold if boots else 0)
    juntos = [p.item for p in picks] + ([boots.item] if boots is not None else [])

    def detail(p: Pick) -> dict:
        if ctx is None:
            return {}
        return explain(ctx, p.item, [i for i in juntos if i.id != p.item.id])

    return {"title": title, "boots": pick_out(static, boots, detail(boots) if boots else None),
            "items": [pick_out(static, p, detail(p)) for p in picks], "totalGold": gold}


def profile_out(tp: TeamProfile, enemy: bool) -> dict:
    """El perfil de un equipo + sus números duros (vida y resistencias del campeón medio).

    Los números importan porque son los que usa el modelo de daño: si el enemigo se compró
    armadura, la penetración pasa a valer el doble y el jugador tiene que poder verlo.
    """
    out: dict = {"adShare": tp.ad_share, "apShare": tp.ap_share,
                 **{d: getattr(tp, d) for d in _PROFILE_LABELS},
                 "hp": round(tp.hp), "armor": round(tp.armor), "mr": round(tp.mr),
                 "boughtArmor": round(tp.bonus_armor), "boughtMr": round(tp.bonus_mr),
                 "highlights": []}
    if tp.size == 0:
        out["highlights"] = ["Enemigos desconocidos hasta que cargue la partida." if enemy
                             else "Sin aliados todavía."]
        return out
    hl = [f"Daño: {round(tp.ad_share * 100)}% físico / {round(tp.ap_share * 100)}% mágico"]
    hl += [f"{label}: {', '.join(tp.top[d])}" for d, label in _PROFILE_LABELS.items()
           if getattr(tp, d) >= 0.45 and tp.top.get(d)]
    if enemy and tp.bonus_armor >= 20:
        hl.append(f"Ya compraron armadura: {round(tp.armor)} de media (+{round(tp.bonus_armor)})")
    if enemy and tp.bonus_mr >= 20:
        hl.append(f"Ya compraron resistencia mágica: {round(tp.mr)} de media (+{round(tp.bonus_mr)})")
    out["highlights"] = hl
    return out


def champ_out(static: StaticData, p: Player, is_me: bool = False, map_key: str = "aram") -> dict:
    items = owned_out(static, p.items)
    c = static.champions.get(p.key)
    if c is None:
        return {"key": p.key, "name": p.key, "image": "", "archetype": "", "archetypeLabel": "",
                "aram": {}, "items": items, "isMe": is_me, "role": p.role or None}
    arche = archetype_of(c, static)
    return {"key": c.key, "name": c.name, "image": c.image, "archetype": arche,
            "archetypeLabel": ARCHETYPE_LABELS[arche],
            # Los multiplicadores son de ARAM: en la Grieta no existen y pintarlos seria mentir.
            "aram": aram_mods(c, map_key), "items": items, "isMe": is_me, "role": p.role or None}


@dataclass
class Situation:
    """Todo lo necesario para puntuar ítems en esta partida: perfiles, priors y lo que ya llevas.

    La usan `recommend` y el evaluador de /api/evaluate. Si cada uno armara su propio Context,
    el veredicto de un ítem que estás pensando comprar podría no coincidir con la build que te
    recomienda la misma pantalla.
    """

    static: StaticData
    champ: Champion
    archetype: str
    mode: str          # el modo activo (el elegido, o el sugerido si no eligió)
    confirmed: bool    # ¿lo eligió el jugador? Si no, los textos no dicen "elegiste"
    suggested: str
    reason: str
    enemy: TeamProfile
    ally: TeamProfile
    physical: float
    priors: PriorResult
    owned_main: list[Item]
    owned_boots: list[Item]
    # Minuto de partida (None fuera de partida) y cuanto dura una de ARAM: con los dos, el motor
    # sabe cuanto le queda y por tanto cuanto va a cargar un item que se potencia.
    minute: float | None = None
    game_minutes: float = GAME_MINUTES
    map_key: str = "aram"
    role: str = ""      # solo en la Grieta; "" en ARAM
    measured: bool = False   # ¿la duración salió de partidas reales o del respaldo?

    def context(self, mode: str | None = None) -> Context:
        m = normalize_mode(mode) or self.mode
        return Context(static=self.static, me=self.champ, archetype=self.archetype, mode=m,
                       enemy=self.enemy, ally=self.ally,
                       weights=weights_for(self.archetype, m, self.physical),
                       priors=self.priors.weights, prior_reasons=self.priors.reasons,
                       pool_ids=self.priors.pool_ids,
                       # Preguntar por otro objetivo no es elegirlo: solo el activo puede estar
                       # confirmado, y solo si el jugador lo confirmo.
                       mode_confirmed=self.confirmed and m == self.mode,
                       minute=self.minute, game_minutes=self.game_minutes,
                       map_key=self.map_key)

    def contrast_mode(self) -> str:
        """El objetivo opuesto al activo, para la tercera build ("si prefieres...").

        Con cinco objetivos no hay "el otro", así que se ofrece el contraste útil: si estás
        pegando, cómo sería aguantando; si estás aguantando, el modo de daño que le pega a tu
        campeón.
        """
        if is_damage_mode(self.mode):
            return "tank"
        return self.suggested if is_damage_mode(self.suggested) else "dps"

    def other_modes(self) -> list[str]:
        return [m for m in MODES if m != self.mode]


def situation(static: StaticData, me: Player, allies: list[Player], enemies: list[Player],
              mode: str | None = None, priors: Priors | None = None,
              minute: float | None = None, map_key: str = "aram") -> Situation:
    champ = static.champions[me.key]
    arche = archetype_of(champ, static)
    enemy = team_profile(enemies, static, map_key)
    ally = team_profile(allies, static, map_key)
    suggested, reason = suggest_mode(arche, allies, static, enemy, me.role)
    data = priors.for_champion(static.version, champ.key, enemy_conditions(enemy)) if priors else None
    data = data or PriorResult(weights=priors_for(static, champ.key))
    owned = [static.items[i] for i in me.items if i in static.items]
    # Si la base todavia no tiene partidas de este mapa, se usa el respaldo y se DICE que es un
    # respaldo: el reloj no puede presumir de medido cuando no lo esta.
    medido = priors.game_minutes(map_key) if priors else None
    return Situation(static=static, champ=champ, archetype=arche,
                     mode=normalize_mode(mode) or suggested,
                     confirmed=normalize_mode(mode) is not None,
                     suggested=suggested, reason=reason, enemy=enemy, ally=ally,
                     physical=physical_share(champ, static), priors=data,
                     owned_main=[i for i in owned if not i.is_boots],
                     owned_boots=[i for i in owned if i.is_boots],
                     minute=minute, map_key=map_key, role=me.role,
                     game_minutes=medido or fallback_minutes(map_key),
                     measured=medido is not None)


def evaluate(s: Situation, item: Item) -> dict:
    """Veredicto de un ítem en el objetivo activo y, si en otro sería mejor, en el mejor de ellos.

    Lo segundo es la respuesta a "¿y si me lo compro igual?": muchas veces el ítem no es malo,
    es que no encaja con el objetivo que elegiste. Con cinco objetivos se prueban todos y se
    ofrece el que mejor lo deja (a igualdad de veredicto, el de mejor puesto).
    """
    ctx = s.context()
    owned = s.owned_main + s.owned_boots
    out = evaluate_item(ctx, item, owned, candidates(ctx))
    otros = []
    for modo in s.other_modes():
        octx = s.context(modo)
        otros.append(evaluate_item(octx, item, owned, candidates(octx)))
    otros.sort(key=lambda o: (-VERDICT_ORDER[str(o["verdict"])], int(o["rank"])))
    mejor = otros[0] if otros else None
    mejora = (mejor is not None
              and VERDICT_ORDER[str(mejor["verdict"])] > VERDICT_ORDER[str(out["verdict"])])
    out["otherMode"] = mejor if mejora else None
    return out


def evaluate_parts(s: Situation, ref: ItemRef) -> dict:
    """Veredicto de un componente: lo juzga por los ítems finales que arma.

    El jugador no siempre quiere el ítem completo: compra el Orbe del Olvido y sigue jugando.
    Sin esto la respuesta era "pregúntame por el ítem final", que es justo no responder.
    """
    ctx = s.context()
    destinos = [s.static.items[i] for i in s.static.builds_into(ref.id)]
    out = evaluate_component(ctx, ref, destinos, s.owned_main + s.owned_boots, candidates(ctx))
    return {**out, "item": ref_out(s.static, ref.id), "recipe": recipe_out(s.static, ref.id)}


def _next_detail(ctx: Context, p: Pick | None, build: list[Pick], boots: Pick | None) -> dict:
    """El próximo ítem se explica contra la build en la que va, no contra lo que ya compraste:
    es la tarjeta que el jugador mira antes de gastar el oro."""
    if p is None:
        return {}
    juntos = [q.item for q in build if q.item.id != p.item.id]
    if boots is not None:
        juntos.append(boots.item)
    return explain(ctx, p.item, juntos)


def recommend(static: StaticData, me: Player, allies: list[Player], enemies: list[Player],
              mode: str | None = None, priors: Priors | None = None,
              minute: float | None = None, map_key: str = "aram") -> dict:
    s = situation(static, me, allies, enemies, mode, priors, minute, map_key)
    active, owned_main, owned_boots = s.mode, s.owned_main, s.owned_boots
    data = s.priors
    ctx = s.context()
    pool = candidates(ctx)
    main_boots, main = assemble_with_boots(ctx, pool, owned_main, owned_boots)
    # De dónde pueden salir las RESPUESTAS a este equipo: el pool más las botas que todavía puede
    # comprar (las Botas de Mercurio son la respuesta al control, y sin esto el hueco de control
    # se anunciaba sin nada debajo). Es el mismo conjunto para enseñar los situacionales y para
    # decidir si un hueco se puede accionar: si fueran dos, volvería a haber avisos sin salida.
    answers = pool + [it for it in static.items.values()
                      if it.is_boots and not any(o.id == it.id for o in owned_boots)]
    builds = [build_out(static, f"Opción A · {MODE_LABELS[active]}", main_boots, main, ctx)]
    first_new = next((p for p in main if not p.owned), None)
    if first_new is not None:
        vboots, variant = assemble_with_boots(ctx, pool, owned_main, owned_boots,
                                              exclude={first_new.item.id})
        # Una "variante" que cambia un solo ítem no es una alternativa, es la misma build con
        # otro nombre: con el pool de un campeón concreto (~23 ítems) eso pasaba casi siempre.
        if len({p.item.id for p in variant} - {p.item.id for p in main}) >= MIN_VARIANT:
            builds.append(build_out(static, f"Opción B · {MODE_LABELS[active]} (variante)",
                                    vboots, variant, ctx))
    other = s.contrast_mode()
    octx = s.context(other)
    oboots, obuild = assemble_with_boots(octx, candidates(octx), owned_main, owned_boots)
    builds.append(build_out(static, f"Si prefieres {MODE_LABELS[other].lower()}",
                            oboots, obuild, octx))
    return {
        "mode": active, "suggestedMode": s.suggested, "suggestedReason": s.reason,
        "archetype": s.archetype, "archetypeLabel": ARCHETYPE_LABELS[s.archetype], "builds": builds,
        "modeLabel": MODE_LABELS[active],
        # Con que escala el campeon: se ensena una vez, no en cada item.
        "kit": kit_summary(ctx),
        "situational": [pick_out(static, p, explain(ctx, p.item, owned_main + owned_boots))
                        for p in situational(ctx, answers, main)],
        # Lo que el equipo enemigo pide y la build de arriba no cubre. Va aqui y no en cada item:
        # es un hueco de la BUILD, no un defecto del item que estes mirando. Y solo si hay algo
        # al alcance que lo cubra: si no, el aviso no se puede accionar y queda colgado.
        "gaps": actionable_gaps(ctx, [p.item for p in main]
                                + ([main_boots.item] if main_boots else []), answers),
        "purchases": review_purchases(ctx, owned_main, pool),
        "nextItem": pick_out(static, first_new, _next_detail(ctx, first_new, main, main_boots)),
        "enemyProfile": profile_out(s.enemy, True),
        "allyProfile": profile_out(s.ally, False), "knownEnemies": len(enemies),
        # de donde salio el prior, para que la UI pueda decirlo
        "priorsSource": "stats" if data.reasons else "reglas",
        "statsPool": data.pool_ids is not None,
        "priorsPatch": data.patch,
        # El reloj con el que se puntuo: lo que se potencia vale distinto segun cuanto quede.
        "minute": round(s.minute, 1) if s.minute is not None else None,
        "remainingMinutes": round(ctx.remaining),
        "gameMinutes": round(s.game_minutes, 1),
        "gameMinutesMeasured": s.measured,
        # En que mapa se puntuo y con que rol: cambian la tienda y el objetivo sugerido.
        "mapKey": s.map_key,
        "mapLabel": MAP_LABELS[s.map_key],
        "role": s.role or None,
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
                        "player": player_name(e.pid),
                        "champion": champ.name if champ else e.champion,
                        "item": {"id": ref.id, "name": ref.name, "image": ref.image,
                                 "gold": ref.gold, "isComponent": not ref.is_final}})
    return {"fromStart": timeline.from_start, "events": eventos}


def build_state(match: Match, static: StaticData, mode: str | None,
                augments: list[augments_engine.Offered] | None = None,
                priors: Priors | None = None, timeline: Timeline | None = None,
                board: SpellBoard | None = None) -> dict:
    state: dict = {
        # El catalogo de objetivos sale del motor, no de la UI: si se agrega uno, aparece solo.
        "modes": [{"id": key, "label": spec.label, "icon": spec.icon, "hint": spec.hint}
                  for key, spec in MODES.items()],
        "status": match.phase, "patch": static.version, "isAram": match.is_aram,
        "isRift": match.is_rift, "mapKey": match.map_key, "mapLabel": MAP_LABELS[match.map_key],
        "isMayhem": match.is_mayhem,
        "gameMode": match.game_mode, "queueId": match.queue_id, "mode": mode,
        "modeConfirmed": mode is not None, "me": None, "allies": [], "enemies": [], "bench": [],
        "benchRanking": [], "augments": [], "timeline": timeline_out(static, timeline),
        # El reloj de la partida va aparte de `recommendation` porque la UI lo necesita en todas
        # las vistas y en todas las fases: es el ancla de los relojes de invocador.
        "gameTime": round(match.game_time, 1) if match.phase == "in_game" else None,
        "summoners": board_out(static, match, board),
        "recommendation": None, "message": "", "updatedAt": time.time(),
    }
    if match.phase == "waiting":
        state["message"] = ("Esperando una partida… Abre League of Legends o usa el modo manual. "
                            "Entiende ARAM (y Caos) y la Grieta del Invocador.")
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
    if match.phase in ("champ_select", "in_game") and not (match.is_aram or match.is_rift):
        notes.append(f"No reconozco este modo ({match.game_mode or 'desconocido'}): las "
                     f"sugerencias asumen reglas de {MAP_LABELS[match.map_key]}.")
    if match.is_rift:
        notes.append("Grieta del Invocador: el motor mide ítems contra el equipo rival, pero la "
                     "build no tiene en cuenta runas, hechizos de invocador (su reloj está en "
                     "Invocadores), objetivos ni fase de líneas. Los priors salen de partidas de "
                     "ARAM hasta que el crawler junte muestra de Grieta.")
    if match.phase == "champ_select":
        notes.append("Los enemigos se conocen al cargar: por ahora es una build base según tu equipo.")
    state["message"] = " ".join(notes)
    # El reloj solo cuenta dentro de la partida: en seleccion de campeon queda None y el motor
    # puntua como si quedara la partida entera, que es justo lo que pasa.
    minuto = match.game_time / 60.0 if match.phase == "in_game" and match.game_time > 0 else None
    rec = recommend(static, match.me, match.allies, match.enemies, mode, priors, minuto,
                    match.map_key)
    mapa = match.map_key
    state.update(
        me=champ_out(static, match.me, True, mapa),
        allies=[champ_out(static, p, map_key=mapa) for p in match.allies],
        enemies=[champ_out(static, p, map_key=mapa) for p in match.enemies],
        bench=[champ_out(static, Player(k), map_key=mapa) for k in match.bench],
        recommendation=rec,
    )
    if match.bench:
        state["benchRanking"] = rank_bench(static, match.me, match.allies, match.bench, mapa)
    if match.is_mayhem and augments:
        state["augments"] = augments_engine.rank(augments, static, rec["archetype"], rec["mode"],
                                                 team_profile(match.enemies, static, mapa))
    return state
