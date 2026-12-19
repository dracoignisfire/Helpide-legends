"""Los cinco objetivos: que cada uno cambie la build de verdad, no solo la etiqueta.

Si "Reventar" y "DPS" dieran los mismos ítems, serían dos nombres para lo mismo. Lo que los
separa es cómo se mide la pelea (`window`) y contra quién (`target`), y eso es lo que se afirma
aquí con datos sintéticos.
"""
import pytest

from app.engine.match import Player
from app.engine.profiles import archetype_of, stat_gold
from app.engine.recommender import evaluate, recommend, situation, suggest_mode
from app.engine.scoring import (
    DEFENSE_STATS,
    MODES,
    assemble,
    candidates,
    is_damage_mode,
    normalize_mode,
    score_item,
)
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
    martillo = static.items[950]
    # Se mide el mecanismo (cuánto vale el efecto en cada objetivo) y no si entra en el top 5:
    # con un pool de catorce ítems eso depende más del pool que del modo.
    anti = _sit(static, "Jinx", gordos, "antitank").context()
    dps = _sit(static, "Jinx", gordos, "dps").context()
    pa, pd = score_item(martillo, anti), score_item(martillo, dps)
    assert pa.counter > pd.counter and pa.score > pd.score
    assert any("% de vida" in r for r in pa.reasons)


def _defensa(static, rec) -> float:
    """Cuánto oro de la build va a resistencias y vida: con eso se mide un objetivo, no con
    comparar conjuntos. Dos objetivos PUEDEN coincidir en los cinco ítems cuando el pool es
    pequeño (pasa también con el pool real, en ~3 de cada 20 partidas); lo que no puede pasar es
    que tanquear no sea más defensivo que pegar."""
    return sum(stat_gold(static.items[i].stats, DEFENSE_STATS) for i in ids(rec))


def test_luchar_queda_entre_tanquear_y_el_dano_puro(static):
    """Luchar es pegar sin caerse: ni la build de tanque ni la de daño puro."""
    enemigos = [Player("Zed"), Player("Caitlyn"), Player("Darius")]
    tank = _defensa(static, recommend(static, Player("Sett"), [], enemigos, "tank"))
    luchar = _defensa(static, recommend(static, Player("Sett"), [], enemigos, "bruiser"))
    dps = _defensa(static, recommend(static, Player("Sett"), [], enemigos, "dps"))
    assert tank >= luchar >= dps and tank > dps


def test_el_motor_no_recomienda_lo_que_su_propio_veredicto_criticaria(static):
    """El greedy elegía cada ítem viendo solo los anteriores, así que la build final podía
    contener algo que `judge` —que sí mira la build entera— llamaría "mejorable"."""
    from app.engine.review import judge, pool_for
    enemigos = [Player("Soraka"), Player("Malphite"), Player("Darius")]
    for modo in ("tank", "bruiser", "dps", "burst", "antitank"):
        s = _sit(static, "Sett", enemigos, modo)
        ctx = s.context()
        pool = candidates(ctx)
        objetos = [p.item for p in assemble(ctx, pool, [])]
        for it in objetos:
            otros = [o for o in objetos if o.id != it.id]
            v = judge(ctx, it, otros, pool_for(ctx, it, pool))
            assert v.verdict != "mejorable", (
                f"[{modo}] el motor recomienda {it.name_en} y su veredicto lo llama mejorable "
                f"({v.rank}/{v.pool})")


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
