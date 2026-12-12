"""Modelo de daño y aguante: qué aporta DE VERDAD un ítem a ESTE campeón contra ESTE equipo.

Por qué existe
--------------
Antes un ítem valía la suma del oro de sus stats por un peso fijo del arquetipo. Eso no puede
explicar la sinergia, porque sumar es conmutativo: 40 % de velocidad de ataque valía lo mismo con
0 de AD que con 300. En el juego el daño es un PRODUCTO (AD × velocidad × crítico ÷ armadura),
así que la única forma de que el motor entienda "esto se multiplica con lo que ya tienes" es
calcular el daño y restar.

Cómo se mide
------------
Para cada ítem se compara el daño (y el aguante) con y sin él, con los ítems que ya llevas
puestos, y la diferencia se normaliza por el daño del campeón DESNUDO:

    gain = (output(build + ítem) - output(build)) / output(campeón solo)

La diferencia es absoluta a propósito (es lo que gana la pelea) y el divisor es fijo para que el
número siga siendo comparable entre ítems a medida que avanza la build. De aquí sale la sinergia
sin ninguna tabla: la velocidad de ataque rinde más cuando ya hay AD, el daño crítico no vale
nada con 0 % de crítico, y la armadura multiplica la vida que ya tienes.

Todo entra de los datos del parche: stats base del campeón (Data Dragon), ratios y cooldowns de
las habilidades (Meraki, ver app/kit.py) y stats de los ítems (texto del ítem). Si Riot cambia un
ítem o un ratio, el número cambia solo.

Lo que el modelo NO sabe, y por eso no se presume:
- si aciertas las habilidades, o si llegas a pegar los autoataques (se asume que sí);
- maná durante la pelea, escudos de aliados, pociones y aumentos de Mayhem;
- efectos activos con texto propio (esos los puntúa `EFFECT_COUNTERS` en scoring.py).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..kit import Ability, ChampionKit
from ..static_data import Champion

# Nivel de referencia: en ARAM las peleas de verdad pasan con las básicas al máximo y ~13 de nivel.
LEVEL = 13
# Pelea de referencia en segundos: fija cuántas veces entra cada habilidad según su cooldown, y
# cuánto pesan los autoataques. Cada objetivo del jugador usa la suya (ver MODES en scoring.py):
# reventar a alguien son ~3 s y una pelea de DPS sostenido, el doble de esta.
WINDOW = 10.0
MAX_CASTS = 3.0
# En una pelea lanzas cada habilidad al menos una vez, aunque su cooldown sea más largo que la
# ventana: por eso las definitivas cuentan completas y no en proporción.
MIN_CASTS = 1.0
# Parte de la pelea en la que de verdad estás pegando autoataques: nadie se queda quieto diez
# segundos golpeando. Es el mismo supuesto para todos los campeones, así que no cambia el orden
# entre ellos; lo que diferencia a un tirador de un mago son sus stats y sus ratios, no esto.
AUTO_UPTIME = 0.7
BASE_CRIT_MULT = 1.75   # un crítico pega 175 % del golpe
AS_CAP = 2.5
MISSING_HP = 0.5        # cuánta vida le falta al objetivo, de media, cuando pega el remate
# Mismo esquema que Riot: cada punto de resistencia reduce el daño un 1 % del valor original.
RESIST_BASE = 100.0


@dataclass(frozen=True)
class Sheet:
    """Las stats TOTALES del jugador: base al nivel de referencia + lo que suman sus ítems."""

    stats: Mapping[str, float]
    level: int = LEVEL

    def get(self, key: str) -> float:
        return float(self.stats.get(key, 0.0))

    def plus(self, extra: Mapping[str, float]) -> Sheet:
        merged = dict(self.stats)
        for k, v in extra.items():
            merged[k] = merged.get(k, 0.0) + float(v)
        return Sheet(stats=merged, level=self.level)

    @property
    def attack_speed(self) -> float:
        base = self.get("as_base") or 0.65
        return min(AS_CAP, base * (1 + self.get("as") / 100))

    @property
    def crit_mult(self) -> float:
        """Multiplicador medio del autoataque por el crítico."""
        chance = min(1.0, self.get("crit") / 100)
        return 1 + chance * (BASE_CRIT_MULT - 1 + self.get("crit_dmg") / 100)


@dataclass(frozen=True)
class Target:
    """El enemigo contra el que se mide: su vida y sus resistencias reales.

    Según el objetivo del jugador no es el mismo rival: quien quiere reventar mira al más blando
    y quien va a partir tanques, al más duro (ver `TeamProfile.foe_*`).
    """

    hp: float = 2000.0
    armor: float = 70.0
    mr: float = 60.0
    name: str = ""

    @property
    def effective_hp(self) -> float:
        """Vida efectiva contra daño mixto: con esto se decide quién es el duro y quién el blando."""
        return self.hp * (1 + (self.armor + self.mr) / 2 / RESIST_BASE)


@dataclass(frozen=True)
class Output:
    """Daño que haces en una pelea de WINDOW segundos, ya mitigado."""

    autos: float = 0.0
    abilities: float = 0.0

    @property
    def total(self) -> float:
        return self.autos + self.abilities


def growth(base: float, per_level: float, level: int) -> float:
    """Curva de crecimiento de LoL: no es lineal, los niveles tardíos suben más."""
    n = max(0, level - 1)
    return base + per_level * n * (0.7025 + 0.0175 * n)


def base_sheet(champ: Champion, level: int = LEVEL) -> Sheet:
    """El campeón desnudo al nivel de referencia. Sin datos base, un campeón promedio."""
    b = champ.base or {}
    stats = {
        "hp": growth(b.get("hp", 600.0), b.get("hp_lvl", 100.0), level),
        "armor": growth(b.get("armor", 30.0), b.get("armor_lvl", 4.5), level),
        "mr": growth(b.get("mr", 32.0), b.get("mr_lvl", 1.5), level),
        "ad": growth(b.get("ad", 62.0), b.get("ad_lvl", 3.0), level),
        "as_base": b.get("as_base", 0.65),
        # El % de velocidad de ataque por nivel usa la misma curva, y se suma como bonus.
        "as": growth(0.0, b.get("as_lvl", 2.0), level),
        "crit": b.get("crit", 0.0),
        "mana": growth(b.get("mana", 400.0), b.get("mana_lvl", 40.0), level),
        "hp_regen": growth(b.get("hp_regen", 7.0), b.get("hp_regen_lvl", 0.7), level),
    }
    return Sheet(stats=stats, level=level)


def physical_mult(sheet: Sheet, target: Target) -> float:
    """Cuánto del daño físico pasa: penetración % primero, plana después (como en el juego)."""
    armor = max(0.0, target.armor * (1 - sheet.get("armor_pen") / 100) - sheet.get("lethality"))
    return RESIST_BASE / (RESIST_BASE + armor)


def magic_mult(sheet: Sheet, target: Target) -> float:
    mr = max(0.0, target.mr * (1 - sheet.get("magic_pen_pct") / 100) - sheet.get("magic_pen"))
    return RESIST_BASE / (RESIST_BASE + mr)


def _mitigation(dtype: str, sheet: Sheet, target: Target) -> float:
    if dtype == "true":
        return 1.0
    return physical_mult(sheet, target) if dtype == "physical" else magic_mult(sheet, target)


def ability_damage(ability: Ability, sheet: Sheet, target: Target, bonus_ad: float,
                   window: float = WINDOW) -> float:
    """Daño de UNA habilidad en una pelea de `window` segundos, ya mitigado.

    El cooldown decide cuántas veces entra: una de 4 s pega 2,5 veces en 10 s, y una definitiva
    de 45 s entra una sola (MIN_CASTS). Por eso la aceleración de habilidad tiene valor real y
    medible, y por eso una ventana corta (reventar) premia el combo y no la velocidad de ataque.
    """
    r = ability.ratios
    raw = (ability.flat
           + r.get("ap", 0.0) / 100 * sheet.get("ap")
           + r.get("ad", 0.0) / 100 * sheet.get("ad")
           + r.get("bonus_ad", 0.0) / 100 * bonus_ad
           + r.get("own_hp", 0.0) / 100 * sheet.get("hp")
           + r.get("armor", 0.0) / 100 * sheet.get("armor")
           + r.get("mr", 0.0) / 100 * sheet.get("mr")
           + r.get("target_hp", 0.0) / 100 * target.hp
           + r.get("target_missing", 0.0) / 100 * target.hp * MISSING_HP)
    cd = ability.cd / (1 + sheet.get("ah") / 100) if ability.haste else ability.cd
    casts = max(MIN_CASTS, min(MAX_CASTS, window / max(cd, 1.0)))
    return raw * casts * _mitigation(ability.dtype, sheet, target)


def output(kit: ChampionKit, sheet: Sheet, target: Target, base_ad: float,
           window: float = WINDOW) -> Output:
    """Daño total en una pelea de `window` segundos: autoataques + habilidades.

    `base_ad` es el AD del campeón sin ítems, porque los ratios de "bonus AD" solo cuentan el AD
    que ponen los ítems: sin eso un ítem sin AD parecería escalar la R de Zed.
    """
    autos = (sheet.get("ad") * sheet.attack_speed * sheet.crit_mult
             * physical_mult(sheet, target) * window * AUTO_UPTIME)
    bonus_ad = max(0.0, sheet.get("ad") - base_ad)
    spells = sum(ability_damage(a, sheet, target, bonus_ad, window) for a in kit.abilities)
    return Output(autos=autos, abilities=spells)


def self_heal(kit: ChampionKit, sheet: Sheet) -> float:
    """Curación/escudo propio de las habilidades en la pelea, con el poder de curación aplicado."""
    if kit.heal_flat <= 0 and kit.heal_ap <= 0:
        return 0.0
    raw = kit.heal_flat + kit.heal_ap / 100 * sheet.get("ap")
    return raw * (1 + sheet.get("hsp") / 100) * 2  # ~2 usos en la ventana


def ehp(sheet: Sheet, ad_share: float, ap_share: float, kit: ChampionKit,
        damage: Output | None = None) -> float:
    """Vida efectiva contra el daño que de verdad hace este equipo enemigo.

    La vida y las resistencias se multiplican (eso ya es sinergia), y lo que te curas en la pelea
    cuenta como vida extra: por eso el robo de vida vale más cuando pegas más fuerte.
    """
    hp = sheet.get("hp")
    fisico = hp * (1 + sheet.get("armor") / RESIST_BASE)
    magico = hp * (1 + sheet.get("mr") / RESIST_BASE)
    total = ad_share * fisico + ap_share * magico
    if damage is not None:
        total += (sheet.get("lifesteal") / 100 * damage.autos
                  + sheet.get("omnivamp") / 100 * damage.total)
    return total + self_heal(kit, sheet)


@dataclass(frozen=True)
class Gain:
    """Lo que aporta un ítem, en tanto por uno.

    `damage`/`survival` van medidos contra el campeón DESNUDO: es la unidad con la que se
    puntúa, porque el divisor fijo mantiene comparables las diferencias absolutas (lo que de
    verdad gana la pelea) a medida que la build crece.

    `damage_now`/`survival_now` van medidos contra lo que el jugador YA lleva puesto: es lo que
    se le enseña, porque la pregunta que se hace delante de la tienda es "¿cuánto me sube ESTO
    ahora?". Con la build vacía los dos números coinciden.
    """

    damage: float = 0.0
    survival: float = 0.0
    damage_now: float = 0.0
    survival_now: float = 0.0


def gain_of(kit: ChampionKit, base: Sheet, current: Sheet, item_stats: Mapping[str, float],
            target: Target, ad_share: float, ap_share: float, window: float = WINDOW) -> Gain:
    """Cuánto suma el ítem SOBRE lo que ya llevas, medido contra el campeón sin ítems.

    `current` ya incluye los ítems de la build, así que la cuenta es la sinergia: el mismo ítem
    da un número distinto según con qué se combine.
    """
    base_ad = base.get("ad")
    after = current.plus(item_stats)
    o_before, o_after = (output(kit, current, target, base_ad, window),
                         output(kit, after, target, base_ad, window))
    o_base = output(kit, base, target, base_ad, window)
    o_ref = o_base.total or 1.0
    e_before = ehp(current, ad_share, ap_share, kit, o_before)
    e_after = ehp(after, ad_share, ap_share, kit, o_after)
    e_ref = ehp(base, ad_share, ap_share, kit, o_base) or 1.0
    return Gain(damage=(o_after.total - o_before.total) / o_ref,
                survival=(e_after - e_before) / e_ref,
                damage_now=(o_after.total - o_before.total) / (o_before.total or 1.0),
                survival_now=(e_after - e_before) / (e_before or 1.0))


# Si Meraki no respondió no hay habilidades, y sin ellas un mago valoraría solo AD y velocidad de
# ataque. Este kit de relleno mantiene el modelo usable: una rotación de tres habilidades con el
# ratio típico del arquetipo, para que AP y aceleración sigan valiendo lo que deben.
_GENERIC_RATIO = 0.75
_GENERIC_FLAT = 220.0


def generic_kit(physical: float, mana: bool = True) -> ChampionKit:
    """Kit de relleno cuando no hay datos de habilidades (tests sintéticos incluidos)."""
    dtype = "physical" if physical >= 0.5 else "magic"
    key = "bonus_ad" if physical >= 0.5 else "ap"
    abilities = tuple(
        Ability(slot=slot, name=f"Habilidad {slot}", flat=_GENERIC_FLAT, cd=cd, haste=True,
                dtype=dtype, ratios={key: _GENERIC_RATIO * 100})
        for slot, cd in (("Q", 7.0), ("W", 10.0), ("E", 12.0))
    )
    return ChampionKit(abilities=abilities, uses_mana=mana)
