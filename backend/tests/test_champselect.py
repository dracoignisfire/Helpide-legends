from app.engine.augments import Offered, rank, resolve
from app.engine.champselect import rank_bench, score_champion
from app.engine.match import Player
from app.engine.profiles import team_profile


def names(rows):
    return [r["name"] for r in rows]


def test_tanque_gana_cuando_el_equipo_no_aguanta(static):
    rows = rank_bench(static, Player("Jinx"), [Player("Lux"), Player("Brand")], ["Caitlyn", "Malphite"])
    bench = [r for r in rows if not r["isCurrent"]]
    assert bench[0]["key"] == "Malphite"
    assert any("primera línea" in r for r in bench[0]["reasons"])


def test_equipo_todo_fisico_valora_dano_magico(static):
    score, reasons = score_champion("Lux", static, ["Jinx", "Darius", "Zed"])
    assert any("suma daño mágico" in r for r in reasons)
    assert score > 0


def test_tu_pick_actual_va_al_final_y_se_compara(static):
    rows = rank_bench(static, Player("Jinx"), [Player("Lux"), Player("Brand")], ["Malphite"])
    assert rows[-1]["isCurrent"] and rows[-1]["key"] == "Jinx"
    assert "Encajan mejor" in rows[-1]["reasons"][0]


def test_sin_banca_no_hay_ranking(static):
    assert rank_bench(static, Player("Jinx"), [Player("Lux")], []) == [
        r for r in rank_bench(static, Player("Jinx"), [Player("Lux")], []) if r["isCurrent"]
    ]


def test_aumento_anticuracion_gana_contra_sanadores(static):
    enemy = team_profile([Player("Soraka"), Player("Aatrox")], static)
    rows = rank(
        [Offered("Movilidad", ("ms",)), Offered("Castigo", ("anti_heal",)), Offered("Vacío", ())],
        static, "marksman", "damage", enemy,
    )
    assert names(rows)[0] == "Castigo" and rows[0]["pick"] is True
    assert any("Anticuración" in r for r in rows[0]["reasons"])
    sin_tags = next(r for r in rows if r["name"] == "Vacío")
    assert sin_tags["score"] == 0 and "etiquetas" in sin_tags["reasons"][0]


def test_modo_aguantar_prefiere_resistencias(static):
    enemy = team_profile([Player("Zed"), Player("Caitlyn"), Player("Darius")], static)
    ofertas = [Offered("Filo", ("ad", "crit")), Offered("Muro", ("armor", "hp"))]
    tank = names(rank(ofertas, static, "tank", "tank", enemy))
    dmg = names(rank(ofertas, static, "marksman", "damage", enemy))
    assert tank[0] == "Muro" and dmg[0] == "Filo"


def test_etiquetas_salen_del_catalogo_si_no_vienen(static):
    static.mayhem_augments = {"catalogo": {"Sed de Sangre": ["ad", "lifesteal"]}}
    from app.engine.augments import load_catalog

    out = resolve([Offered("Sed de Sangre", ())], load_catalog(static))
    assert out[0].tags == ("ad", "lifesteal")
