from app.engine.match import Player
from app.engine.recommender import recommend


def ids(build):
    return [i["id"] for i in build["items"]]


def test_grievous_against_healers(static):
    rec = recommend(static, Player("Jinx"), [Player("Lux")],
                    [Player("Soraka"), Player("Aatrox"), Player("Darius")], "damage")
    assert 3 in ids(rec["builds"][0])  # Mortal Reminder


def test_tank_mode_builds_more_armor(static):
    enemies = [Player("Zed"), Player("Caitlyn"), Player("Darius")]
    tank = recommend(static, Player("Sett"), [], enemies, "tank")
    dmg = recommend(static, Player("Sett"), [], enemies, "damage")

    def armor(rec):
        return sum(static.items[i].stats.get("armor", 0) for i in ids(rec["builds"][0]))

    assert armor(tank) > armor(dmg)


def test_owned_items_are_kept_first(static):
    rec = recommend(static, Player("Jinx", (1,)), [], [Player("Malphite")], "damage")
    first = rec["builds"][0]["items"][0]
    assert first["id"] == 1 and first["owned"]
    assert rec["nextItem"]["id"] != 1


def test_bruiser_without_frontline_is_told_to_tank(static):
    rec = recommend(static, Player("Sett"), [Player("Lux"), Player("Brand")], [], None)
    assert rec["suggestedMode"] == "tank" and rec["mode"] == "tank"
    assert "desconocidos" in rec["enemyProfile"]["highlights"][0]


def test_marksman_never_gets_pure_tank_items(static):
    rec = recommend(static, Player("Jinx"), [], [Player("Zed"), Player("Darius")], "tank")
    assert not {5, 6, 7, 9} & set(ids(rec["builds"][0]))


def test_los_componentes_que_lleva_el_jugador_se_muestran(static):
    """Antes se filtraba por static.items y un jugador con componentes se veía sin ítems."""
    from app.engine.match import Match
    from app.engine.recommender import build_state

    # Kraken (final) + Pico y Espada Larga (componentes) + una poción (consumible)
    yo = Player("Jinx", (1, 1037, 1036, 2003))
    state = build_state(Match(phase="manual", game_mode="ARAM", map_id=12, me=yo,
                              enemies=[Player("Soraka")]), static, "damage")
    nombres = [i["name"] for i in state["me"]["items"]]
    assert nombres == ["Kraken Slayer", "Pico", "Espada Larga"]  # finales primero, sin la poción
    assert [i["isComponent"] for i in state["me"]["items"]] == [False, True, True]


def test_cada_item_recomendado_trae_su_receta(static):
    rec = recommend(static, Player("Jinx"), [], [Player("Soraka")], "damage")
    por_nombre = {i["name"]: i for i in rec["builds"][0]["items"]}
    kraken = por_nombre["Kraken Slayer"]
    assert [c["name"] for c in kraken["recipe"]] == ["Pico", "Espada Larga"]  # de más caro a más barato
    assert all(c["isComponent"] for c in kraken["recipe"])
    # Infinity Edge lista 1038, que no está en el registro: se omite en vez de explotar
    assert [c["name"] for c in por_nombre["Infinity Edge"]["recipe"]] == ["Pico"]


def test_un_item_final_fuera_del_pool_no_se_marca_como_componente(static):
    """Galio tenía Inmolación del Vacío (6000) y salía con borde de componente."""
    from app.engine.recommender import owned_out
    from app.static_data import ItemRef

    static.refs[223069] = ItemRef(id=223069, name="Inmolación del Vacío", gold=6000, image="",
                                  is_final=True)
    assert 223069 not in static.items  # el motor no lo recomienda...
    salida = owned_out(static, (223069, 1037))
    assert [(i["name"], i["isComponent"]) for i in salida] == [
        ("Inmolación del Vacío", False),  # ...pero se muestra como lo que es
        ("Pico", True),
    ]
