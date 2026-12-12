"""Puntuacion explicable de items y armado de builds.

La ofensiva y la defensa NO se suman por oro: se calculan con el modelo de `damage.py`, que
simula el dano y el aguante del campeon con y sin el item, contando los items que ya lleva. Asi
la sinergia sale del calculo (la velocidad de ataque rinde mas con AD, la armadura multiplica la
vida) en vez de una tabla. Los pesos por arquetipo siguen aqui solo para lo que el modelo no
simula: elegibilidad, el "encaja con tu campeon" y las stats sin modelo (movimiento, mana...).
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from ..kit import ChampionKit
from ..static_data import Champion, Item, StaticData
from .damage import Gain, Sheet, Target, base_sheet, gain_of, generic_kit
from .profiles import FRONTLINE, GOLD_VALUE, OFFENSE_WEIGHTS, TeamProfile, stat_gold

DEFENSE_STATS = frozenset({"hp", "armor", "mr", "tenacity", "hp_regen"})
DEFENSIVE_EFFECTS = frozenset({"stasis", "spellshield", "revive", "lifeline", "cleanse",
                               "anti_crit", "anti_as", "anti_aa", "magic_shield"})
LATE_STATS = ("armor_pen", "magic_pen_pct", "crit_dmg")
EXCLUSIVE_STATS = ("armor_pen", "magic_pen_pct")
@dataclass(frozen=True)
class ModeSpec:
    """Un objetivo del jugador: cómo se pesa el score y, sobre todo, CÓMO se mide la pelea.

    Lo que hace que dos modos no den la misma build no son los pesos, es `window` y `target`:
    - `window`: cuánto dura la pelea de referencia. Reventar son 3 s (un combo: cada habilidad
      entra una vez y los autoataques casi no cuentan), DPS son 16 s (los autoataques y la
      velocidad de ataque mandan, y las habilidades cortas entran varias veces).
    - `target`: contra quién se mide. Reventar apunta al más blando del equipo enemigo y
      antitanque al más duro, así que el daño por % de vida y la penetración cambian de valor
      solos, sin reglas aparte.
    """

    label: str
    icon: str
    hint: str
    # Como se dice el objetivo dentro de una frase: "elegiste <verb>". La etiqueta sola no sirve
    # ("elegiste dps").
    verb: str
    off: float
    defense: float
    off_fx: float
    def_fx: float
    window: float
    target: str  # avg | tanky | squishy


# Los cinco objetivos, en el orden en que se enseñan (de aguantar a pegar).
MODES: dict[str, ModeSpec] = {
    "tank": ModeSpec(
        label="Tanquear", verb="tanquear", icon="🛡️", hint="Aguantar el daño del equipo y no caer",
        off=0.35, defense=1.0, off_fx=0.7, def_fx=1.0, window=10.0, target="avg"),
    "bruiser": ModeSpec(
        label="Luchar", verb="luchar", icon="🥊", hint="Pegar de cerca sin caerte en la pelea",
        off=0.8, defense=0.7, off_fx=0.9, def_fx=0.8, window=12.0, target="avg"),
    "dps": ModeSpec(
        label="DPS", verb="hacer daño sostenido", icon="🗡️", hint="Daño sostenido: autoataques y peleas largas",
        off=1.0, defense=0.25, off_fx=1.0, def_fx=0.55, window=16.0, target="avg"),
    "burst": ModeSpec(
        label="Reventar", verb="reventar", icon="💥", hint="Matar de un combo al más blando",
        off=1.0, defense=0.2, off_fx=1.0, def_fx=0.5, window=3.0, target="squishy"),
    "antitank": ModeSpec(
        label="Antitanque", verb="partir tanques", icon="🪓", hint="Derretir a los que tienen mucha vida",
        off=1.0, defense=0.3, off_fx=1.2, def_fx=0.5, window=12.0, target="tanky"),
}
MODE_LABELS = {key: spec.label for key, spec in MODES.items()}
# "damage" era el único modo de daño cuando solo había dos objetivos. Sigue valiendo (lo hay
# guardado en games.sqlite y lo puede mandar un cliente viejo) y entra como DPS.
LEGACY_MODES = {"damage": "dps"}
# Debajo de esto un modo es de daño: sirve para los avisos ("es defensivo y elegiste pegar")
# sin tener que enumerar los modos en cada sitio.
DEFENSIVE_MODE = 0.6


def normalize_mode(value: str | None) -> str | None:
    """Un modo válido, o None. Traduce los ids viejos y descarta cualquier otra cosa."""
    if value is None:
        return None
    key = LEGACY_MODES.get(value, value)
    return key if key in MODES else None


def is_damage_mode(mode: str) -> bool:
    return MODES[mode].defense < DEFENSIVE_MODE
# Lo que el modelo de dano SI simula. El resto se sigue valorando por oro x peso del arquetipo,
# porque el modelo no sabe nada de ellas (ver RESIDUAL_STATS).
MODEL_STATS = frozenset({"ad", "ap", "as", "crit", "crit_dmg", "hp", "armor", "mr", "ah",
                         "lethality", "armor_pen", "magic_pen", "magic_pen_pct",
                         "lifesteal", "omnivamp", "hsp"})
RESIDUAL_STATS = frozenset(GOLD_VALUE) - MODEL_STATS
# Las ganancias del modelo son relativas al campeon desnudo (+0.30 = "un 30 % mas de dano").
# Esta escala las lleva al rango en el que ya estaban los counters y los priors, para no tener
# que recalibrar todo lo demas.
MODEL_SCALE = 5.0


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
    physical: float = 0.5

    def __post_init__(self) -> None:
        """Deja listo el modelo de dano: kit del campeon, stats base y el enemigo medio.

        Se arma aqui y no en cada llamada porque `score_item` se llama cientos de veces por
        pantalla, y porque asi cualquier Context (tests incluidos) tiene el modelo completo.
        """
        # Un modo viejo ("damage") o desconocido entra como DPS: el Context es lo mas bajo del
        # motor y es el sitio donde tiene que quedar saneado, venga de la API, de un estado
        # guardado o de un test.
        self.mode = normalize_mode(self.mode) or "dps"
        # `real_kit` separa "tengo los ratios del campeon" de "tengo algo con lo que calcular":
        # sin Meraki se usa un kit de relleno para no dejar de puntuar, pero las frases que
        # citan ratios concretos se callan (ver synergy.kit_notes).
        self.real_kit: bool = self.me.kit.known
        self.kit: ChampionKit = self.me.kit if self.real_kit else generic_kit(self.physical)
        self.base: Sheet = base_sheet(self.me)
        self.spec: ModeSpec = MODES[self.mode]
        self.target: Target = target_of(self.enemy, self.mode)

    def gain(self, item: Item, bs: BuildState | None = None) -> Gain:
        """Lo que suma el item SOBRE lo que ya lleva puesto (de ahi sale la sinergia)."""
        current = self.base.plus(bs.stats) if bs is not None else self.base
        return gain_of(self.kit, self.base, current, item.stats, self.target,
                       self.enemy.ad_share, self.enemy.ap_share, self.spec.window)


def target_of(enemy: TeamProfile, mode: str) -> Target:
    """Contra quien se mide, segun el objetivo: el medio, el mas duro o el mas blando.

    Si no se conocen los enemigos (seleccion de campeon) se usa el objetivo por defecto, que es
    un campeon promedio: la build base no puede inventarse resistencias.
    """
    if enemy.size == 0:
        return Target(name="un campeón promedio")
    return {"tanky": enemy.foe_tanky, "squishy": enemy.foe_squishy}.get(
        MODES[mode].target, enemy.foe_avg)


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
    # Lo que el modelo dice que aporta SOBRE lo que ya lleva puesto, para ensenarlo tal cual:
    # +0.30 = "+30 % de dano". No es lo que puntua (ver damage.Gain), es lo que se lee.
    damage: float = 0.0
    survival: float = 0.0


def is_defensive(item: Item) -> bool:
    total = stat_gold(item.stats)
    return ((total > 0 and stat_gold(item.stats, DEFENSE_STATS) >= 0.5 * total)
            or bool(item.effects & DEFENSIVE_EFFECTS))


def weights_for(archetype: str, mode: str, physical: float) -> dict[str, float]:
    w = dict(OFFENSE_WEIGHTS[archetype])
    if archetype == "tank" and is_damage_mode(mode):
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


def _stat_counters(item: Item, ctx: Context) -> list[tuple[float, str]]:
    """Lo que una stat aporta CONTRA este equipo y el modelo no termina de capturar.

    La penetración ya la cuenta el modelo (mitiga menos), pero el jugador necesita leer el
    motivo con el número del enemigo delante: por eso la razón dice cuánta armadura llevan.
    """
    s, e, w = item.stats, ctx.enemy, ctx.weights
    out: list[tuple[float, str]] = []
    armor_need = min(1.0, 0.6 * e.tank + e.bonus_armor / 120)
    mr_need = min(1.0, 0.6 * e.tank + e.bonus_mr / 120)
    if (s.get("armor_pen") or s.get("lethality")) and (w.get("armor_pen") or w.get("lethality")):
        out.append((0.9 * armor_need,
                    f"Penetración de armadura: {ctx.target.name} lleva {round(ctx.target.armor)}"))
    if (s.get("magic_pen") or s.get("magic_pen_pct")) and (w.get("magic_pen") or w.get("magic_pen_pct")):
        out.append((0.9 * mr_need,
                    f"Penetración mágica: {ctx.target.name} lleva {round(ctx.target.mr)} de RM"))
    if s.get("tenacity"):
        out.append((e.cc, f"Tenacidad contra el control de {_who(e, 'cc')}"))
    if s.get("lifesteal") or s.get("omnivamp") or s.get("hp_regen"):
        out.append((0.6 * e.poke, f"Sustento contra el poke de {_who(e, 'poke')}"))
    return out


def fit_share(item: Item, ctx: Context) -> float:
    """Cuanto del oro del item va a stats que este arquetipo aprovecha (0..1)."""
    total = stat_gold(item.stats)
    if total <= 0:
        return 0.0
    valued = sum(GOLD_VALUE.get(k, 0.0) * v for k, v in item.stats.items() if ctx.weights.get(k, 0) > 0)
    return valued / total


def _residual(item: Item, ctx: Context) -> float:
    """Valor de las stats que el modelo no simula: movimiento, mana, regeneracion, tenacidad.

    Se quedan con el metodo viejo (oro x peso del arquetipo) a proposito: es mejor eso que
    fingir que el modelo las entiende. El poder de curacion cae aqui tambien porque el modelo
    solo mide lo que te curas a ti, no lo que curas a los aliados.
    """
    usable = {k: v for k, v in item.stats.items() if k in RESIDUAL_STATS}
    return stat_gold({k: v * ctx.weights.get(k, 0.0) for k, v in usable.items()}) / 1000


def score_item(item: Item, ctx: Context, bs: BuildState | None = None) -> Pick:
    """Puntua un item para este campeon, este objetivo y este equipo enemigo.

    score = dano + aguante (los dos del modelo, con los items que ya llevas) + counters + prior.
    """
    bs = bs or BuildState()
    m = ctx.spec
    reasons: list[tuple[float, str]] = []
    gain = ctx.gain(item, bs)
    offense = MODEL_SCALE * gain.damage
    defense = MODEL_SCALE * gain.survival
    def_mult = m.defense + (0.25 if ctx.archetype in FRONTLINE and is_damage_mode(ctx.mode) else 0.0)
    # Sin esto, en modo dano un tanque seguiria apilando resistencias: la vida efectiva se
    # multiplica, asi que el modelo solo nunca frena la quinta pieza defensiva.
    def_mult /= 1 + 0.35 * bs.defensive
    total = m.off * offense + def_mult * defense + _residual(item, ctx)
    if gain.damage_now >= 0.04:
        reasons.append((m.off * offense,
                        f"+{round(gain.damage_now * 100)} % de daño sobre lo que ya llevas"))
    if gain.survival_now >= 0.04:
        reasons.append((def_mult * defense,
                        f"+{round(gain.survival_now * 100)} % de aguante sobre lo que ya llevas"))
    counter = 0.0
    for fx in sorted(item.effects):
        fn = EFFECT_COUNTERS.get(fx)
        if fn is None:
            continue
        value, why = fn(ctx.enemy)
        value *= m.def_fx if fx in DEFENSIVE_EFFECTS else m.off_fx
        if bs.effects[fx]:
            value *= 0.15  # efecto ya cubierto
        if value > 0.05:
            counter += value
            reasons.append((value, why))
    for value, why in _stat_counters(item, ctx):
        value *= m.off_fx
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
    return Pick(item=item, score=round(total, 3), reasons=[w for _, w in reasons[:3]],
                counter=round(counter, 3), damage=round(gain.damage_now, 4),
                survival=round(gain.survival_now, 4))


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
