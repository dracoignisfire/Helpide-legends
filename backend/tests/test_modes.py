"""Los cinco objetivos: que cada uno cambie la build de verdad, no solo la etiqueta.

Si "Reventar" y "DPS" dieran los mismos ítems, serían dos nombres para lo mismo. Lo que los
separa es cómo se mide la pelea (`window`) y contra quién (`target`), y eso es lo que se afirma
aquí con datos sintéticos.
"""
import pytest

from app.engine.match import Player
from app.engine.profiles import archetype_of
from app.engine.recommender import evaluate, recommend, situation, suggest_mode
from app.engine.scoring import MODES, is_damage_mode, normalize_mode
from app.static_data import Item


def _sit(static, champ="Jinx", enemigos=("Malphite",), modo=None, llevo=()):
    return situation(static, Player(champ, llevo), [],
                     [Player(e) if isinstance(e, str) else e for e in enemigos], modo)


def ids(rec, i=0):
    return [it["id"] for it in rec["builds"][i]["items"]]


def test_los_cinco_objetivos_tienen_etiqueta_verbo_e_icono(static):
    """La UI los pinta con lo que manda el motor, así que no puede faltar nada."""
    assert list(MODES) == ["tank", "bruiser", "dps", "burst", "antitank"]
    for spec in MODES.values():
        assert spec.label and spec.verb and spec.icon and spec.hint
        assert spec.target in ("avg", "tanky", "squishy")
        assert spec.window > 0


def test_el_id_viejo_damage_sigue_valiendo(static):
    """Hay partidas guardadas con "damage" y clientes que lo mandan: entra como DPS."""
    assert normalize_mode("damage") == "dps"
    assert normalize_mode("tank") == "tank"
    assert normalize_mode("inventado") is None
    assert _sit(static, modo="damage").mode == "dps"


def test_reventar_mide_un_combo_y_dps_una_pelea_larga(static):
    """Misma hoja de stats: con ventana corta la velocidad de ataque casi no cuenta."""
    velocidad = static.items[11]  # Phantom Dancer: 60 % de velocidad de ataque y nada más
    burst = _sit(static, modo="burst").context()
    dps = _sit(static, modo="dps").context()
    assert MODES["burst"].window < MODES["dps"].window
    assert dps.gain(velocidad).damage > 2 * burst.gain(velocidad).damage


def test_reventar_apunta_al_mas_blando_y_antitanque_al_mas_duro(static):
    """El objetivo del modo decide contra qué resistencias se calcula todo."""
    enemigos = [Player("Malphite", (5,)), Player("Lux")]  # Malphite con Randuin's encima
    burst = _sit(static, enemigos=enemigos, modo="burst").context()
    anti = _sit(static, enemigos=enemigos, modo="antitank").context()
    medio = _sit(static, enemigos=enemigos, modo="dps").context()

    assert anti.target.name == "Malphite" and burst.target.name == "Lux"
    assert anti.target.armor > medio.target.armor > burst.target.armor
    assert "Malphite" not in medio.target.name  # el medio no es nadie en concreto


def test_la_penetracion_vale_mas_en_antitanque_que_en_reventar(static):
    """Contra el gordo la penetración rinde; contra el blando, menos."""
    enemigos = [Player("Malphite", (5,)), Player("Lux")]
    pen = static.items[3]  # Mortal Reminder: 35 % de penetración de armadura
    anti = _sit(static, enemigos=enemigos, modo="antitank").context()
    burst = _sit(static, enemigos=enemigos, modo="burst").context()
    assert anti.gain(pen).damage > burst.gain(pen).damage


def test_el_dano_por_porcentaje_de_vida_sube_en_antitanque(static):
    """`max_hp_dmg` contra un equipo gordo es el efecto que define el modo."""
    static.items[950] = Item(id=950, name="Martillo de vida", name_en="", gold=3000, tags=[],
                             stats={"ad": 45, "as": 25}, effects={"max_hp_dmg"}, is_boots=False,
                             image="")
    gordos = [Player("Malphite"), Player("Sett"), Player("Darius")]
    anti = recommend(static, Player("Jinx"), [], gordos, "antitank")
    dps = recommend(static, Player("Jinx"), [], gordos, "dps")
    puesto = {r["id"]: i for i, r in enumerate(anti["builds"][0]["items"])}
    otro = {r["id"]: i for i, r in enumerate(dps["builds"][0]["items"])}
    assert 950 in puesto and 950 in otro
    assert puesto[950] <= otro[950]  # en antitanque va igual o antes


def test_tanquear_y_luchar_no_dan_la_misma_build(static):
    """Luchar es pegar sin caerse: ni la build de tanque ni la de daño puro."""
    enemigos = [Player("Zed"), Player("Caitlyn"), Player("Darius")]
    tank = set(ids(recommend(static, Player("Sett"), [], enemigos, "tank")))
    luchar = set(ids(recommend(static, Player("Sett"), [], enemigos, "bruiser")))
    dps = set(ids(recommend(static, Player("Sett"), [], enemigos, "dps")))
    assert tank != luchar and luchar != dps


@pytest.mark.parametrize(("champ", "espera"), [
    ("Jinx", "dps"),        # tiradora: su daño está en los autoataques
    ("Zed", "burst"),       # asesino: matar de un combo
    ("Lux", "burst"),       # maga de burst
    ("Malphite", "tank"),   # tanque sin otra primera línea
])
def test_sugiere_el_objetivo_que_le_pega_al_campeon(static, champ, espera):
    arquetipo = archetype_of(static.champions[champ], static)
    assert suggest_mode(arquetipo, [], static)[0] == espera


def test_contra_un_equipo_gordo_sugiere_antitanque(static):
    """El objetivo no sale solo del campeón: contra cinco gordos hay que derretirlos."""
    gordos = [Player("Malphite"), Player("Sett"), Player("Darius")]
    s = _sit(static, "Jinx", gordos)
    assert s.suggested == "antitank"
    assert "mucha vida" in s.reason
    # Contra un equipo blando sigue siendo DPS.
    assert _sit(static, "Jinx", [Player("Lux"), Player("Soraka")]).suggested == "dps"


def test_sin_primera_linea_al_luchador_le_toca_tanquear(static):
    s = _sit(static, "Sett", [Player("Lux")])
    assert s.suggested == "tank" and "primera línea" in s.reason


def test_el_contraste_de_un_modo_de_dano_es_tanquear(static):
    """La tercera build ofrece el contraste útil, no "el otro modo" (ya no hay dos)."""
    assert _sit(static, modo="burst").contrast_mode() == "tank"
    assert is_damage_mode(_sit(static, "Malphite", modo="tank").contrast_mode())


def test_el_evaluador_ofrece_el_mejor_de_los_otros_objetivos(static):
    """Un ítem mixto en modo DPS: la respuesta útil es en qué objetivo sí valdría.

    Con cinco objetivos se prueban los cuatro restantes y se ofrece el que mejor lo deja, no
    "el otro" (que ya no existe).
    """
    s = _sit(static, "Jinx", [Player("Zed"), Player("Darius")], "dps")
    out = evaluate(s, static.items[4])  # Guardian Angel: AD y armadura
    assert out["verdict"] == "mejorable"
    assert out["otherMode"] is not None
    assert out["otherMode"]["modeLabel"] == "Tanquear"
    assert out["otherMode"]["verdict"] == "buena"
    # Y un ítem que ya es lo mejor en el objetivo activo no ofrece ningún otro.
    assert evaluate(_sit(static, "Jinx", [Player("Soraka")], "dps"),
                    static.items[2])["otherMode"] is None


def test_el_catalogo_de_objetivos_viaja_al_estado(static):
    """La UI pinta los botones con esto: si falta, no hay selector."""
    from app.engine.match import Match
    from app.engine.recommender import build_state

    state = build_state(Match(phase="manual", game_mode="ARAM", map_id=12, me=Player("Jinx"),
                              enemies=[Player("Soraka")]), static, "burst")
    assert [m["id"] for m in state["modes"]] == list(MODES)
    assert all(m["label"] and m["icon"] and m["hint"] for m in state["modes"])
    assert state["recommendation"]["modeLabel"] == "Reventar"
