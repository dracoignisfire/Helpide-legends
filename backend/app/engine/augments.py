"""Aumentos de ARAM: Mayhem.

Riot no expone los aumentos por ninguna API oficial y leer memoria o paquetes esta prohibido,
asi que los 3 que te ofrecen se escriben a mano. Para no depender de un catalogo inventado,
cada aumento se describe con etiquetas (`TAG_LABELS`); si el nombre ya esta en
data/mayhem_augments.json se reusan sus etiquetas y no hay que marcarlas otra vez.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..static_data import StaticData
from .profiles import OFFENSE_WEIGHTS, TeamProfile
from .scoring import MODE_WEIGHTS

# etiqueta -> (texto en la UI, stat equivalente en OFFENSE_WEIGHTS o None)
TAG_LABELS: dict[str, tuple[str, str | None]] = {
    "ad": ("Daño de ataque", "ad"),
    "ap": ("Poder de habilidad", "ap"),
    "as": ("Velocidad de ataque", "as"),
    "crit": ("Crítico", "crit"),
    "ah": ("Aceleración de habilidad", "ah"),
    "ms": ("Velocidad de movimiento", "ms_pct"),
    "lifesteal": ("Robo de vida / omnivamp", "omnivamp"),
    "heal_power": ("Poder de curación y escudos", "hsp"),
    "hp": ("Vida", None),
    "armor": ("Armadura", None),
    "mr": ("Resistencia mágica", None),
    "tenacity": ("Tenacidad", None),
    "shield": ("Te da escudos", None),
    "heal": ("Te cura", None),
    "cc": ("Control de masas", None),
    "poke": ("Daño a distancia / poke", None),
    "burst": ("Daño explosivo", None),
    "anti_heal": ("Anticuración", None),
    "anti_tank": ("Daño por % de vida", None),
    "utility": ("Utilidad para el equipo", None),
}
TAGS = tuple(TAG_LABELS)


@dataclass(frozen=True)
class Offered:
    name: str
    tags: tuple[str, ...]


def load_catalog(static: StaticData) -> dict[str, list[str]]:
    cat = (static.mayhem_augments or {}).get("catalogo") or {}
    return {str(k): [t for t in v if t in TAG_LABELS] for k, v in cat.items() if isinstance(v, list)}


def resolve(offered: list[Offered], catalog: dict[str, list[str]]) -> list[Offered]:
    """Completa las etiquetas desde el catalogo cuando no vienen en la peticion."""
    out = []
    for o in offered:
        tags = tuple(t for t in o.tags if t in TAG_LABELS) or tuple(catalog.get(o.name, ()))
        out.append(Offered(name=o.name, tags=tags))
    return out


def _offense(tags: tuple[str, ...], archetype: str) -> list[tuple[float, str]]:
    weights = OFFENSE_WEIGHTS[archetype]
    out = []
    for tag in tags:
        label, stat = TAG_LABELS[tag]
        w = weights.get(stat or "", 0.0)
        if w >= 0.5:
            out.append((w, f"{label}: es justo lo que escala tu campeón."))
        elif w > 0:
            out.append((w * 0.5, f"{label}: te sirve, pero no es tu stat principal."))
    return out


def _defense(tags: tuple[str, ...], e: TeamProfile) -> list[tuple[float, str]]:
    out = []
    if "hp" in tags:
        out.append((0.7, "Vida: aguantas más en las peleas largas de ARAM."))
    if "armor" in tags and e.size:
        out.append((1.2 * e.ad_share, f"Armadura: {round(e.ad_share * 100)}% del daño enemigo es físico."))
    elif "armor" in tags:
        out.append((0.5, "Armadura: útil mientras no se sepan los enemigos."))
    if "mr" in tags and e.size:
        out.append((1.2 * e.ap_share, f"Resistencia mágica: {round(e.ap_share * 100)}% del daño enemigo es mágico."))
    elif "mr" in tags:
        out.append((0.5, "Resistencia mágica: útil mientras no se sepan los enemigos."))
    if "shield" in tags:
        out.append((0.6 + 0.5 * e.burst, "Escudos contra el daño explosivo enemigo."))
    if "heal" in tags:
        out.append((0.5 + 0.6 * e.poke, "Curación para no perder el carril contra el poke."))
    if "tenacity" in tags:
        out.append((0.3 + 1.0 * e.cc, "Tenacidad contra el control enemigo."))
    return out


def _counters(tags: tuple[str, ...], e: TeamProfile) -> list[tuple[float, str]]:
    out = []
    if "anti_heal" in tags:
        out.append((0.4 + 1.6 * e.healing, "Anticuración contra lo que se cura el equipo enemigo."))
    if "anti_tank" in tags:
        out.append((0.4 + 1.4 * e.tank, "Daño por % de vida contra su primera línea."))
    if "poke" in tags:
        out.append((0.6, "Poke: en ARAM el daño a distancia es gratis."))
    if "burst" in tags:
        out.append((0.5, "Daño explosivo para matar antes de que reaccionen."))
    if "cc" in tags:
        out.append((0.5, "Control: encadenar peleas 5v5 en un carril."))
    if "utility" in tags:
        out.append((0.3, "Utilidad: ayuda a todo el equipo."))
    return out


def rank(offered: list[Offered], static: StaticData, archetype: str, mode: str,
         enemy: TeamProfile) -> list[dict]:
    """Ordena los aumentos ofrecidos; el primero es el recomendado."""
    m = MODE_WEIGHTS[mode if mode in MODE_WEIGHTS else "damage"]
    scored: list[tuple[float, dict[str, Any]]] = []
    for o in resolve(offered, load_catalog(static)):
        parts = ([(v * m["off"], w) for v, w in _offense(o.tags, archetype)]
                 + [(v * m["def"], w) for v, w in _defense(o.tags, enemy)]
                 + [(v * m["off_fx"], w) for v, w in _counters(o.tags, enemy)])
        score = round(sum(v for v, _ in parts), 3)
        parts.sort(key=lambda p: -p[0])
        reasons = [w for v, w in parts if v > 0.05][:3]
        if not o.tags:
            reasons = ["Sin etiquetas: marca qué hace para poder compararlo."]
        scored.append((score, {"name": o.name, "tags": list(o.tags), "score": score, "reasons": reasons}))
    scored.sort(key=lambda s: -s[0])
    for i, (score, row) in enumerate(scored):
        row["pick"] = i == 0 and score > 0
    return [row for _, row in scored]


def tag_vocabulary() -> list[dict[str, str]]:
    return [{"tag": t, "label": TAG_LABELS[t][0]} for t in TAGS]
