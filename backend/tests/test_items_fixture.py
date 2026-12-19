"""Auditoría del parche con un item.json real recortado (tests/fixtures/item_sample.json).

Si Riot cambia el texto de un ítem, este test avisa antes de que la build salga mal.
Para regenerar el fixture tras un parche: descarga item.json de Data Dragon y deja
solo estas entradas con los campos name/gold/tags/maps/description/into/inStore.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.static_data import build_items

FIXTURE = Path(__file__).parent / "fixtures" / "item_sample.json"
OVERRIDES = Path(__file__).resolve().parent.parent / "data" / "item_overrides.json"

# (nombre en inglés, efecto que debe traer, stats que deben estar parseadas)
KEY_ITEMS = [
    ("Mortal Reminder", "grievous", {"ad": 35.0, "armor_pen": 30.0, "crit": 25.0}),
    ("Thornmail", "grievous", {"hp": 150.0, "armor": 75.0}),
    ("Zhonya's Hourglass", "stasis", {"ap": 105.0, "armor": 50.0}),
    ("Banshee's Veil", "spellshield", {"ap": 105.0, "mr": 40.0}),
    ("Serpent's Fang", "anti_shield", {"ad": 55.0, "lethality": 15.0}),
    ("Randuin's Omen", "anti_crit", {"hp": 350.0, "armor": 75.0}),
    ("Mercurial Scimitar", "cleanse", {"ad": 50.0, "mr": 35.0, "lifesteal": 10.0}),
    ("Sterak's Gage", "lifeline", {"hp": 400.0, "tenacity": 20.0}),
    ("Kaenic Rookern", "magic_shield", {"hp": 400.0, "mr": 80.0, "hp_regen": 100.0}),
    ("Blade of The Ruined King", "max_hp_dmg", {"ad": 40.0, "as": 25.0, "lifesteal": 10.0}),
]


@pytest.fixture(scope="module")
def items() -> dict[str, dict]:
    raw = json.loads(FIXTURE.read_text("utf-8"))
    overrides = {k: v for k, v in json.loads(OVERRIDES.read_text("utf-8")).items() if not k.startswith("_")}
    built = build_items("16.23.1", raw, None, overrides)
    return {i.name_en: {"stats": i.stats, "effects": i.effects, "boots": i.is_boots,
                        "gold": i.gold, "maps": sorted(i.maps)}
            for i in built.values()}


@pytest.mark.parametrize(("name", "effect", "stats"), KEY_ITEMS, ids=[k[0] for k in KEY_ITEMS])
def test_key_item_is_parsed(items, name, effect, stats):
    assert name in items, f"{name} no quedó en el pool de ARAM"
    it = items[name]
    assert effect in it["effects"], f"{name} perdió el efecto {effect}: {sorted(it['effects'])}"
    for stat, value in stats.items():
        assert it["stats"].get(stat) == value, f"{name}.{stat} = {it['stats'].get(stat)}, esperaba {value}"


def test_thornmail_also_counters_autoattacks(items):
    assert {"grievous", "anti_aa"} <= items["Thornmail"]["effects"]


def test_deaths_dance_no_cuenta_como_limpiar_control(items):
    # Su texto dice "cleanse Ignore Pain's remaining damage": no quita control.
    assert "cleanse" not in items["Death's Dance"]["effects"]


def test_dano_por_vida_solo_cuando_es_del_objetivo(items):
    # Voltaic Cyclosword pega sobre la vida ACTUAL del rival: sí cuenta.
    assert "max_hp_dmg" in items["Voltaic Cyclosword"]["effects"]
    # Heartsteel y Titanic Hydra escalan con TU vida: no son anti-tanque.
    assert "max_hp_dmg" not in items["Heartsteel"]["effects"]
    assert "max_hp_dmg" not in items["Titanic Hydra"]["effects"]


def test_copias_de_otros_modos_quedan_fuera(items):
    for name in ("Golden Spatula", "Ultra Hydra", "Ninja Tabi"):
        assert name not in items, f"{name} es de otro modo y no debería estar"


def test_filtros_de_componentes_y_botas(items):
    assert items["Berserker's Greaves"]["boots"] is True  # las botas no son "componente"
    for name in ("Boots", "Pickaxe", "Poro-Snax"):
        assert name not in items
    # El Angel Guardian no se vende en ARAM (maps["12"] = false) pero si en la Grieta: esta en el
    # catalogo marcado solo para "rift", y es el motor quien lo deja fuera en una partida de ARAM.
    ga = items.get("Guardian Angel")
    assert ga is not None and ga["maps"] == ["rift"]
