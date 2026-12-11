import pytest

from app.static_data import Champion, Item, ItemRef, StaticData


def _champ(key, num, tags, attack, magic, roles=(), adaptive=""):
    return Champion(key=key, num_id=num, name=key, name_en=key, tags=list(tags),
                    info={"attack": attack, "magic": magic, "defense": 5}, image="",
                    roles=list(roles), adaptive=adaptive)


def _item(iid, name, stats, effects=(), boots=False, gold=3000, components=()):
    return Item(id=iid, name=name, name_en=name, gold=gold, tags=[], stats=stats,
                effects=set(effects), is_boots=boots, image="", components=tuple(components))


# Componentes y consumibles: no son candidatos para el motor, pero sí hay que poder mostrarlos.
COMPONENTS = [
    ItemRef(id=1001, name="Botas", name_en="Boots", gold=300, image=""),
    ItemRef(id=1028, name="Cristal de Rubí", name_en="Ruby Crystal", gold=400, image=""),
    ItemRef(id=1036, name="Espada Larga", name_en="Long Sword", gold=350, image=""),
    ItemRef(id=1037, name="Pico", name_en="Pickaxe", gold=875, image=""),
    # Un componente que YA trae el efecto del item final: la razon para comprarlo suelto.
    ItemRef(id=3123, name="Llamado del Ejecutor", name_en="Executioner's Calling", gold=800,
            image="", effects=frozenset({"grievous"})),
    # Misma anticuracion, pero su item final es de tanque: la pieza puede valer y el final no.
    ItemRef(id=3076, name="Cota de Espinas", name_en="Bramble Vest", gold=900, image="",
            effects=frozenset({"grievous"})),
    ItemRef(id=2003, name="Poción de Vida", name_en="Health Potion", gold=50, image="",
            is_consumable=True),
]


def _refs(items):
    refs = {
        i.id: ItemRef(id=i.id, name=i.name, name_en=i.name_en, gold=i.gold, image=i.image,
                      components=i.components, is_final=True, effects=frozenset(i.effects))
        for i in items
    }
    refs.update({c.id: c for c in COMPONENTS})
    return refs


@pytest.fixture
def static() -> StaticData:
    champs = [
        _champ("Jinx", 1, ["Marksman"], 9, 2, ["MARKSMAN"], "PHYSICAL_DAMAGE"),
        _champ("Soraka", 2, ["Support"], 2, 7, ["ENCHANTER"], "MAGIC_DAMAGE"),
        _champ("Aatrox", 3, ["Fighter"], 8, 3, ["JUGGERNAUT"], "PHYSICAL_DAMAGE"),
        _champ("Darius", 4, ["Fighter"], 9, 1, ["JUGGERNAUT"], "PHYSICAL_DAMAGE"),
        _champ("Zed", 5, ["Assassin"], 9, 1, ["ASSASSIN"], "PHYSICAL_DAMAGE"),
        _champ("Caitlyn", 6, ["Marksman"], 8, 2, ["MARKSMAN"], "PHYSICAL_DAMAGE"),
        _champ("Malphite", 7, ["Tank"], 5, 7, ["VANGUARD"], "MAGIC_DAMAGE"),
        _champ("Lux", 8, ["Mage"], 2, 9, ["BURST", "ARTILLERY"], "MAGIC_DAMAGE"),
        _champ("Brand", 9, ["Mage"], 2, 9, ["BURST"], "MAGIC_DAMAGE"),
        _champ("Sett", 10, ["Fighter", "Tank"], 8, 2, ["JUGGERNAUT"], "PHYSICAL_DAMAGE"),
    ]
    items = [
        _item(1, "Kraken Slayer", {"ad": 45, "as": 40, "ms_pct": 4}, components=(1036, 1037)),
        _item(2, "Infinity Edge", {"ad": 65, "crit": 25}, components=(1037, 1038)),
        _item(3, "Mortal Reminder", {"ad": 35, "armor_pen": 35, "crit": 25}, ["grievous"],
              components=(3123, 1038)),
        _item(4, "Guardian Angel", {"ad": 55, "armor": 45}, ["revive"]),
        _item(5, "Randuin's Omen", {"hp": 350, "armor": 75}, ["anti_crit"], components=(1028,)),
        _item(6, "Thornmail", {"hp": 150, "armor": 75}, ["grievous", "anti_aa"],
              components=(3076,)),
        _item(7, "Force of Nature", {"hp": 400, "mr": 55}),
        _item(8, "Luden's Companion", {"ap": 100, "ah": 10, "mana": 600}),
        _item(9, "Sterak's Gage", {"hp": 400}, ["lifeline"]),
        _item(10, "Black Cleaver", {"ad": 40, "hp": 400, "ah": 20}, ["armor_shred"]),
        _item(11, "Phantom Dancer", {"as": 60, "crit": 25, "ms_pct": 10}),
        _item(12, "Bloodthirster", {"ad": 80, "lifesteal": 15}),
        _item(13, "Death's Dance", {"ad": 60, "armor": 50, "ah": 15}),
        _item(20, "Berserker's Greaves", {"as": 25, "ms": 45}, boots=True, gold=1100,
              components=(1001,)),
        _item(21, "Plated Steelcaps", {"armor": 25, "ms": 45}, ["anti_aa"], boots=True, gold=1100),
        _item(22, "Mercury's Treads", {"mr": 25, "tenacity": 30, "ms": 45}, boots=True, gold=1100),
    ]
    return StaticData(version="test", champions={c.key: c for c in champs},
                      items={i.id: i for i in items}, refs=_refs(items),
                      champ_overrides={"heavy_healing": ["Soraka", "Aatrox"], "heavy_shields": []})
