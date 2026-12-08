"""Puntuacion explicable de items y armado de builds."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ..static_data import Champion, Item, StaticData
from .profiles import ARCHETYPE_LABELS, FRONTLINE, GOLD_VALUE, OFFENSE_WEIGHTS, TeamProfile, stat_gold

DEFENSE_STATS = frozenset({"hp", "armor", "mr", "tenacity", "hp_regen"})
DEFENSIVE_EFFECTS = frozenset({"stasis", "spellshield", "revive", "lifeline", "cleanse",
                               "anti_crit", "anti_as", "anti_aa", "magic_shield"})
LATE_STATS = ("armor_pen", "magic_pen_pct", "crit_dmg")
EXCLUSIVE_STATS = ("armor_pen", "magic_pen_pct")
MODE_LABELS = {"tank": "Aguantar", "damage": "Hacer daño"}
MODE_WEIGHTS = {
    "damage": {"off": 1.0, "def": 0.25, "off_fx": 1.0, "def_fx": 0.55},
    "tank": {"off": 0.35, "def": 1.0, "off_fx": 0.7, "def_fx": 1.0},
}


def _who(e: TeamProfile, dim: str) -> str:
    return ", ".join(e.top.get(dim) or []) or "el equipo enemigo"


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


EFFECT_COUNTERS: dict[str, Callable[[TeamProfile], tuple[float, str]]] = {
    "grievous": lambda e: (1.8 * e.healing, f"Anticuración contra {_who(e, 'healing')}"),
    "anti_shield": lambda e: (1.5 * e.shields, f"Reduce los escudos de {_who(e, 'shields')}"),
    "max_hp_dmg": lambda e: (1.3 * e.tank, f"Daño por % de vida contra {_who(e, 'tank')}"),
    "armor_shred": lambda e: (0.9 * e.tank, f"Reduce la armadura de {_who(e, 'tank')}"),
    "mr_shred": lambda e: (0.7 * e.tank, f"Reduce la resistencia mágica de {_who(e, 'tank')}"),
    "stasis": lambda e: (1.3 * e.burst + 0.3 * e.cc, f"Estasis para esquivar el burst de {_who(e, 'burst')}"),
    "spellshield": lambda e: (0.9 * e.cc + 0.3 * e.burst, f"Bloquea el control de {_who(e, 'cc')}"),
    "cleanse": lambda e: (1.4 * e.cc, f"Quita el control de {_who(e, 'cc')}"),
    "revive": lambda e: (0.3 + 0.6 * e.burst, "Segunda vida en peleas largas"),
    "lifeline": lambda e: (0.9 * e.burst, f"Escudo salvavidas contra el burst de {_who(e, 'burst')}"),
    "magic_shield": lambda e: (1.4 * max(0.0, e.ap_share - 0.4),
                               f"Escudo mágico: {_pct(e.ap_share)} del daño enemigo es mágico"),
    "anti_crit": lambda e: (1.6 * e.crit, f"Reduce los críticos de {_who(e, 'crit')}"),
    "anti_as": lambda e: (1.2 * e.autos, f"Frena la velocidad de ataque de {_who(e, 'autos')}"),
    "anti_aa": lambda e: (1.0 * e.autos, f"Reduce el daño de autoataques de {_who(e, 'autos')}"),
}


@dataclass
class Context:
    static: StaticData
    me: Champion
    archetype: str
    mode: str
    enemy: TeamProfile
    ally: TeamProfile
    weights: dict[str, float]
    priors: dict[int, float] = field(default_factory=dict)
    prior_reasons: dict[int, str] = field(default_factory=dict)
    # Si no es None, reemplaza el pool de candidatos (fase 2: los items que la gente si compra).
    pool_ids: set[int] | None = None


@dataclass
class BuildState:
    effects: Counter = field(default_factory=Counter)
    stats: Counter = field(default_factory=Counter)
    defensive: int = 0

    def add(self, item: Item) -> None:
        self.effects.update(item.effects)
        self.stats.update(item.stats)
        if is_defensive(item):
            self.defensive += 1


@dataclass
class Pick:
    item: Item
    score: float
    reasons: list[str]
    counter: float = 0.0
    owned: bool = False


def is_defensive(item: Item) -> bool:
    total = stat_gold(item.stats)
    return ((total > 0 and stat_gold(item.stats, DEFENSE_STATS) >= 0.5 * total)
            or bool(item.effects & DEFENSIVE_EFFECTS))


def weights_for(archetype: str, mode: str, physical: float) -> dict[str, float]:
    w = dict(OFFENSE_WEIGHTS[archetype])
    if archetype == "tank" and mode == "damage":
        w["ad" if physical >= 0.5 else "ap"] = 0.8
        w["hp"] = 0.8
    return w


def eligible(item: Item, ctx: Context) -> bool:
    if item.is_boots:
        return True
    total = stat_gold(item.stats)
    if total <= 0:
        return False
    valued = sum(GOLD_VALUE.get(k, 0.0) * v for k, v in item.stats.items() if ctx.weights.get(k, 0) > 0)
    if valued / total >= 0.4:
        return True
    return ctx.archetype in FRONTLINE and stat_gold(item.stats, DEFENSE_STATS) / total >= 0.75


def _defense(item: Item, e: TeamProfile) -> tuple[float, list[tuple[float, str]]]:
    s = item.stats
    hp = s.get("hp", 0) * GOLD_VALUE["hp"]
    armor = s.get("armor", 0) * GOLD_VALUE["armor"] * 2 * e.ad_share
    mr = s.get("mr", 0) * GOLD_VALUE["mr"] * 2 * e.ap_share
    reasons: list[tuple[float, str]] = []
    if armor and e.ad_share >= 0.55:
        reasons.append((armor / 1000, f"Armadura: {_pct(e.ad_share)} del daño enemigo es físico"))
    if mr and e.ap_share >= 0.55:
        reasons.append((mr / 1000, f"Resistencia mágica: {_pct(e.ap_share)} del daño enemigo es mágico"))
    if s.get("hp", 0) >= 300:
        reasons.append((hp / 1000, "Mucha vida para aguantar la pelea"))
    return (hp + armor + mr) / 1000, reasons


def _stat_counters(item: Item, ctx: Context) -> list[tuple[float, str]]:
    s, e, w = item.stats, ctx.enemy, ctx.weights
    out: list[tuple[float, str]] = []
    armor_need = min(1.0, 0.6 * e.tank + e.bonus_armor / 120)
    mr_need = min(1.0, 0.6 * e.tank + e.bonus_mr / 120)
    if (s.get("armor_pen") or s.get("lethality")) and (w.get("armor_pen") or w.get("lethality")):
        out.append((0.9 * armor_need, "Penetración de armadura contra rivales resistentes"))
    if (s.get("magic_pen") or s.get("magic_pen_pct")) and (w.get("magic_pen") or w.get("magic_pen_pct")):
        out.append((0.9 * mr_need, "Penetración mágica contra rivales resistentes"))
    if s.get("tenacity"):
        out.append((e.cc, f"Tenacidad contra el control de {_who(e, 'cc')}"))
    if s.get("lifesteal") or s.get("omnivamp") or s.get("hp_regen"):
        out.append((0.6 * e.poke, f"Sustento contra el poke de {_who(e, 'poke')}"))
    return out


def score_item(item: Item, ctx: Context, bs: BuildState | None = None) -> Pick:
    bs = bs or BuildState()
    m = MODE_WEIGHTS[ctx.mode]
    reasons: list[tuple[float, str]] = []
    offense = stat_gold({k: v * ctx.weights.get(k, 0.0) for k, v in item.stats.items()}) / 1000
    if offense >= 0.8:
        reasons.append((offense * 0.5, f"Encaja con tu campeón ({ARCHETYPE_LABELS[ctx.archetype]})"))
    defense, def_reasons = _defense(item, ctx.enemy)
    def_mult = m["def"] + (0.25 if ctx.archetype in FRONTLINE and ctx.mode == "damage" else 0.0)
    def_mult /= 1 + 0.35 * bs.defensive
    total = m["off"] * offense + def_mult * defense
    reasons += [(v * def_mult, why) for v, why in def_reasons]
    counter = 0.0
    for fx in sorted(item.effects):
        fn = EFFECT_COUNTERS.get(fx)
        if fn is None:
            continue
        value, why = fn(ctx.enemy)
        value *= m["def_fx"] if fx in DEFENSIVE_EFFECTS else m["off_fx"]
        if bs.effects[fx]:
            value *= 0.15  # efecto ya cubierto
        if value > 0.05:
            counter += value
            reasons.append((value, why))
    for value, why in _stat_counters(item, ctx):
        value *= m["off_fx"]
        if value > 0.05:
            counter += value
            reasons.append((value, why))
    total += counter
    if any(item.stats.get(k) and bs.stats[k] for k in EXCLUSIVE_STATS):
        total *= 0.4
    prior = ctx.priors.get(item.id, 0.0)
    if prior:
        total += 0.8 * prior
        why = ctx.prior_reasons.get(item.id) or "Habitual en builds de ARAM de tu campeón"
        reasons.append((0.8 * prior, why))
    reasons.sort(key=lambda r: -r[0])
    return Pick(item=item, score=round(total, 3), reasons=[w for _, w in reasons[:3]], counter=round(counter, 3))


def candidates(ctx: Context) -> list[Item]:
    if ctx.pool_ids is not None:
        # Con datos reales el pool lo manda la gente, no las reglas de elegibilidad.
        return [it for it in ctx.static.items.values() if not it.is_boots and it.id in ctx.pool_ids]
    return [it for it in ctx.static.items.values() if not it.is_boots and eligible(it, ctx)]


def assemble(ctx: Context, pool: list[Item], owned: list[Item], slots: int = 5,
             exclude: set[int] | frozenset[int] = frozenset()) -> list[Pick]:
    bs = BuildState()
    fixed: list[Pick] = []
    for it in owned[:slots]:
        p = score_item(it, ctx, bs)
        p.owned = True
        fixed.append(p)
        bs.add(it)
    taken = {p.item.id for p in fixed} | set(exclude)
    remaining = [it for it in pool if it.id not in taken]
    new: list[Pick] = []
    while len(fixed) + len(new) < slots and remaining:
        best = max((score_item(it, ctx, bs) for it in remaining), key=lambda p: p.score)
        new.append(best)
        bs.add(best.item)
        remaining = [it for it in remaining if it.id != best.item.id]
    new.sort(key=lambda p: (any(p.item.stats.get(k) for k in LATE_STATS), -p.score))
    return fixed + new


def best_boots(ctx: Context, owned_boots: list[Item]) -> Pick | None:
    if owned_boots:
        p = score_item(owned_boots[0], ctx)
        p.owned = True
        return p
    picks = [score_item(it, ctx) for it in ctx.static.items.values() if it.is_boots]
    return max(picks, key=lambda p: p.score) if picks else None


def situational(ctx: Context, pool: list[Item], build: list[Pick], n: int = 4) -> list[Pick]:
    taken = {p.item.id for p in build}
    picks = [p for p in (score_item(it, ctx) for it in pool if it.id not in taken) if p.counter >= 0.3]
    picks.sort(key=lambda p: (-p.counter, -p.score))
    return picks[:n]
