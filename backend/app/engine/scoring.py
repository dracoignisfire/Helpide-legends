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
# Desde aqui un item cuenta como RESPUESTA a este equipo y no como item de todos los dias. Lo
# comparten `situational()` (que lo ensena) y `candidates()` (que lo deja entrar al pool): si
# fueran dos numeros, el motor podria proponer un hueco que no puede cubrir.
SITUATIONAL_COUNTER = 0.3
# Cuanto dura una partida cuando NO hay base de la que medirlo. Con /cache/stats.sqlite sale de
# ahi, por mapa: 19.95 min de mediana sobre 10.856 partidas de ARAM al escribir esto. Para la
# Grieta todavia no hay muestra (el crawler acaba de empezar a pedir esas colas), asi que de
# momento vale el respaldo. Son dos numeros distintos porque las partidas no se parecen, y usar
# el de ARAM en la Grieta haria que el motor dijera "ya no le da tiempo a cargarse" en el minuto
# 15 de una partida a la que le quedan otros 15.
FALLBACK_MINUTES = {"aram": 20.0, "rift": 30.0}
GAME_MINUTES = FALLBACK_MINUTES["aram"]


def fallback_minutes(map_key: str) -> float:
    return FALLBACK_MINUTES.get(map_key, GAME_MINUTES)
# Por debajo de esta parte de sus cargas, comprarlo "pronto" ya no es un argumento.
RAMP_WORTH = 0.25
# Como se nombra en una frase lo que gana un item con el tiempo.
RAMP_LABELS = {"hp": "de vida", "ap": "de poder de habilidad", "ad": "de daño de ataque",
               "mana": "de maná", "crit": "% de crítico", "omnivamp": "% de omnivampirismo",
               "armor": "de armadura", "mr": "de resistencia mágica", "as": "% de velocidad"}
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
    # Si el jugador NO eligio objetivo, el motor usa el sugerido. No es lo mismo y los textos no
    # pueden decir "elegiste": le estarian echando en cara una decision que no tomo.
    mode_confirmed: bool = False
    # Minuto de partida (None fuera de partida: seleccion de campeon o modo manual) y cuanto dura
    # una partida de ARAM, que se mide de /cache/stats.sqlite y no se escribe a mano.
    minute: float | None = None
    game_minutes: float = GAME_MINUTES
    # En que mapa se juega: decide que items hay en la tienda. El catalogo es uno solo para los
    # dos mapas (para poder nombrar cualquier item del historico), asi que filtrar es cosa de aqui.
    map_key: str = "aram"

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

    @property
    def remaining(self) -> float:
        """Minutos que probablemente le quedan a la partida. Fuera de partida, la partida entera."""
        if self.minute is None:
            return self.game_minutes
        return max(0.0, self.game_minutes - self.minute)

    def ramp_share(self, item: Item) -> float:
        """Que parte de sus cargas le va a dar tiempo a juntar si lo compras AHORA (0..1)."""
        if not item.ramp:
            return 0.0
        return min(1.0, self.remaining / max(item.ramp_minutes, 1.0))

    def stats_of(self, item: Item) -> dict[str, float]:
        """Las stats con las que vale la pena puntuarlo: las suyas MAS lo que alcanza a cargar.

        Un item que se potencia (Corazon de Acero, Baculo de la Eternidad) no vale lo mismo
        comprado en el minuto 5 que en el 18: en el 5 le da tiempo a cargarlo entero y en el 18
        casi nada. Las stats base no cambian nunca; lo que cambia es cuanto de su potencial te
        vas a quedar, y eso es lo que el motor tiene que puntuar.
        """
        share = self.ramp_share(item)
        if share <= 0:
            return item.stats
        total = dict(item.stats)
        for k, v in item.ramp.items():
            total[k] = total.get(k, 0.0) + v * share
        return total

    def gain(self, item: Item, bs: BuildState | None = None) -> Gain:
        """Lo que suma el item SOBRE lo que ya lleva puesto (de ahi sale la sinergia)."""
        current = self.base.plus(bs.stats) if bs is not None else self.base
        return gain_of(self.kit, self.base, current, self.stats_of(item), self.target,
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
    # Lo que el reloj dice de este item ("comprarlo pronto" / "ya no da tiempo"). Va aparte de
    # `reasons` porque si compitiera con ellas se quedaba fuera del top 3 casi siempre, y es
    # justo el consejo que no se puede leer en ningun otro sitio de la pantalla.
    timing: str = ""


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
    usable = {k: v for k, v in ctx.stats_of(item).items() if k in RESIDUAL_STATS}
    return stat_gold({k: v * ctx.weights.get(k, 0.0) for k, v in usable.items()}) / 1000


def counters_of(item: Item, ctx: Context,
                bs: BuildState | None = None) -> tuple[float, list[tuple[float, str]]]:
    """Lo que el ítem aporta CONTRA este equipo, y por qué, sin puntuar el resto.

    Vive aparte de `score_item` porque hay que poder preguntarlo barato: el pool de candidatos
    necesita saber si un ítem responde a ESTE rival antes de decidir si entra.
    """
    bs = bs or BuildState()
    m = ctx.spec
    total = 0.0
    reasons: list[tuple[float, str]] = []
    for fx in sorted(item.effects):
        fn = EFFECT_COUNTERS.get(fx)
        if fn is None:
            continue
        value, why = fn(ctx.enemy)
        value *= m.def_fx if fx in DEFENSIVE_EFFECTS else m.off_fx
        if bs.effects[fx]:
            value *= 0.15  # efecto ya cubierto
        if value > 0.05:
            total += value
            reasons.append((value, why))
    for value, why in _stat_counters(item, ctx):
        value *= m.off_fx
        if value > 0.05:
            total += value
            reasons.append((value, why))
    return total, reasons


def timing_note(item: Item, ctx: Context) -> str:
    """Qué dice el reloj sobre este ítem. "" si el reloj no tiene nada que decir.

    Es el consejo que no se puede leer en ningún otro sitio: un ítem que se potencia mientras lo
    llevas rinde más comprado pronto, y pasado cierto punto comprarlo ya no tiene sentido porque
    no le va a dar tiempo a cargarse.
    """
    if not item.ramp:
        return ""
    share = ctx.ramp_share(item)
    ganado = {k: v * share for k, v in item.ramp.items()}
    texto = ", ".join(f"+{round(v)} {RAMP_LABELS.get(k, k)}"
                      for k, v in sorted(ganado.items(), key=lambda kv: -kv[1]) if round(v) > 0)
    quedan = f" (quedan ~{round(ctx.remaining)} min)" if ctx.minute is not None else ""
    if share >= RAMP_WORTH and texto:
        return f"Cómpralo pronto: se potencia mientras lo llevas y suma {texto}{quedan}"
    if ctx.minute is not None:
        return (f"Se potencia con el tiempo y ya quedan ~{round(ctx.remaining)} min: comprado "
                f"ahora te quedarías con poco de sus cargas")
    return ""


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
    # El freno al apilamiento: la vida efectiva se multiplica, asi que el modelo por si solo nunca
    # pararia de comprar resistencias. SOLO en modos de dano, que es donde apilar la quinta pieza
    # defensiva es un error. En Tanquear apilar ES el objetivo, y aplicarlo ahi cancelaba
    # justamente la multiplicacion que hay que explicar: por eso las builds de tanque salian sin
    # ninguna sinergia que ensenar, aunque vida y armadura se multipliquen de verdad.
    if is_damage_mode(ctx.mode):
        def_mult /= 1 + 0.35 * bs.defensive
    total = m.off * offense + def_mult * defense + _residual(item, ctx)
    if gain.damage_now >= 0.04:
        reasons.append((m.off * offense,
                        f"+{round(gain.damage_now * 100)} % de daño sobre lo que ya llevas"))
    if gain.survival_now >= 0.04:
        reasons.append((def_mult * defense,
                        f"+{round(gain.survival_now * 100)} % de aguante sobre lo que ya llevas"))
    counter, counter_reasons = counters_of(item, ctx, bs)
    reasons += counter_reasons
    total += counter
    timing = timing_note(item, ctx)
    if any(item.stats.get(k) and bs.stats[k] for k in EXCLUSIVE_STATS):
        total *= 0.4
    prior = ctx.priors.get(item.id, 0.0)
    if prior:
        total += 0.8 * prior
        why = ctx.prior_reasons.get(item.id) or "Habitual en las builds de tu campeón"
        reasons.append((0.8 * prior, why))
    reasons.sort(key=lambda r: -r[0])
    return Pick(item=item, score=round(total, 3), reasons=[w for _, w in reasons[:3]],
                counter=round(counter, 3), damage=round(gain.damage_now, 4),
                survival=round(gain.survival_now, 4), timing=timing)


def in_shop(ctx: Context) -> list[Item]:
    """Lo que de verdad se puede comprar en esta partida: el catalogo menos lo de otro mapa."""
    return [it for it in ctx.static.items.values() if ctx.map_key in it.maps]


def boots_in_shop(ctx: Context) -> list[Item]:
    return [it for it in in_shop(ctx) if it.is_boots]


def candidates(ctx: Context) -> list[Item]:
    """El conjunto de ítems entre los que el motor puede elegir.

    Con datos reales el NÚCLEO lo manda la gente (pick rate >= 3 %): para el ítem de todos los
    días, lo que compran miles de partidas gana a cualquier regla de elegibilidad.

    Pero el pick rate es popularidad, y un ítem situacional es por definición de pick rate bajo:
    solo se compra cuando hace falta. Filtrar por popularidad borraba justo la clase de ítem que
    esta pantalla existe para encontrar. Medido en la partida de Sona: 492 partidas -> 16 ítems de
    pool, y el Reloj de Arena de Zhonya (counter 0.90 contra Brand y Zed, +13 % de daño y +13 % de
    aguante) quedaba fuera por un 1.2 % de pick rate, mientras la app imprimía "a tu build le
    falta un salvavidas contra el burst" sin nada debajo que comprarlo.

    Así que los ítems que responden a ESTE rival vuelven a entrar aunque casi nadie los compre,
    con el mismo corte con el que `situational()` decide qué enseñar: si el motor lo va a
    proponer como respuesta, tiene que poder elegirlo.
    """
    sin_botas = [it for it in in_shop(ctx) if not it.is_boots]
    if ctx.pool_ids is None:
        return [it for it in sin_botas if eligible(it, ctx)]
    nucleo = [it for it in sin_botas if it.id in ctx.pool_ids]
    respuestas = [it for it in sin_botas
                  if it.id not in ctx.pool_ids and eligible(it, ctx)
                  and counters_of(it, ctx)[0] >= SITUATIONAL_COUNTER]
    return nucleo + respuestas


# Una mejora tiene que ganar por algo mas que el redondeo para justificar cambiar la build.
SWAP_EPS = 0.02
# Dentro de esta franja de puntuacion dos items se consideran empatados, y el desempate es no
# repetir un efecto que la build ya tiene. No es una penalizacion inventada: el motor ya da por
# bueno que un efecto repetido no aporta (x0.15 en el counter), asi que si el efecto no suma, lo
# unico que queda es el empate de stats, y ahi conviene el que si trae algo nuevo. Sin esto el
# motor juntaba dos escudos magicos o dos anti-autoataque y luego el aviso de al lado decia "su
# efecto ya lo tenias", que es exactamente la contradiccion que se quiere evitar.
TIE_BAND = 0.04


def _state_of(items: list[Item]) -> BuildState:
    bs = BuildState()
    for it in items:
        bs.add(it)
    return bs


def _redundant(item: Item, bs: BuildState) -> bool:
    """Su efecto especial ya lo da otro item de la build."""
    return bool(item.effects) and all(bs.effects[fx] for fx in item.effects)


def best_of(ctx: Context, options: list[Item], bs: BuildState) -> Pick | None:
    """El mejor item para un hueco, desempatando contra los efectos repetidos.

    Dentro de TIE_BAND los items estan empatados en lo que el modelo sabe medir; ahi decide no
    duplicar lo que la build ya trae.
    """
    picks = [score_item(it, ctx, bs) for it in options]
    if not picks:
        return None
    mejor = max(picks, key=lambda p: p.score)
    empatados = [p for p in picks if p.score >= mejor.score - TIE_BAND]
    nuevos = [p for p in empatados if not _redundant(p.item, bs)]
    return max(nuevos or empatados, key=lambda p: p.score)


def improve(ctx: Context, picks: list[Pick], pool: list[Item],
            context: list[Item] | None = None, rounds: int = 2) -> list[Pick]:
    """Repasa la build ya armada mirando cada hueco con los OTROS cinco puestos.

    El greedy elige cada ítem viendo solo los anteriores, nunca los posteriores: el mejor segundo
    ítem puede no ser el mejor dentro de la build completa. Por eso el motor podía recomendar algo
    que su propio veredicto (`judge`, que sí mira la build entera) llamaría "mejorable" —pasaba en
    7 de cada 60 partidas de prueba— y por eso las razones de un ítem podían no cuadrar con los
    ítems que acabaron a su lado.

    De paso cada Pick se vuelve a puntuar en el contexto final, así que lo que se lee
    ("+18 % de daño sobre lo que ya llevas") es cierto para ESTA build y no para la build a medias
    en la que se eligió.
    """
    libres = [i for i, p in enumerate(picks) if not p.owned]
    for _ in range(rounds):
        cambio = False
        for i in libres:
            otros = [p.item for j, p in enumerate(picks) if j != i] + list(context or [])
            bs = _state_of(otros)
            ajenos = {it.id for it in otros}
            actual = score_item(picks[i].item, ctx, bs)
            mejor = best_of(ctx, [it for it in pool if it.id not in ajenos], bs)
            # Cambiar tambien si empatan pero el actual repite un efecto y el otro no: el aviso
            # "su efecto ya lo tenias" no puede quedarse encima de la propia recomendacion.
            vale = mejor is not None and (
                mejor.score > actual.score + SWAP_EPS
                or (mejor.item.id != picks[i].item.id
                    and _redundant(picks[i].item, bs) and not _redundant(mejor.item, bs)))
            if vale and mejor is not None:
                picks[i], cambio = mejor, True
            else:
                picks[i] = actual
        if not cambio:
            break
    return picks


def _order_key(p: Pick, ctx: Context) -> tuple[bool, bool, float]:
    """En qué orden comprar lo elegido.

    Dos reglas, las dos por el mismo motivo —que el valor de un ítem depende de CUÁNDO lo
    tienes—: lo que se potencia mientras lo llevas va primero (cada minuto de más son cargas), y
    la penetración porcentual y el daño crítico van al final porque multiplican lo que ya tengas
    y al principio no hay nada que multiplicar.

    Lo primero solo mientras quede partida para cargarlo: en el minuto 18 adelantar un ítem de
    cargas ya no gana nada, y el orden vuelve a mandarlo el score.
    """
    pronto = bool(p.item.ramp) and ctx.ramp_share(p.item) >= RAMP_WORTH
    tarde = any(p.item.stats.get(k) for k in LATE_STATS)
    return (not pronto, tarde, -p.score)


def assemble(ctx: Context, pool: list[Item], owned: list[Item], slots: int = 5,
             exclude: set[int] | frozenset[int] = frozenset(),
             context: list[Item] | None = None) -> list[Pick]:
    """Los `slots` ítems de la build. `context` son ítems que cuentan pero no ocupan hueco
    (las botas): si no entraran en la cuenta, la build se armaría como si el jugador fuera
    descalzo y luego el veredicto, que sí las ve, no cuadraría con la recomendación."""
    alrededor = list(context or [])
    bs = _state_of(alrededor)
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
        best = best_of(ctx, remaining, bs)
        if best is None:
            break
        new.append(best)
        bs.add(best.item)
        remaining = [it for it in remaining if it.id != best.item.id]
    # Lo ya comprado no se toca (es un hecho, no una sugerencia) pero SÍ cuenta como contexto.
    todos = improve(ctx, fixed + new, [it for it in pool if it.id not in set(exclude)], alrededor)
    fijos = [p for p in todos if p.owned]
    nuevos = [p for p in todos if not p.owned]
    nuevos.sort(key=lambda p: _order_key(p, ctx))
    return fijos + nuevos


def best_boots(ctx: Context, owned_boots: list[Item], context: list[Item] | None = None) -> Pick | None:
    """Las botas, vistas CON la build puesta.

    Elegirlas en el vacío es lo que hacía que el motor recomendara unas Punteras de Acero
    Revestidas junto a una Cota de Espinas y su propio veredicto las bajara al 3.º puesto de 7:
    el anti-autoataque ya lo daba la cota, y las botas solo se enteraban si veían la build.
    """
    bs = _state_of(context or [])
    if owned_boots:
        p = score_item(owned_boots[0], ctx, bs)
        p.owned = True
        return p
    return best_of(ctx, boots_in_shop(ctx), bs)


def assemble_with_boots(ctx: Context, pool: list[Item], owned_main: list[Item],
                        owned_boots: list[Item], slots: int = 5,
                        exclude: set[int] | frozenset[int] = frozenset(),
                        ) -> tuple[Pick | None, list[Pick]]:
    """Botas + build, cada una viendo a la otra.

    Hay un huevo y una gallina: las botas dependen de la build y la build de las botas. Se
    resuelve en dos pasadas (botas a ciegas -> build con botas -> botas con build -> repaso de la
    build), que es suficiente para que las dos cuadren entre sí y con el veredicto.
    """
    boots = best_boots(ctx, owned_boots)
    picks: list[Pick] = []
    for _ in range(3):
        picks = assemble(ctx, pool, owned_main, slots, exclude,
                         context=[boots.item] if boots is not None else None)
        siguientes = best_boots(ctx, owned_boots, context=[p.item for p in picks])
        if siguientes is None or (boots is not None and siguientes.item.id == boots.item.id):
            boots = siguientes or boots
            break
        boots = siguientes
    return boots, picks


def situational(ctx: Context, pool: list[Item], build: list[Pick], n: int = 4) -> list[Pick]:
    taken = {p.item.id for p in build}
    picks = [p for p in (score_item(it, ctx) for it in pool if it.id not in taken)
             if p.counter >= SITUATIONAL_COUNTER]
    picks.sort(key=lambda p: (-p.counter, -p.score))
    return picks[:n]
