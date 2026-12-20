"""Datos estáticos: Data Dragon (oficial) + Meraki (comunitario, opcional).

Ítems: comprables en el Abismo de los Lamentos (mapa 12), finales o botas.
Stats y efectos se extraen del texto en inglés; los nombres visibles salen de DISPLAY_LOCALE.
Todo se cachea en CACHE_DIR/<versión>/.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .kit import ChampionKit, parse_kit

log = logging.getLogger(__name__)

DDRAGON = "https://ddragon.leagueoflegends.com"
MERAKI_CHAMPIONS = "https://cdn.merakianalytics.com/riot/lol/resources/latest/en-US/champions.json"
# Los dos mapas que la app entiende, con la clave con la que se nombran dentro del motor.
# Un item puede venderse en los dos (la mayoria) o en uno solo: el Angel Guardian no esta en
# ARAM, y las botas de nivel 3 y las mascotas de jungla solo estan en la Grieta.
HOWLING_ABYSS = "12"
SUMMONERS_RIFT = "11"
MAP_KEYS = {HOWLING_ABYSS: "aram", SUMMONERS_RIFT: "rift"}
MAP_LABELS = {"aram": "ARAM", "rift": "Grieta del Invocador"}


def maps_of(item: dict) -> frozenset[str]:
    """En que mapas de los que entendemos se vende este item."""
    mapas = item.get("maps") or {}
    return frozenset(key for sid, key in MAP_KEYS.items() if mapas.get(sid))
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
LIVE_PREFIX = "game_character_displayname_"
# Data Dragon publica copias de items para otros modos con id de 6 cifras (Arena 12xxxx/22xxxx,
# throwback 77xxxx, bromas 99xxxx) y varias quedan marcadas como comprables en el mapa 12.
# El roster base siempre usa ids de 4 cifras; esto no fija ids concretos, solo el rango.
MODE_VARIANT_ID = 100000

STAT_ALIASES: dict[str, str] = {
    "attack damage": "ad", "ability power": "ap", "attack speed": "as",
    "critical strike chance": "crit", "critical strike damage": "crit_dmg",
    "health": "hp", "armor": "armor", "magic resist": "mr", "ability haste": "ah",
    "lethality": "lethality", "armor penetration": "armor_pen", "magic penetration": "magic_pen",
    "life steal": "lifesteal", "omnivamp": "omnivamp", "heal and shield power": "hsp",
    "tenacity": "tenacity", "move speed": "ms", "movement speed": "ms", "mana": "mana",
    "base health regen": "hp_regen", "base mana regen": "mana_regen",
}
# "Gain 10 Summoner Spell Haste" va FUERA del bloque <stats>, asi que `parse_stats` no lo ve:
# para el reloj de los hechizos es justo el dato que importa (las Botas de Lucidez bajan el
# Destello de 300 a 273 s). Se lee del texto en_US como todo lo demas, nunca por id de item.
_SPELL_HASTE_RX = re.compile(r"(\d+)\s*Summoner Spell Haste", re.I)
# La unica runa que cambia el reloj. Se busca por `key` (no por nombre: el nombre esta traducido)
# y el numero sale de su propio texto en ingles, para no escribir un 18 a mano que Riot cambie.
INSIGHT_KEY = "CosmicInsight"
_INSIGHT_RX = re.compile(r"<attention>\s*(\d+)\s*</attention>\s*Summoner Spell Haste", re.I)
_STATS_BLOCK = re.compile(r"<stats>(.*?)</stats>", re.S | re.I)
_STAT_LINE = re.compile(r"<attention>\s*([\d.]+)\s*(%?)\s*</attention>\s*([^<]+)", re.I)
_TAG = re.compile(r"<[^>]+>")

_EFFECT_RX = {
    # 16.23: varios items ya no dicen "Grievous Wounds" en el efecto, solo "applies 40% Wounds".
    "grievous": r"grievous wounds|appl\w* \d+% wounds",
    "anti_shield": r"shield reaver|reduc\w* (the )?(any |their |enemy )?(amount of |damage (dealt )?to )?shields?",
    "stasis": r"\bstasis\b",
    "spellshield": r"spell ?shield",
    "revive": r"\brevives?\b|\bresurrect",
    "lifeline": r"\blifeline\b",
    # Solo limpiar control: "cleanse" a secas aparece en textos que limpian otras cosas (Death's Dance).
    "cleanse": r"remov\w* all crowd control",
    "anti_crit": r"(damage|less).{0,30}from critical strikes|critical strikes?.{0,30}less damage",
    "anti_as": r"attack speed of (nearby )?enem|reduc\w* (the )?attack speed of",
    "anti_aa": r"damage (taken )?from (basic )?attacks|when struck by an attack",
    "max_hp_dmg": r"(max(imum)?|current) health (as )?(bonus )?(magic |physical |true )?damage"
                  r"|% (of (the )?(target's )?)?max(imum)? health",
    "armor_shred": r"(reduc|shred)\w* (the target's |their )?armor\b",
    "mr_shred": r"(reduc|shred)\w* (the target's |their )?magic resist",
    "magic_shield": r"magic (damage )?shield|shield that absorbs (only )?magic damage",
}
EFFECT_PATTERNS = {name: re.compile(rx) for name, rx in _EFFECT_RX.items()}
ARAM_FIELDS = {"aramDamageDealt": "dmg_dealt", "aramDamageTaken": "dmg_taken",
               "aramHealing": "healing", "aramShielding": "shielding"}
# Stats base que el modelo de dano necesita, con su nombre interno. Las de "perlevel" se
# aplican con la curva de crecimiento de LoL (ver engine/damage.py).
BASE_STATS = {"hp": "hp", "armor": "armor", "spellblock": "mr", "attackdamage": "ad",
              "attackspeed": "as_base", "attackspeedperlevel": "as_lvl", "mp": "mana",
              "hpregen": "hp_regen", "crit": "crit"}
LEVEL_STATS = {"hpperlevel": "hp", "armorperlevel": "armor", "spellblockperlevel": "mr",
               "attackdamageperlevel": "ad", "mpperlevel": "mana", "hpregenperlevel": "hp_regen"}


def _norm(value: str) -> str:
    """Nombre comparable: sin tildes, sin mayusculas y sin signos.

    Las tildes se descomponen primero porque si no "Poción" quedaria "pocin" y nadie escribe eso:
    el jugador teclea "pocion" y tiene que encontrarla.
    """
    plano = unicodedata.normalize("NFD", value.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in plano if not unicodedata.combining(c)))


@dataclass(frozen=True)
class SummonerSpell:
    """Un hechizo de invocador de Data Dragon: lo que hace falta para contarle el tiempo.

    `cooldown` es el de la ficha, que es el de la Grieta. Si un modo le cambia el tiempo, Riot
    publica OTRO hechizo con otro id (SummonerHeal_Jade dura 300 y el normal 240): por eso ARAM,
    que usa los mismos ids, se lee como "mismo tiempo" mientras `modes` lo incluya.
    """

    key: str          # el id de Data Dragon: "SummonerFlash"
    num_id: int       # el id numerico que usa la seleccion de campeon: 4
    name: str
    cooldown: float
    image: str
    modes: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Rune:
    """Una runa que importa para el reloj. Hoy solo hay una: Perspicacia Cosmica."""

    key: str
    name: str
    haste: float


@dataclass
class Champion:
    key: str
    num_id: int
    name: str
    name_en: str
    tags: list[str]
    info: dict[str, int]
    image: str
    roles: list[str] = field(default_factory=list)
    adaptive: str = ""
    attack_type: str = ""
    ratings: dict[str, float] = field(default_factory=dict)
    aram: dict[str, float] = field(default_factory=dict)  # multiplicadores distintos de 1.0
    # Stats base de Data Dragon: `<stat>` al nivel 1 y `<stat>_lvl` lo que sube por nivel.
    # Son la referencia contra la que se mide lo que aporta un item (ver engine/damage.py).
    base: dict[str, float] = field(default_factory=dict)
    kit: ChampionKit = field(default_factory=ChampionKit)


@dataclass
class Item:
    id: int
    name: str
    name_en: str
    gold: int
    tags: list[str]
    stats: dict[str, float]
    effects: set[str]
    is_boots: bool
    image: str
    components: tuple[int, ...] = ()  # el "from" de Data Dragon: la receta directa
    # Lo que el item GANA mientras lo llevas (cargas permanentes), y en cuantos minutos llega a
    # tope. Sale de data/item_overrides.json porque el texto no se puede parsear de forma fiable:
    # el Corazon de Acero dice "grants 10% of the damage as max Health" sin la palabra
    # "permanente". Con esto el motor sabe que comprarlo pronto rinde mas que comprarlo tarde.
    ramp: dict[str, float] = field(default_factory=dict)
    ramp_minutes: float = 10.0
    # En que mapas se vende. El catalogo es uno solo para los dos (asi el historico y el analisis
    # pueden nombrar cualquier item que el jugador haya llevado), y quien filtra es el motor
    # cuando decide que se puede comprar AHORA.
    maps: frozenset[str] = frozenset({"aram", "rift"})
    # Aceleracion de hechizos de invocador (Botas de Lucidez: 10). No entra en el score de la
    # build: no hay modelo de lo que vale un Destello. Lo usa el reloj de invocadores.
    summoner_haste: float = 0.0


@dataclass(frozen=True)
class ItemRef:
    """Cualquier item comprable del mapa 12, componentes incluidos.

    static.items solo tiene los finales (es lo que el motor recomienda), pero para MOSTRAR
    lo que un jugador lleva encima hace falta poder nombrar tambien los componentes.
    `effects` existe porque hay componentes que ya traen el efecto que importa (el Orbe del
    Olvido ya reduce curacion): es el motivo real para comprar la pieza suelta.
    """

    id: int
    name: str
    gold: int
    image: str
    name_en: str = ""
    components: tuple[int, ...] = ()
    is_final: bool = False
    is_consumable: bool = False
    effects: frozenset[str] = frozenset()
    maps: frozenset[str] = frozenset({"aram", "rift"})
    summoner_haste: float = 0.0


@dataclass
class StaticData:
    version: str
    champions: dict[str, Champion]
    items: dict[int, Item]
    champ_overrides: dict[str, Any] = field(default_factory=dict)
    core_builds: dict[str, list[str]] = field(default_factory=dict)
    mayhem_augments: dict[str, Any] = field(default_factory=dict)
    refs: dict[int, ItemRef] = field(default_factory=dict)
    summoners: dict[str, SummonerSpell] = field(default_factory=dict)
    insight: Rune | None = None
    summoner_overrides: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_num_id = {c.num_id: c for c in self.champions.values()}
        self.champ_lists = {k: set(v) for k, v in self.champ_overrides.items() if isinstance(v, list)}
        self._champ_by_name: dict[str, str] = {}
        for c in self.champions.values():
            for name in (c.key, c.name, c.name_en):
                self._champ_by_name[_norm(name)] = c.key
        self._item_by_name: dict[str, int] = {}
        for it in self.items.values():
            self._item_by_name.setdefault(_norm(it.name_en), it.id)
            self._item_by_name.setdefault(_norm(it.name), it.id)
        # Por id ascendente a proposito: las copias de otros modos (ids de 6 cifras, ver
        # MODE_VARIANT_ID) comparten nombre con el item base, y el base tiene que ganar.
        # Por id ascendente tambien: hay tres "Destello" (el normal, el de Jade y el de Arena) y
        # el que se nombra cuando solo se tiene el nombre tiene que ser el de siempre.
        self._spell_by_num: dict[int, SummonerSpell] = {}
        self._spell_by_name: dict[str, str] = {}
        for sp in sorted(self.summoners.values(), key=lambda x: x.num_id):
            self._spell_by_num.setdefault(sp.num_id, sp)
            self._spell_by_name.setdefault(_norm(sp.name), sp.key)
            self._spell_by_name.setdefault(_norm(sp.key), sp.key)
        self._ref_by_name: dict[str, int] = {}
        for ref in sorted(self.refs.values(), key=lambda r: r.id):
            for name in (ref.name, ref.name_en):
                if name:
                    self._ref_by_name.setdefault(_norm(name), ref.id)

    def spell_of(self, value: Any) -> SummonerSpell | None:
        """El hechizo de invocador venga como venga: id numerico, clave o nombre.

        La seleccion de campeon manda `spell1Id` (un entero), el Live Client manda
        "GeneratedTip_SummonerSpell_SummonerFlash_DisplayName" y, si no hubiera nada de eso,
        queda el nombre traducido. Es el unico sitio que conoce los tres formatos.
        """
        if value is None or value == "":
            return None
        if isinstance(value, int):
            return self._spell_by_num.get(value)
        text = str(value)
        if text in self.summoners:
            return self.summoners[text]
        # El nombre crudo del Live Client trae la clave dentro: ...SummonerSpell_SummonerFlash_...
        for parte in text.split("_"):
            if parte in self.summoners:
                return self.summoners[parte]
        clave = self._spell_by_name.get(_norm(text))
        return self.summoners.get(clave) if clave else None

    def spell_haste_of(self, item_ids: Any) -> list[tuple[str, float]]:
        """[(nombre, aceleracion)] de los items que llevan aceleracion de hechizos de invocador.

        Sale de los items que el Live Client ya publica, asi que no hay que preguntarle nada al
        jugador: si se compra las Botas de Lucidez, el reloj se acorta solo.
        """
        out = []
        for iid in item_ids:
            ref = self.refs.get(int(iid))
            if ref is not None and ref.summoner_haste:
                out.append((ref.name, ref.summoner_haste))
        return out

    def champion_key(self, value: Any) -> str | None:
        if value is None or value == "":
            return None
        if isinstance(value, int):
            c = self.by_num_id.get(value)
            return c.key if c else None
        text = str(value)
        if text.startswith(LIVE_PREFIX):
            text = text[len(LIVE_PREFIX):]
        if text in self.champions:
            return text
        return self._champ_by_name.get(_norm(text))

    def item_id(self, name: str) -> int | None:
        return self._item_by_name.get(_norm(name))

    def ref_id(self, name: str) -> int | None:
        """Como item_id pero también encuentra componentes y consumibles (todo lo comprable)."""
        return self._item_by_name.get(_norm(name)) or self._ref_by_name.get(_norm(name))

    def search_items(self, text: str) -> list[int]:
        """Ítems del pool cuyo nombre CONTIENE el texto, ordenados por nombre.

        El jugador escribe "rabadon" o "espinas", no el nombre completo. Solo busca en el pool
        del motor; los componentes salen de `search_refs`.
        """
        q = _norm(text)
        if len(q) < 3:
            return []
        return sorted((it.id for it in self.items.values()
                       if q in _norm(it.name) or q in _norm(it.name_en)),
                      key=lambda i: self.items[i].name)

    def parts(self) -> list[ItemRef]:
        """Lo comprable que NO es del pool del motor: componentes y consumibles.

        Fuera quedan las copias de otros modos (ids de 6 cifras), que repiten nombre con el
        item base y solo ensuciarian el buscador.
        """
        return [r for r in self.refs.values() if r.id not in self.items and r.id < MODE_VARIANT_ID]

    def search_refs(self, text: str) -> list[int]:
        """Componentes cuyo nombre CONTIENE el texto, los mas caros primero.

        El jugador no siempre quiere el item final: a veces compra solo el Orbe del Olvido para
        tener la anticuracion ya. Los consumibles van al final: casi nunca son la respuesta.
        """
        q = _norm(text)
        if len(q) < 3:
            return []
        hits = [r for r in self.parts()
                if q in _norm(r.name) or (r.name_en and q in _norm(r.name_en))]
        return [r.id for r in sorted(hits, key=lambda r: (r.is_consumable, -r.gold, r.name))]

    def builds_into(self, component_id: int) -> list[int]:
        """Ítems del pool del motor que llevan ese componente en su receta (a cualquier nivel).

        Si el jugador pregunta por una Espada Larga, la respuesta útil no es puntuarla: es
        decirle en qué se convierte.
        """
        def usa(item_id: int, visto: set[int]) -> bool:
            ref = self.refs.get(item_id)
            if ref is None or item_id in visto:
                return False
            visto.add(item_id)
            return component_id in ref.components or any(usa(c, visto) for c in ref.components)

        return sorted((i.id for i in self.items.values() if usa(i.id, set())),
                      key=lambda i: self.items[i].name)


def parse_stats(description: str) -> dict[str, float]:
    block = _STATS_BLOCK.search(description or "")
    if not block:
        return {}
    stats: dict[str, float] = {}
    for value, pct, name in _STAT_LINE.findall(block.group(1)):
        key = STAT_ALIASES.get(name.strip().lower())
        if not key:
            continue
        if pct and key == "ms":
            key = "ms_pct"
        if pct and key == "magic_pen":
            key = "magic_pen_pct"
        stats[key] = stats.get(key, 0.0) + float(value)
    return stats


def detect_effects(description: str) -> set[str]:
    text = " ".join(_TAG.sub(" ", description or "").lower().split())
    return {name for name, rx in EFFECT_PATTERNS.items() if rx.search(text)}


def parse_spell_haste(description: str) -> float:
    """"Gain 10 Summoner Spell Haste" -> 10.0. 0 si el item no la da."""
    m = _SPELL_HASTE_RX.search(description)
    return float(m.group(1)) if m else 0.0


def build_summoners(version: str, en: dict, loc: dict | None) -> dict[str, SummonerSpell]:
    """Los hechizos de invocador del parche, con su tiempo de recarga.

    Se quedan TODOS, incluidos los de otros modos: `modes` dice en cual se juega cada uno y asi
    un hechizo de un modo que la app no entiende se puede seguir nombrando en vez de desaparecer.
    """
    data_loc = (loc or {}).get("data") or {}
    out: dict[str, SummonerSpell] = {}
    for key, sp in (en.get("data") or {}).items():
        try:
            num = int(sp.get("key"))
        except (TypeError, ValueError):
            continue
        tiempos = sp.get("cooldown") or []
        img = (sp.get("image") or {}).get("full") or f"{key}.png"
        out[key] = SummonerSpell(
            key=key, num_id=num,
            name=(data_loc.get(key) or sp).get("name") or key,
            cooldown=float(tiempos[0]) if tiempos else 0.0,
            image=f"{DDRAGON}/cdn/{version}/img/spell/{img}",
            modes=frozenset(str(m) for m in (sp.get("modes") or [])),
        )
    return out


def build_insight(en: list | dict, loc: list | dict | None) -> Rune | None:
    """Perspicacia Cosmica, con su numero sacado del texto en ingles (hoy 18).

    Devuelve None si el arbol de runas no se pudo bajar: sin el numero no se ofrece la casilla,
    que es mejor que restar un tiempo inventado.
    """
    def buscar(arboles: Any) -> dict | None:
        for arbol in arboles if isinstance(arboles, list) else []:
            for slot in (arbol.get("slots") or []) if isinstance(arbol, dict) else []:
                for runa in slot.get("runes") or []:
                    if isinstance(runa, dict) and runa.get("key") == INSIGHT_KEY:
                        return runa
        return None

    base = buscar(en)
    if base is None:
        return None
    m = _INSIGHT_RX.search(str(base.get("shortDesc") or ""))
    if m is None:
        log.warning("Perspicacia Cosmica cambio de texto: no encuentro su aceleracion")
        return None
    traducida = buscar(loc) or base
    return Rune(key=INSIGHT_KEY, name=str(traducida.get("name") or "Perspicacia Cosmica"),
                haste=float(m.group(1)))


def _has_store_upgrade(item: dict, data: dict) -> bool:
    """Si se puede comprar algo que lo mejora, en cualquiera de los dos mapas.

    Mirar un solo mapa haria que un item saliera "final" en ARAM y componente en la Grieta, y
    entonces la misma compra se pintaria distinto segun la partida.
    """
    for target in item.get("into") or []:
        t = data.get(str(target))
        if (t and (t.get("gold") or {}).get("purchasable") and t.get("inStore") is not False
                and maps_of(t)):
            return True
    return False


def build_items(version: str, en: dict, loc: dict | None, overrides: dict) -> dict[int, Item]:
    data_en = en.get("data") or {}
    data_loc = (loc or {}).get("data") or {}
    out: dict[int, Item] = {}
    seen: set[str] = set()
    for sid, it in sorted(data_en.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 10**9):
        if not sid.isdigit() or not (mapas := maps_of(it)):
            continue
        if int(sid) >= MODE_VARIANT_ID:
            continue  # copia de otro modo (ver MODE_VARIANT_ID)
        gold = it.get("gold") or {}
        if not gold.get("purchasable") or it.get("inStore") is False:
            continue
        if it.get("requiredChampion") or it.get("requiredAlly"):
            continue
        tags = list(it.get("tags") or [])
        if {"Consumable", "Trinket"} & set(tags):
            continue
        total = int(gold.get("total") or 0)
        is_boots = "Boots" in tags
        if is_boots and total < 900:
            continue  # botas basicas
        if not is_boots and (total < 2000 or _has_store_upgrade(it, data_en)):
            continue  # componentes
        name_en = it.get("name") or ""
        if not name_en or name_en in seen:
            continue  # duplicados de otros modos
        seen.add(name_en)
        desc = it.get("description") or ""
        ov = overrides.get(name_en) or {}
        stats = parse_stats(desc)
        stats.update(ov.get("stats") or {})
        effects = (detect_effects(desc) | set(ov.get("add") or [])) - set(ov.get("remove") or [])
        ramp = {k: float(v) for k, v in (ov.get("ramp") or {}).items() if k != "minutes"}
        out[int(sid)] = Item(
            id=int(sid), name=(data_loc.get(sid) or it).get("name", name_en), name_en=name_en,
            gold=total, tags=tags, stats=stats, effects=effects, is_boots=is_boots,
            image=f"{DDRAGON}/cdn/{version}/img/item/{sid}.png",
            components=tuple(int(c) for c in (it.get("from") or []) if str(c).isdigit()),
            ramp=ramp, ramp_minutes=float((ov.get("ramp") or {}).get("minutes") or 10.0),
            maps=mapas, summoner_haste=parse_spell_haste(desc),
        )
    return out


def build_refs(version: str, en: dict, loc: dict | None, overrides: dict) -> dict[int, ItemRef]:
    """Registro de TODO lo comprable en el mapa 12, sin filtrar componentes ni copias de otros modos.

    Se usa para mostrar y para juzgar componentes. `is_final` se decide con los datos del propio
    item (no tiene mejora comprable), NO por estar en el pool del motor: si no, un item que el
    motor excluye pero el jugador tiene equipado se pintaria como si fuera un componente.
    Los efectos se sacan del mismo texto y con los mismos overrides que `build_items`: si no,
    el mismo item podria tener efectos distintos segun por donde se lo mire.
    """
    data_en = en.get("data") or {}
    data_loc = (loc or {}).get("data") or {}
    out: dict[int, ItemRef] = {}
    for sid, it in data_en.items():
        if not sid.isdigit() or not (mapas := maps_of(it)):
            continue
        gold = it.get("gold") or {}
        if not gold.get("purchasable"):
            continue
        iid = int(sid)
        tags = set(it.get("tags") or [])
        consumable = bool({"Consumable", "Trinket"} & tags)
        name_en = it.get("name") or str(iid)
        ov = overrides.get(name_en) or {}
        effects = (detect_effects(it.get("description") or "") | set(ov.get("add") or [])
                   ) - set(ov.get("remove") or [])
        out[iid] = ItemRef(
            id=iid, name=(data_loc.get(sid) or it).get("name", name_en),
            gold=int(gold.get("total") or 0), name_en=name_en,
            image=f"{DDRAGON}/cdn/{version}/img/item/{sid}.png",
            components=tuple(int(c) for c in (it.get("from") or []) if str(c).isdigit()),
            is_final=not consumable and not _has_store_upgrade(it, data_en),
            is_consumable=consumable, effects=frozenset(effects), maps=mapas,
            summoner_haste=parse_spell_haste(it.get("description") or ""),
        )
    return out


def base_stats(raw: dict[str, Any]) -> dict[str, float]:
    """Las stats base de Data Dragon con nombres internos: `hp`, `hp_lvl`, `ad`, `as_base`..."""
    out: dict[str, float] = {}
    for src, dst in BASE_STATS.items():
        value = raw.get(src)
        if isinstance(value, (int, float)):
            out[dst] = float(value)
    for src, dst in LEVEL_STATS.items():
        value = raw.get(src)
        if isinstance(value, (int, float)):
            out[f"{dst}_lvl"] = float(value)
    return out


def build_champions(version: str, en: dict, loc: dict | None, meraki: dict) -> dict[str, Champion]:
    data_loc = (loc or {}).get("data") or {}
    out: dict[str, Champion] = {}
    for key, c in (en.get("data") or {}).items():
        m = meraki.get(key) if isinstance(meraki, dict) else None
        m = m if isinstance(m, dict) else {}
        mstats = m.get("stats") or {}
        aram: dict[str, float] = {}
        for src, dst in ARAM_FIELDS.items():
            flat = (mstats.get(src) or {}).get("flat")
            if isinstance(flat, (int, float)) and flat > 0 and abs(flat - 1.0) > 1e-6:
                aram[dst] = round(float(flat), 3)
        out[key] = Champion(
            key=key, num_id=int(c["key"]), name=(data_loc.get(key) or c).get("name", c["name"]),
            name_en=c["name"], tags=list(c.get("tags") or []), info=dict(c.get("info") or {}),
            image=f"{DDRAGON}/cdn/{version}/img/champion/{c['image']['full']}",
            roles=list(m.get("roles") or []), adaptive=m.get("adaptiveType") or "",
            attack_type=m.get("attackType") or "", ratings=dict(m.get("attributeRatings") or {}),
            aram=aram, base=base_stats(c.get("stats") or {}), kit=parse_kit(m),
        )
    return out


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text("utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))


async def _latest_version(client: httpx.AsyncClient, cache: Path) -> str:
    try:
        resp = await client.get(f"{DDRAGON}/api/versions.json")
        resp.raise_for_status()
        return str(resp.json()[0])
    except (httpx.HTTPError, ValueError, IndexError, KeyError):
        cached = sorted((p.name for p in cache.iterdir() if p.is_dir() and p.name[:1].isdigit()),
                        key=_version_key, reverse=True)
        if cached:
            log.warning("Sin acceso a Data Dragon; uso la cache %s", cached[0])
            return cached[0]
        raise RuntimeError("Sin internet y sin cache: conectate una vez para descargar Data Dragon.") from None


async def _cached_json(client: httpx.AsyncClient, path: Path, url: str, optional: bool = False) -> dict:
    if path.exists():
        return json.loads(path.read_text("utf-8"))
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        if optional:
            log.warning("No se pudo descargar %s (%s); sigo sin esos datos", url, exc)
            return {}
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    return data


def _warn_unknown(static: StaticData, item_overrides: dict, items_en: dict) -> None:
    names = {it.get("name") for it in (items_en.get("data") or {}).values()}
    for name in item_overrides:
        if name.startswith("_"):
            continue  # claves de comentario del propio JSON, no nombres de items
        if name not in names:
            log.warning("item_overrides.json: '%s' no existe en este parche", name)
    for list_name, keys in static.champ_lists.items():
        for key in sorted(keys - set(static.champions)):
            log.warning("champion_overrides.json[%s]: '%s' no es una clave valida", list_name, key)


async def load_static_data(cache_dir: str, locale: str, pinned_version: str = "") -> StaticData:
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        version = pinned_version or await _latest_version(client, cache)
        vdir, base = cache / version, f"{DDRAGON}/cdn/{version}/data"
        champs_en = await _cached_json(client, vdir / "champion_en_US.json", f"{base}/en_US/champion.json")
        items_en = await _cached_json(client, vdir / "item_en_US.json", f"{base}/en_US/item.json")
        champs_loc = await _cached_json(client, vdir / f"champion_{locale}.json",
                                        f"{base}/{locale}/champion.json", True)
        items_loc = await _cached_json(client, vdir / f"item_{locale}.json", f"{base}/{locale}/item.json", True)
        meraki = await _cached_json(client, vdir / "meraki_champions.json", MERAKI_CHAMPIONS, True)
        spells_en = await _cached_json(client, vdir / "summoner_en_US.json", f"{base}/en_US/summoner.json")
        spells_loc = await _cached_json(client, vdir / f"summoner_{locale}.json",
                                        f"{base}/{locale}/summoner.json", True)
        # runesReforged.json es una LISTA (un arbol por elemento), no un dict como los demas.
        runes_en = await _cached_json(client, vdir / "runes_en_US.json",
                                      f"{base}/en_US/runesReforged.json", True)
        runes_loc = await _cached_json(client, vdir / f"runes_{locale}.json",
                                       f"{base}/{locale}/runesReforged.json", True)
    item_ov = _read_json(DATA_DIR / "item_overrides.json")
    items = build_items(version, items_en, items_loc, item_ov)
    static = StaticData(
        version=version,
        champions=build_champions(version, champs_en, champs_loc, meraki),
        items=items,
        refs=build_refs(version, items_en, items_loc, item_ov),
        champ_overrides=_read_json(DATA_DIR / "champion_overrides.json"),
        core_builds=_read_json(DATA_DIR / "core_builds.json"),
        mayhem_augments=_read_json(DATA_DIR / "mayhem_augments.json"),
        summoners=build_summoners(version, spells_en, spells_loc),
        insight=build_insight(runes_en, runes_loc),
        summoner_overrides=_read_json(DATA_DIR / "summoner_overrides.json"),
    )
    _warn_unknown(static, item_ov, items_en)
    return static
