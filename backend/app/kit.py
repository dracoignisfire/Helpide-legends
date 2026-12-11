"""Kit del campeón: con qué escalan sus habilidades, sacado de los datos de Meraki.

Es la pieza que faltaba para hablar de sinergia de verdad. Hasta ahora el motor sabía qué stats
tiene un ítem y qué arquetipo es el campeón, pero no que la E de Jinx escala 100 % con AP o que
la R de Sett pega con su propia vida. Sin eso "este ítem tiene sinergia con tu campeón" sería una
frase, no un cálculo.

Todo sale de `abilities` de Meraki (nombres de atributo + `modifiers` con sus `units`), así que
cuando Riot cambie un ratio en un parche el número cambia solo: aquí no hay ratios escritos a mano.
Si Meraki no responde, el kit queda vacío y el motor vuelve a las heurísticas de `profiles`.

Lo que NO se puede sacar de estos datos, y por eso no se finge:
- cuántas veces aciertas cada habilidad (se asume que aciertan);
- el maná real durante la pelea (los costes están, pero no el maná disponible);
- escudos y curaciones de aliados por separado (el escudo propio y el ajeno se mezclan).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Un atributo de `leveling` es daño si lo dice su nombre. Se descartan los que describen el mismo
# golpe por lo bajo ("Minimum Damage") o lo que no es daño al campeón ("Minion Damage").
_DAMAGE_ATTR = re.compile(r"damage", re.I)
# "... with Infinity Edge" o "... with Death's Daughter" son variantes del mismo golpe con un
# item o una parte concreta de la habilidad: contarlas duplicaria el dano, y en el caso del Filo
# del Infinito el modelo se morderia la cola (el item subiria su propio ratio).
_SKIP_ATTR = re.compile(r"reduc|increas|minion|monster|minimum|per tick|per second"
                        r"|bonus damage per|\bwith\b", re.I)
_HEAL_ATTR = re.compile(r"\bheal\b|healing", re.I)
_SHIELD_ATTR = re.compile(r"shield", re.I)
# "% per 100 AP" es un escalado de un escalado (p. ej. más % de vida por cada 100 de AP): el
# modelo no lo soporta y meterlo como ratio normal inflaría el daño muchísimo.
_PER_100 = re.compile(r"per 100", re.I)
# Orden importante: "bonus AD" antes que "AD", y la vida del objetivo antes que la propia.
_UNITS = (
    (re.compile(r"target'?s?\s+(maximum|max|current)\s+health", re.I), "target_hp"),
    (re.compile(r"target'?s?\s+missing\s+health", re.I), "target_missing"),
    (re.compile(r"bonus\s+health", re.I), "own_hp"),
    (re.compile(r"(maximum|max|missing)\s+health", re.I), "own_hp"),
    (re.compile(r"bonus\s+ad\b", re.I), "bonus_ad"),
    (re.compile(r"\bad\b", re.I), "ad"),
    (re.compile(r"\bap\b", re.I), "ap"),
    (re.compile(r"armor", re.I), "armor"),
    (re.compile(r"magic\s+resist", re.I), "mr"),
)
RATIO_KEYS = ("ap", "ad", "bonus_ad", "own_hp", "armor", "mr", "target_hp", "target_missing")
_DAMAGE_TYPES = {"PHYSICAL_DAMAGE": "physical", "MAGIC_DAMAGE": "magic", "TRUE_DAMAGE": "true"}
# Las habilidades sin cooldown (pasivas, modificadores de autoataque) entran una vez en la pelea.
NO_CD = 10.0


@dataclass(frozen=True)
class Ability:
    """Una habilidad reducida a lo que hace falta para estimar daño.

    `flat` y `ratios` son los del rango más alto: en ARAM se llega a nivel 18 y las básicas están
    al máximo casi toda la partida.
    """

    slot: str
    name: str
    flat: float
    cd: float
    haste: bool          # la reduce la aceleración de habilidad
    dtype: str           # physical | magic | true
    ratios: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class ChampionKit:
    """Las habilidades del campeón + lo que resume su forma de hacer daño."""

    abilities: tuple[Ability, ...] = ()
    heal_flat: float = 0.0      # curación/escudo propio por rotación, parte fija
    heal_ap: float = 0.0        # ...y su ratio de AP (en %)
    uses_mana: bool = False

    @property
    def known(self) -> bool:
        """False cuando Meraki no respondió: el motor tiene que volver a las heurísticas."""
        return bool(self.abilities)

    def ratio(self, key: str) -> float:
        return sum(a.ratios.get(key, 0.0) for a in self.abilities)

    @property
    def magic_share(self) -> float:
        """Qué parte del daño de las habilidades es mágico (el daño verdadero no cuenta).

        Se pondera por el tamaño de cada habilidad, no por cuántas hay: una R enorme pesa más
        que dos habilidades chicas.
        """
        peso = {"physical": 0.0, "magic": 0.0}
        for a in self.abilities:
            if a.dtype in peso:
                peso[a.dtype] += a.flat + sum(a.ratios.values())
        total = peso["physical"] + peso["magic"]
        return round(peso["magic"] / total, 3) if total > 0 else 0.5


def _max_value(modifier: dict[str, Any]) -> tuple[float, str]:
    """El valor del rango más alto de un modificador, con su unidad."""
    values = [float(v) for v in (modifier.get("values") or []) if isinstance(v, (int, float))]
    units = [str(u) for u in (modifier.get("units") or [])]
    if not values:
        return 0.0, ""
    i = max(range(len(values)), key=lambda j: values[j])
    return values[i], units[i] if i < len(units) else (units[-1] if units else "")


def _unit_key(unit: str) -> str | None:
    if _PER_100.search(unit):
        return None
    for rx, key in _UNITS:
        if rx.search(unit):
            return key
    return None


def _row(leveling: dict[str, Any]) -> tuple[float, dict[str, float]]:
    """Un atributo de daño -> (parte fija, ratios)."""
    flat = 0.0
    ratios: dict[str, float] = {}
    for mod in leveling.get("modifiers") or []:
        value, unit = _max_value(mod)
        if value <= 0:
            continue
        key = _unit_key(unit)
        if key:
            ratios[key] = ratios.get(key, 0.0) + value
        elif not unit.strip():
            flat += value
    return flat, ratios


def _cooldown(ability: dict[str, Any]) -> tuple[float, bool]:
    cd = ability.get("cooldown") or {}
    valores = [v for mod in (cd.get("modifiers") or []) for v in (mod.get("values") or [])
               if isinstance(v, (int, float)) and v > 0]
    return (min(valores) if valores else NO_CD), bool(cd.get("affectedByCdr"))


def _ability(slot: str, raw: dict[str, Any]) -> tuple[Ability | None, float, float]:
    """Una habilidad de Meraki -> (daño, curación fija, ratio de curación).

    Varios atributos describen el mismo golpe ("Magic Damage" y "Total Magic Damage"), así que
    de cada escalado se toma el MÁXIMO y no la suma: sumarlos contaría el golpe dos veces.
    """
    flat = 0.0
    ratios: dict[str, float] = {}
    heal_flat = heal_ap = 0.0
    for effect in raw.get("effects") or []:
        for lv in effect.get("leveling") or []:
            attr = str(lv.get("attribute") or "")
            if _HEAL_ATTR.search(attr) or _SHIELD_ATTR.search(attr):
                f, r = _row(lv)
                heal_flat = max(heal_flat, f)
                heal_ap = max(heal_ap, r.get("ap", 0.0))
                continue
            if not _DAMAGE_ATTR.search(attr) or _SKIP_ATTR.search(attr):
                continue
            f, r = _row(lv)
            flat = max(flat, f)
            for k, v in r.items():
                ratios[k] = max(ratios.get(k, 0.0), v)
    if flat <= 0 and not ratios:
        return None, heal_flat, heal_ap
    cd, haste = _cooldown(raw)
    dtype = _DAMAGE_TYPES.get(str(raw.get("damageType") or ""), "magic")
    return (Ability(slot=slot, name=str(raw.get("name") or slot), flat=flat, cd=cd, haste=haste,
                    dtype=dtype, ratios=ratios),
            heal_flat, heal_ap)


def parse_kit(meraki: dict[str, Any]) -> ChampionKit:
    """Datos de un campeón en Meraki -> ChampionKit. Sin datos, kit vacío (no revienta)."""
    abilities: list[Ability] = []
    heal_flat = heal_ap = 0.0
    for slot in ("P", "Q", "W", "E", "R"):
        for raw in (meraki.get("abilities") or {}).get(slot) or []:
            if not isinstance(raw, dict):
                continue
            ability, hf, hap = _ability(slot, raw)
            if ability is not None:
                abilities.append(ability)
            heal_flat = max(heal_flat, hf)
            heal_ap = max(heal_ap, hap)
    return ChampionKit(abilities=tuple(abilities), heal_flat=heal_flat, heal_ap=heal_ap,
                       uses_mana=str(meraki.get("resource") or "").upper() == "MANA")
