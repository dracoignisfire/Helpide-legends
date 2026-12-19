"""Arquetipos, amenaza por campeon y perfil de equipo.

Heuristicas editables en data/champion_overrides.json.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..static_data import Champion, Item, StaticData
from .damage import Target, base_sheet
from .match import Player

GOLD_VALUE: dict[str, float] = {
    "ad": 35, "ap": 20, "as": 25, "crit": 40, "crit_dmg": 25, "hp": 2.67, "armor": 20, "mr": 20,
    "ah": 26.7, "lethality": 30, "armor_pen": 30, "magic_pen": 31, "magic_pen_pct": 30,
    "lifesteal": 37.5, "omnivamp": 40, "hsp": 50, "tenacity": 20, "ms": 12, "ms_pct": 39.5,
    "mana": 1.4, "hp_regen": 3, "mana_regen": 4,
}
ARCHETYPE_LABELS = {
    "marksman": "Tirador", "on_hit": "On-hit", "ad_caster": "Lanzador AD", "ad_assassin": "Asesino AD",
    "ad_bruiser": "Luchador AD", "ap_mage": "Mago AP", "ap_assassin": "Asesino AP",
    "ap_bruiser": "Luchador AP", "tank": "Tanque", "enchanter": "Encantador",
}
OFFENSE_WEIGHTS: dict[str, dict[str, float]] = {
    "marksman": {"ad": 1.0, "as": 0.9, "crit": 1.0, "crit_dmg": 0.8, "armor_pen": 0.7, "lifesteal": 0.4,
                 "lethality": 0.3, "ms_pct": 0.2},
    "on_hit": {"as": 1.0, "ad": 0.6, "ap": 0.5, "lifesteal": 0.4, "ms_pct": 0.2},
    "ad_caster": {"ad": 1.0, "lethality": 1.0, "ah": 0.9, "armor_pen": 0.6, "mana": 0.3},
    "ad_assassin": {"ad": 1.0, "lethality": 1.0, "ah": 0.6, "ms_pct": 0.3},
    "ad_bruiser": {"ad": 1.0, "ah": 0.8, "omnivamp": 0.6, "lifesteal": 0.3, "armor_pen": 0.5, "as": 0.3, "hp": 0.4},
    "ap_mage": {"ap": 1.0, "ah": 0.6, "magic_pen": 1.0, "magic_pen_pct": 0.8, "mana": 0.3},
    "ap_assassin": {"ap": 1.0, "magic_pen": 1.0, "magic_pen_pct": 0.9, "ah": 0.5, "ms_pct": 0.3},
    "ap_bruiser": {"ap": 1.0, "ah": 0.7, "omnivamp": 0.5, "magic_pen_pct": 0.5, "hp": 0.4},
    "tank": {"ah": 0.7, "hp": 0.6},
    "enchanter": {"hsp": 1.0, "ah": 0.9, "ap": 0.4, "mana_regen": 0.5, "mana": 0.2, "ms_pct": 0.2},
}
FRONTLINE = frozenset({"tank", "ad_bruiser", "ap_bruiser"})
SQUISHY = frozenset(OFFENSE_WEIGHTS) - FRONTLINE
_DEFAULT_DAMAGE = {"tank": 1.4, "enchanter": 1.2}  # escala Meraki 1-3; resto 2.5
# dimension -> (linea base, multiplicador) aplicado al promedio del equipo
_SCALE = {"healing": (0.0, 1.6), "shields": (0.0, 1.6), "cc": (0.4, 2.0), "burst": (0.25, 2.0),
          "poke": (0.0, 1.8), "tank": (0.0, 1.6), "autos": (0.0, 1.8), "crit": (0.0, 2.0)}
DIMENSIONS = tuple(_SCALE)


def stat_gold(stats: dict[str, float], keys: set[str] | frozenset[str] | None = None) -> float:
    return sum(GOLD_VALUE.get(k, 0.0) * v for k, v in stats.items() if keys is None or k in keys)


def in_list(static: StaticData, name: str, key: str) -> bool:
    return key in static.champ_lists.get(name, ())


def physical_share(c: Champion, static: StaticData) -> float:
    """Que parte del dano del campeon es fisico.

    Con datos de habilidades manda el kit, que lo dice exacto (el tipo de dano de cada
    habilidad, ponderado por su tamano); la heuristica de `info` + tipo adaptativo sigue
    pesando porque los autoataques tambien son dano fisico y el kit no los cuenta.
    """
    forced = (static.champ_overrides.get("physical_share") or {}).get(c.key)
    if isinstance(forced, (int, float)):
        return float(forced)
    attack, magic = float(c.info.get("attack", 5)), float(c.info.get("magic", 5))
    share = attack / (attack + magic) if attack + magic > 0 else 0.5
    if c.adaptive == "PHYSICAL_DAMAGE":
        share = 0.5 * share + 0.5 * 0.85
    elif c.adaptive == "MAGIC_DAMAGE":
        share = 0.5 * share + 0.5 * 0.15
    if c.kit.known:
        share = 0.45 * share + 0.55 * (1 - c.kit.magic_share)
    return round(min(max(share, 0.0), 1.0), 2)


def archetype_of(c: Champion, static: StaticData) -> str:
    forced = (static.champ_overrides.get("archetype") or {}).get(c.key)
    if forced in ARCHETYPE_LABELS:
        return forced
    phys = physical_share(c, static) >= 0.5
    roles, tags = set(c.roles), set(c.tags)
    if "ENCHANTER" in roles:
        return "enchanter"
    if "MARKSMAN" in roles:
        return "marksman" if phys else "ap_mage"
    if roles & {"VANGUARD", "WARDEN"}:
        return "tank"
    if roles & {"JUGGERNAUT", "DIVER", "SKIRMISHER"}:
        return "ad_bruiser" if phys else "ap_bruiser"
    if "ASSASSIN" in roles:
        return "ad_assassin" if phys else "ap_assassin"
    if roles & {"BURST", "BATTLEMAGE", "ARTILLERY", "MAGE"}:
        return "ad_caster" if phys else "ap_mage"
    if "CATCHER" in roles:
        return "tank" if c.info.get("defense", 0) >= 5 else ("ad_caster" if phys else "ap_mage")
    if "Marksman" in tags:
        return "marksman" if phys else "ap_mage"
    if "Tank" in tags:
        return "tank"
    if "Assassin" in tags:
        return "ad_assassin" if phys else "ap_assassin"
    if "Fighter" in tags:
        return "ad_bruiser" if phys else "ap_bruiser"
    if "Support" in tags:
        return "enchanter"
    return "ad_caster" if phys else "ap_mage"


@dataclass
class Threat:
    physical: float
    magic: float
    healing: float
    shields: float
    cc: float
    burst: float
    poke: float
    tank: float
    autos: float
    crit: float


def aram_mods(c: Champion, map_key: str) -> dict[str, float]:
    """Los multiplicadores que Riot le aplica al campeon EN ARAM.

    En la Grieta no existen: aplicarlos ahi falsea el perfil del equipo (a un campeon con -10 %
    de dano en ARAM le estariamos quitando dano en una partida donde lo tiene entero).
    """
    return c.aram if map_key == "aram" else {}


def threat_of(c: Champion, static: StaticData, items: list[Item], map_key: str = "aram") -> Threat:
    arche = archetype_of(c, static)
    legend = [i for i in items if not i.is_boots]
    mods = aram_mods(c, map_key)
    dmg = float(c.ratings.get("damage") or _DEFAULT_DAMAGE.get(arche, 2.5)) / 3 * mods.get("dmg_dealt", 1.0)
    phys = physical_share(c, static)
    ad_gold = sum(stat_gold(i.stats, {"ad", "lethality", "crit", "as", "armor_pen"}) for i in legend)
    ap_gold = sum(stat_gold(i.stats, {"ap", "magic_pen", "magic_pen_pct"}) for i in legend)
    if ad_gold + ap_gold > 0:  # los items comprados corrigen el tipo de dano real
        w = min(0.6, 0.2 * len(legend))
        phys = (1 - w) * phys + w * ad_gold / (ad_gold + ap_gold)
    healing = 1.0 if in_list(static, "heavy_healing", c.key) else (
        0.35 if arche in ("ad_bruiser", "ap_bruiser", "enchanter") else 0.0)
    healing += 0.25 * sum(1 for i in legend if i.stats.get("lifesteal") or i.stats.get("omnivamp"))
    healing *= mods.get("healing", 1.0)
    shields = 1.0 if in_list(static, "heavy_shields", c.key) else (0.4 if arche == "enchanter" else 0.0)
    shields *= mods.get("shielding", 1.0)
    cc = float(c.ratings.get("control") or (2.2 if arche in ("tank", "enchanter") else 1.4)) / 3
    burst = 1.0 if arche in ("ad_assassin", "ap_assassin") or "BURST" in c.roles else 0.25
    poke = 1.0 if in_list(static, "poke", c.key) or "ARTILLERY" in c.roles else 0.0
    tank = 1.0 if arche == "tank" else (0.5 if arche in ("ad_bruiser", "ap_bruiser") else 0.0)
    tank += 0.1 * sum(1 for i in legend if i.stats.get("armor", 0) + i.stats.get("mr", 0) >= 40)
    tank /= max(mods.get("dmg_taken", 1.0), 0.5)
    autos = 1.0 if arche in ("marksman", "on_hit") or in_list(static, "auto_attackers", c.key) else 0.0
    crit = 1.0 if arche == "marksman" else (0.8 if any(i.stats.get("crit") for i in legend) else 0.0)
    return Threat(physical=dmg * phys, magic=dmg * (1 - phys), healing=min(healing, 1.5),
                  shields=min(shields, 1.2), cc=cc, burst=burst, poke=poke, tank=min(tank, 1.3),
                  autos=autos, crit=crit)


@dataclass
class TeamProfile:
    ad_share: float = 0.5
    ap_share: float = 0.5
    healing: float = 0.0
    shields: float = 0.0
    cc: float = 0.0
    burst: float = 0.0
    poke: float = 0.0
    tank: float = 0.0
    autos: float = 0.0
    crit: float = 0.0
    bonus_armor: float = 0.0
    bonus_mr: float = 0.0
    # Valores REALES del enemigo medio al nivel de referencia (base del campeon + sus items):
    # con esto el modelo de dano sabe contra que esta pegando, no solo "tienen mucha armadura".
    hp: float = 0.0
    armor: float = 0.0
    mr: float = 0.0
    # Contra quien se mide, segun el objetivo del jugador: el medio, el mas duro (para partir
    # tanques) y el mas blando (para reventar). Los tres salen de sus campeones y de sus items.
    foe_avg: Target = field(default_factory=Target)
    foe_tanky: Target = field(default_factory=Target)
    foe_squishy: Target = field(default_factory=Target)
    size: int = 0
    top: dict[str, list[str]] = field(default_factory=dict)


# Perfiles de equipo enemigo por los que la fase 2 condiciona el winrate.
# La definicion vive aqui para que el agregado de stats y el recomendador usen el mismo corte.
CONDITION_LABELS = {
    "healing": "con mucha curación",
    "ad": "con daño sobre todo físico",
    "ap": "con daño sobre todo mágico",
    "burst": "con mucho daño explosivo",
}
CONDITIONS = tuple(CONDITION_LABELS)


def enemy_conditions(tp: TeamProfile) -> set[str]:
    """Etiquetas del equipo enemigo: curación alta, AD>65 %, AP>65 %, burst alto."""
    if tp.size == 0:
        return set()
    out = set()
    if tp.healing >= 0.5:
        out.add("healing")
    if tp.ad_share >= 0.65:
        out.add("ad")
    if tp.ap_share >= 0.65:
        out.add("ap")
    if tp.burst >= 0.5:
        out.add("burst")
    return out


def _foe(c: Champion, items: list[Item]) -> Target:
    """Un enemigo concreto: su vida y sus resistencias al nivel de referencia, con sus items."""
    sheet = base_sheet(c)
    return Target(hp=sheet.get("hp") + sum(i.stats.get("hp", 0.0) for i in items),
                  armor=sheet.get("armor") + sum(i.stats.get("armor", 0.0) for i in items),
                  mr=sheet.get("mr") + sum(i.stats.get("mr", 0.0) for i in items),
                  name=c.name)


def team_profile(players: list[Player], static: StaticData, map_key: str = "aram") -> TeamProfile:
    rows = []
    for p in players:
        c = static.champions.get(p.key)
        if c is None:
            continue
        items = [static.items[i] for i in p.items if i in static.items]
        rows.append((c, threat_of(c, static, items, map_key), items))
    if not rows:
        return TeamProfile()
    n = len(rows)
    phys = sum(t.physical for _, t, _ in rows)
    mag = sum(t.magic for _, t, _ in rows)
    tp = TeamProfile(size=n)
    if phys + mag > 0:
        tp.ad_share = round(phys / (phys + mag), 2)
        tp.ap_share = round(1 - tp.ad_share, 2)
    for dim, (base, mult) in _SCALE.items():
        values = [(getattr(t, dim), c.name) for c, t, _ in rows]
        avg = sum(v for v, _ in values) / n
        setattr(tp, dim, round(min(1.0, max(0.0, (avg - base) * mult)), 2))
        tp.top[dim] = [name for v, name in sorted(values, key=lambda x: -x[0]) if v >= 0.5][:3]
    tp.bonus_armor = sum(i.stats.get("armor", 0) for _, _, its in rows for i in its) / n
    tp.bonus_mr = sum(i.stats.get("mr", 0) for _, _, its in rows for i in its) / n
    fichas = [_foe(c, its) for c, _, its in rows]
    tp.hp = round(sum(f.hp for f in fichas) / n, 1)
    tp.armor = round(sum(f.armor for f in fichas) / n, 1)
    tp.mr = round(sum(f.mr for f in fichas) / n, 1)
    tp.foe_avg = Target(hp=tp.hp, armor=tp.armor, mr=tp.mr, name="el enemigo medio")
    tp.foe_tanky = max(fichas, key=lambda f: f.effective_hp)
    tp.foe_squishy = min(fichas, key=lambda f: f.effective_hp)
    return tp
