"""Ranking de la banca en seleccion de campeon: que encaja mejor con los aliados.

En ARAM los enemigos no se conocen hasta que carga la partida, asi que esto solo mira
tu equipo (lo que falta) y los multiplicadores de ARAM del propio campeon.
"""
from __future__ import annotations

from ..static_data import StaticData
from .match import Player
from .profiles import (
    ARCHETYPE_LABELS,
    FRONTLINE,
    aram_mods,
    archetype_of,
    in_list,
    team_profile,
    threat_of,
)

# Cuanto vale tapar cada hueco del equipo, segun cuantos ya lo cubren.
_FRONTLINE_BONUS = {0: 1.3, 1: 0.5}
_CC_FLOOR = 0.45          # debajo de esto al equipo le falta control
_MIX_FLOOR = 0.70         # un equipo con >=70 % de un tipo de dano esta desbalanceado


def _damage_share(key: str, static: StaticData, map_key: str = "aram") -> float:
    c = static.champions[key]
    t = threat_of(c, static, [], map_key)
    total = t.physical + t.magic
    return t.physical / total if total > 0 else 0.5


def score_champion(key: str, static: StaticData, allies: list[str],
                   map_key: str = "aram") -> tuple[float, list[str]]:
    """Puntua un campeon por lo que le aporta a `allies` (sin contarlo a el)."""
    c = static.champions.get(key)
    if c is None:
        return 0.0, []
    arche = archetype_of(c, static)
    t = threat_of(c, static, [], map_key)
    team = team_profile([Player(k) for k in allies], static, map_key)
    frontline = [static.champions[k].name for k in allies
                 if k in static.champions and archetype_of(static.champions[k], static) in FRONTLINE]
    reasons: list[tuple[float, str]] = []

    if arche in FRONTLINE:
        bonus = _FRONTLINE_BONUS.get(len(frontline), 0.0)
        if bonus:
            why = ("Tu equipo no tiene primera línea" if not frontline
                   else f"Solo {frontline[0]} aguanta al frente")
            reasons.append((bonus, f"{why}: {ARCHETYPE_LABELS[arche]} tapa ese hueco."))

    if team.size:
        phys = _damage_share(key, static, map_key)
        if team.ad_share >= _MIX_FLOOR and phys <= 0.4:
            reasons.append((0.8, f"El equipo es {round(team.ad_share * 100)}% físico: suma daño mágico."))
        elif team.ap_share >= _MIX_FLOOR and phys >= 0.6:
            reasons.append((0.8, f"El equipo es {round(team.ap_share * 100)}% mágico: suma daño físico."))
        if team.cc < _CC_FLOOR and t.cc >= 0.6:
            reasons.append((0.7, "Al equipo le falta control y este campeón lo aporta."))

    if t.poke >= 0.5 or in_list(static, "poke", key):
        reasons.append((0.5, "Poke: pelear de lejos gana el carril."))
    if t.healing >= 0.7:
        reasons.append((0.45, "Sustento para aguantar el poke enemigo."))
    if t.shields >= 0.7:
        reasons.append((0.35, "Escudos para el equipo en las peleas."))

    # Los ajustes de Riot son SOLO de ARAM: en la Grieta no existen y nombrarlos seria mentir.
    mods = aram_mods(c, map_key)
    dealt = mods.get("dmg_dealt", 1.0)
    taken = mods.get("dmg_taken", 1.0)
    if dealt > 1.0:
        reasons.append((2.0 * (dealt - 1), f"Riot le sube el daño {round((dealt - 1) * 100)}% en ARAM."))
    elif dealt < 1.0:
        reasons.append((-2.0 * (1 - dealt), f"Riot le baja el daño {round((1 - dealt) * 100)}% en ARAM."))
    if taken < 1.0:
        reasons.append((2.0 * (1 - taken), f"Recibe {round((1 - taken) * 100)}% menos daño en ARAM."))
    elif taken > 1.0:
        reasons.append((-2.0 * (taken - 1), f"Recibe {round((taken - 1) * 100)}% más daño en ARAM."))

    score = sum(v for v, _ in reasons)
    reasons.sort(key=lambda r: -abs(r[0]))
    return round(score, 3), [why for _, why in reasons[:3]]


def rank_bench(static: StaticData, me: Player | None, allies: list[Player], bench: list[str],
               map_key: str = "aram") -> list[dict]:
    """La banca ordenada por encaje, mas tu pick actual como linea de referencia."""
    ally_keys = [p.key for p in allies if p.key in static.champions]
    out: list[dict] = []

    def row(key: str, current: bool) -> dict | None:
        c = static.champions.get(key)
        if c is None:
            return None
        score, reasons = score_champion(key, static, ally_keys, map_key)
        arche = archetype_of(c, static)
        return {"key": c.key, "name": c.name, "image": c.image, "archetype": arche,
                "archetypeLabel": ARCHETYPE_LABELS[arche], "score": score, "reasons": reasons,
                "isCurrent": current}

    for key in bench:
        if (r := row(key, False)) is not None and not any(o["key"] == key for o in out):
            out.append(r)
    out.sort(key=lambda r: -r["score"])
    if me is not None and (mine := row(me.key, True)) is not None:
        better = [r["name"] for r in out if r["score"] > mine["score"]]
        mine["reasons"] = ([f"Encajan mejor: {', '.join(better[:2])}."] if better
                           else ["Nadie en la banca encaja mejor: quédate con este."]) + mine["reasons"][:2]
        out.append(mine)
    return out
