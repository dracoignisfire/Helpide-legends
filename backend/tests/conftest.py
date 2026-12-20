import pytest

from app.kit import Ability, ChampionKit
from app.static_data import Champion, Item, ItemRef, Rune, StaticData, SummonerSpell

# Un campeon promedio de verdad (nivel 1 + lo que sube por nivel), para que el modelo de dano
# tenga numeros reales con los que multiplicar. Es el mismo para todos a proposito: asi lo que
# cambia entre tests son los items y el kit, no la hoja de stats.
BASE = {"hp": 600.0, "hp_lvl": 105.0, "armor": 28.0, "armor_lvl": 4.2, "mr": 32.0, "mr_lvl": 1.3,
        "ad": 60.0, "ad_lvl": 3.0, "as_base": 0.65, "as_lvl": 2.0, "mana": 300.0,
        "mana_lvl": 40.0, "hp_regen": 5.0, "hp_regen_lvl": 0.5}


def _ab(slot, flat, cd, dtype, **ratios):
    return Ability(slot=slot, name=slot, flat=flat, cd=cd, haste=True, dtype=dtype, ratios=ratios)


def _kit(*abilities, heal=0.0, heal_ap=0.0):
    return ChampionKit(abilities=tuple(abilities), heal_flat=heal, heal_ap=heal_ap, uses_mana=True)


# Kits sinteticos: lo minimo para poder afirmar "este campeon escala con X".
KIT_AP = _kit(_ab("Q", 250, 8, "magic", ap=90), _ab("E", 200, 12, "magic", ap=80))
KIT_AD = _kit(_ab("Q", 120, 6, "physical", bonus_ad=90), _ab("R", 400, 60, "physical", bonus_ad=150))
KIT_VIDA = _kit(_ab("W", 150, 10, "physical", own_hp=12), _ab("R", 300, 90, "physical", bonus_ad=60))


def _champ(key, num, tags, attack, magic, roles=(), adaptive="", kit=None):
    return Champion(key=key, num_id=num, name=key, name_en=key, tags=list(tags),
                    info={"attack": attack, "magic": magic, "defense": 5}, image="",
                    roles=list(roles), adaptive=adaptive, base=dict(BASE),
                    kit=kit or ChampionKit())


def _item(iid, name, stats, effects=(), boots=False, gold=3000, components=(), spell_haste=0.0):
    return Item(id=iid, name=name, name_en=name, gold=gold, tags=[], stats=stats,
                effects=set(effects), is_boots=boots, image="", components=tuple(components),
                summoner_haste=spell_haste)


def _spell(key, num, name, cooldown, modes=("ARAM", "CLASSIC", "KIWI")):
    return SummonerSpell(key=key, num_id=num, name=name, cooldown=cooldown, image="",
                         modes=frozenset(modes))


# Los hechizos que importan en los dos mapas, con los tiempos reales del parche. "Marca" solo
# existe en ARAM y "Teleportacion" solo en la Grieta: el mapa decide quien puede llevar que.
SPELLS = [
    _spell("SummonerFlash", 4, "Destello", 300.0),
    _spell("SummonerHeal", 7, "Curación", 240.0),
    _spell("SummonerDot", 14, "Ignición", 180.0),
    _spell("SummonerSnowball", 32, "Marca", 80.0, ("ARAM", "KIWI")),
    _spell("SummonerTeleport", 12, "Teleportación", 300.0, ("CLASSIC",)),
    # Una copia de otro modo con el mismo nombre: el buscador por nombre tiene que preferir el de
    # siempre (id 4), no esta.
    _spell("SummonerFlash_Jade", 74, "Destello", 300.0, ("JADE",)),
]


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
                      components=i.components, is_final=True, effects=frozenset(i.effects),
                      summoner_haste=i.summoner_haste)
        for i in items
    }
    refs.update({c.id: c for c in COMPONENTS})
    return refs


@pytest.fixture
def static() -> StaticData:
    champs = [
        _champ("Jinx", 1, ["Marksman"], 9, 2, ["MARKSMAN"], "PHYSICAL_DAMAGE", kit=KIT_AD),
        _champ("Soraka", 2, ["Support"], 2, 7, ["ENCHANTER"], "MAGIC_DAMAGE"),
        _champ("Aatrox", 3, ["Fighter"], 8, 3, ["JUGGERNAUT"], "PHYSICAL_DAMAGE"),
        _champ("Darius", 4, ["Fighter"], 9, 1, ["JUGGERNAUT"], "PHYSICAL_DAMAGE"),
        _champ("Zed", 5, ["Assassin"], 9, 1, ["ASSASSIN"], "PHYSICAL_DAMAGE"),
        _champ("Caitlyn", 6, ["Marksman"], 8, 2, ["MARKSMAN"], "PHYSICAL_DAMAGE"),
        _champ("Malphite", 7, ["Tank"], 5, 7, ["VANGUARD"], "MAGIC_DAMAGE"),
        _champ("Lux", 8, ["Mage"], 2, 9, ["BURST", "ARTILLERY"], "MAGIC_DAMAGE", kit=KIT_AP),
        _champ("Brand", 9, ["Mage"], 2, 9, ["BURST"], "MAGIC_DAMAGE"),
        _champ("Sett", 10, ["Fighter", "Tank"], 8, 2, ["JUGGERNAUT"], "PHYSICAL_DAMAGE", kit=KIT_VIDA),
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
        # Lo unico que la app puede VER que acorta un hechizo de invocador.
        _item(23, "Ionian Boots of Lucidity", {"ah": 10, "ms": 45}, boots=True, gold=1100,
              spell_haste=10.0),
    ]
    return StaticData(version="test", champions={c.key: c for c in champs},
                      items={i.id: i for i in items}, refs=_refs(items),
                      champ_overrides={"heavy_healing": ["Soraka", "Aatrox"], "heavy_shields": []},
                      summoners={s.key: s for s in SPELLS},
                      insight=Rune(key="CosmicInsight", name="Perspicacia Cósmica", haste=18.0))
