from app.static_data import build_items, detect_effects, parse_stats

DESC = ("<mainText><stats><attention>40</attention> Attack Damage<br><attention>30%</attention> Armor Penetration"
        "<br><attention>4%</attention> Move Speed</stats><br><li><passive>Sepsis:</passive> Dealing physical "
        "damage to enemy champions applies <keyword>40% Grievous Wounds</keyword>.</mainText>")


def test_parse_stats():
    assert parse_stats(DESC) == {"ad": 40.0, "armor_pen": 30.0, "ms_pct": 4.0}


def test_detect_effects():
    assert "grievous" in detect_effects(DESC)
    assert "stasis" in detect_effects("<active>Active</active> Enter <status>Stasis</status> for 2.5 seconds.")


def _it(name, total, tags=(), maps=None, purchasable=True, into=None, desc="", in_store=True):
    data = {"name": name, "gold": {"total": total, "purchasable": purchasable}, "tags": list(tags),
            "maps": maps if maps is not None else {"12": True}, "description": desc}
    if into:
        data["into"] = into
    if not in_store:
        data["inStore"] = False
    return data


def test_build_items_filters():
    en = {"data": {
        "1001": _it("Boots", 300, ["Boots"]),
        "3006": _it("Berserker's Greaves", 1100, ["Boots"],
                    desc="<stats><attention>25%</attention> Attack Speed</stats>"),
        "1037": _it("Pickaxe", 875, into=["3033"],
                    desc="<stats><attention>25</attention> Attack Damage</stats>"),
        "3033": _it("Mortal Reminder", 3000, desc=DESC),
        "3040": _it("Seraph's Embrace", 3000, purchasable=False, in_store=False),
        "3003": _it("Archangel's Staff", 2900, into=["3040"],
                    desc="<stats><attention>70</attention> Ability Power</stats>"),
        "3999": _it("SR Only", 3000, maps={"11": True, "12": False}),
        "2052": _it("Poro-Snax", 0, ["Consumable"]),
    }}
    items = build_items("1.0", en, None, {})
    # El catalogo es uno solo para los dos mapas: el de la Grieta entra, marcado con donde se
    # vende. Quien decide que hay en la tienda de ESTA partida es el motor, no el catalogo: asi
    # el historico y el analisis pueden nombrar cualquier item que el jugador haya llevado.
    assert set(items) == {3006, 3033, 3003, 3999}
    assert items[3999].maps == frozenset({"rift"})       # solo Grieta
    assert items[3033].maps == frozenset({"aram"})        # el `_it` de arriba solo marca el 12
    assert items[3006].is_boots and items[3006].stats == {"as": 25.0}
    assert "grievous" in items[3033].effects
