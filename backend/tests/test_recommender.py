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
