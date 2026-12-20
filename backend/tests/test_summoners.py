"""El reloj de los hechizos de invocador. Sin red.

Lo que se afirma aquí es el reparto de responsabilidades: el cliente dice QUIÉN lleva QUÉ y
cuánto dura, la app calcula la aceleración que puede ver (ítems, runa marcada, mapa) y el
LANZAMIENTO lo pone el jugador a mano, porque ninguna API lo publica. Un cast que nadie marcó
tiene que quedarse en None: inventarlo sería afirmar algo que la app no vio.
"""
from __future__ import annotations

import pytest

from app.engine.match import Match, Player, match_from_raw
from app.engine.recommender import build_state
from app.engine.summoners import (
    SpellBoard,
    board_out,
    cooldown_of,
    haste_of,
    map_haste,
    pid_of,
    slots_of,
)
from app.live.sources import RawSnapshot

LUCIDEZ = 23  # Ionian Boots of Lucidity en el fixture: +10 de aceleración


def _live(**spells):
    """Un playerlist del Live Client con los hechizos tal como los publica."""
    def crudo(key):
        return {"displayName": key,
                "rawDisplayName": f"GeneratedTip_SummonerSpell_{key}_DisplayName",
                "rawDescription": f"GeneratedTip_SummonerSpell_{key}_Description"}

    jugadores, nombre = [], ""
    for riot_id, (champ, equipo, par) in spells.items():
        nombre = riot_id.replace("_", "#")
        jugadores.append({"riotId": nombre, "championName": champ, "team": equipo, "items": [],
                          "summonerSpells": {"summonerSpellOne": crudo(par[0]),
                                             "summonerSpellTwo": crudo(par[1])}})
    return RawSnapshot(lcu_phase="InProgress", lcu_queue_id=450, lcu_game_mode="ARAM",
                       lcu_map_id=12,
                       live={"activePlayerName": jugadores[0]["riotId"] if jugadores else "",
                             "allPlayers": jugadores,
                             "gameData": {"gameMode": "ARAM", "mapNumber": 12, "gameTime": 300.0}})


def _partida(static, *, spells=("SummonerFlash", "SummonerSnowball"), items=(), minute=5.0):
    return Match(phase="in_game", game_mode="ARAM", queue_id=450, map_id=12,
                 game_time=minute * 60,
                 me=Player("Sett", items=tuple(items), pid="Yo#LAN", spells=spells),
                 enemies=[Player("Zed", pid="Rival#LAN", spells=("SummonerFlash", "SummonerDot"))])


# --- de dónde sale qué hechizo lleva cada uno ---

def test_el_hechizo_se_reconoce_venga_como_venga(static):
    """Tres formatos distintos según por dónde entre el dato, y un solo sitio que los conoce."""
    assert static.spell_of(4).key == "SummonerFlash"                     # selección de campeón
    assert static.spell_of("SummonerFlash").key == "SummonerFlash"       # clave de Data Dragon
    assert static.spell_of(
        "GeneratedTip_SummonerSpell_SummonerSnowball_DisplayName").key == "SummonerSnowball"
    assert static.spell_of("Destello").key == "SummonerFlash"            # el nombre traducido
    assert static.spell_of("destello").key == "SummonerFlash"            # y sin distinguir caso
    assert static.spell_of("Teleportación").key == "SummonerTeleport"    # con tilde
    assert static.spell_of("no existe") is None
    assert static.spell_of(None) is None and static.spell_of("") is None


def test_entre_dos_hechizos_con_el_mismo_nombre_gana_el_de_siempre(static):
    """Hay un "Destello" por modo (Jade, Arena). Por nombre tiene que salir el normal."""
    assert static.spell_of("Destello").num_id == 4
    assert static.spell_of(74).key == "SummonerFlash_Jade"  # por id sí se puede pedir el otro


def test_los_hechizos_llegan_del_live_client(static):
    raw = _live(Yo_LAN=("Sett", "ORDER", ("SummonerFlash", "SummonerSnowball")),
                Rival_LAN=("Zed", "CHAOS", ("SummonerFlash", "SummonerDot")))
    m = match_from_raw(raw, static)
    assert m.me is not None and m.me.spells == ("SummonerFlash", "SummonerSnowball")
    assert m.enemies[0].spells == ("SummonerFlash", "SummonerDot")


def test_los_hechizos_de_los_aliados_se_saben_desde_la_seleccion(static):
    """En selección de campeón el Live Client no existe: esto sale de `spell1Id` de la LCU."""
    raw = RawSnapshot(lcu_phase="ChampSelect", lcu_queue_id=450, lcu_game_mode="ARAM",
                      lcu_map_id=12, champ_select={"localPlayerCellId": 0, "myTeam": [
                          {"cellId": 0, "championId": 1, "spell1Id": 4, "spell2Id": 32},
                          {"cellId": 1, "championId": 7, "spell1Id": 7, "spell2Id": 4}]})
    m = match_from_raw(raw, static)
    assert m.me is not None and m.me.spells == ("SummonerFlash", "SummonerSnowball")
    assert m.allies[0].spells == ("SummonerHeal", "SummonerFlash")


def test_sin_datos_del_cliente_no_se_inventan_hechizos(static):
    raw = _live(Yo_LAN=("Sett", "ORDER", ("SummonerFlash", "SummonerSnowball")))
    raw.live["allPlayers"][0].pop("summonerSpells")
    m = match_from_raw(raw, static)
    assert m.me is not None and m.me.spells == ()
    # Y la fila existe igual: el jugador está, solo que sin hechizos que contar
    filas = board_out(static, m, SpellBoard())["players"]
    assert [f["champion"] for f in filas] == ["Sett"] and filas[0]["spells"] == []


# --- cuánto dura ---

def test_el_tiempo_base_es_el_de_la_ficha(static):
    m = _partida(static)
    slots = slots_of(static, m.me, "Yo#LAN", SpellBoard(), "aram")
    assert [s["name"] for s in slots] == ["Destello", "Marca"]
    assert [s["cooldown"] for s in slots] == [300.0, 80.0]
    assert slots[0]["haste"] == 0 and slots[0]["hasteWhy"] == []


def test_las_botas_de_lucidez_acortan_el_reloj_solas(static):
    """El Live Client ya dice qué lleva puesto cada uno: no hay que preguntarle nada al jugador."""
    m = _partida(static, items=[LUCIDEZ])
    slots = slots_of(static, m.me, "Yo#LAN", SpellBoard(), "aram")
    assert slots[0]["cooldown"] == pytest.approx(272.7, abs=0.1)   # 300 × 100/110
    assert slots[0]["baseCooldown"] == 300.0                        # la ficha no se toca
    assert "Ionian Boots of Lucidity (+10)" in slots[0]["hasteWhy"]


def test_la_runa_no_se_puede_ver_y_por_eso_se_marca(static):
    """Perspicacia Cósmica no es una runa principal: el cliente no la publica de los demás."""
    m = _partida(static)
    board = SpellBoard()
    sin = slots_of(static, m.me, "Yo#LAN", board, "aram")[0]["cooldown"]
    board.set_insight("Yo#LAN", True)
    con = slots_of(static, m.me, "Yo#LAN", board, "aram")
    assert con[0]["cooldown"] == pytest.approx(254.2, abs=0.1)      # 300 × 100/118
    assert con[0]["cooldown"] < sin
    assert "Perspicacia Cósmica (+18)" in con[0]["hasteWhy"]
    board.set_insight("Yo#LAN", False)
    assert slots_of(static, m.me, "Yo#LAN", board, "aram")[0]["cooldown"] == sin


def test_la_aceleracion_se_suma_y_se_dice_de_donde_sale(static):
    board = SpellBoard()
    board.set_insight("Yo#LAN", True)
    m = _partida(static, items=[LUCIDEZ])
    total, porque = haste_of(static, m.me, "Yo#LAN", board, "aram")
    assert total == 28.0
    assert porque == ["Ionian Boots of Lucidity (+10)", "Perspicacia Cósmica (+18)"]
    assert cooldown_of(300.0, 28.0) == pytest.approx(234.4, abs=0.1)


def test_el_ajuste_del_mapa_sale_del_archivo_y_se_nombra(static):
    """Ninguna API publica lo que el mapa le hace a los hechizos: por eso es un override."""
    assert map_haste(static, "aram") == 0.0   # el fixture no trae el archivo
    static.summoner_overrides = {"haste": {"aram": 25}}
    m = _partida(static)
    slots = slots_of(static, m.me, "Yo#LAN", SpellBoard(), "aram")
    assert slots[0]["cooldown"] == pytest.approx(240.0, abs=0.1)   # 300 × 100/125
    assert "ARAM (+25)" in slots[0]["hasteWhy"]
    # Y en el otro mapa no se aplica el de este
    assert map_haste(static, "rift") == 0.0


# --- el lanzamiento, que es lo único que pone el jugador ---

def test_sin_marcar_nada_no_hay_reloj(static):
    m = _partida(static)
    slots = slots_of(static, m.me, "Yo#LAN", SpellBoard(), "aram")
    assert all(s["castAt"] is None and s["readyAt"] is None for s in slots)


def test_marcar_un_lanzamiento_pone_cuando_vuelve(static):
    m = _partida(static, minute=5.0)          # segundo 300
    board = SpellBoard()
    board.cast("Rival#LAN", "SummonerFlash", 290.0)
    slots = slots_of(static, m.enemies[0], "Rival#LAN", board, "aram")
    destello = next(s for s in slots if s["key"] == "SummonerFlash")
    assert destello["castAt"] == 290.0 and destello["readyAt"] == 590.0
    # El otro hechizo del mismo jugador sigue listo
    assert next(s for s in slots if s["key"] == "SummonerDot")["castAt"] is None


def test_el_reloj_se_guarda_en_tiempo_de_partida(static):
    """Así recargar la página o abrirla en el celular no descuadra ni pierde los tiempos: lo que
    se guarda es el segundo de PARTIDA, no la hora del computador."""
    board = SpellBoard()
    board.cast("Rival#LAN", "SummonerFlash", 290.0)
    assert board.casts[("Rival#LAN", "SummonerFlash")] == 290.0


def test_un_reloj_mal_marcado_se_puede_borrar(static):
    board = SpellBoard()
    board.cast("Rival#LAN", "SummonerFlash", 290.0)
    board.ready("Rival#LAN", "SummonerFlash")
    assert ("Rival#LAN", "SummonerFlash") not in board.casts
    board.ready("Rival#LAN", "SummonerFlash")  # borrar dos veces no revienta


def test_las_botas_compradas_a_medio_reloj_recalculan_lo_que_queda(static):
    """Es lo que hace el propio juego: la aceleración se aplica al calcular, no al lanzar."""
    board = SpellBoard()
    board.cast("Yo#LAN", "SummonerFlash", 100.0)
    sin = slots_of(static, Player("Sett", pid="Yo#LAN", spells=("SummonerFlash",)),
                   "Yo#LAN", board, "aram")[0]
    con = slots_of(static, Player("Sett", items=(LUCIDEZ,), pid="Yo#LAN",
                                  spells=("SummonerFlash",)), "Yo#LAN", board, "aram")[0]
    assert sin["readyAt"] == 400.0
    assert con["readyAt"] == pytest.approx(372.7, abs=0.1)


# --- de quién es cada reloj ---

def test_dos_partidas_no_comparten_relojes(static):
    """Misma regla que el histórico de compras: al salir de la partida se borra todo."""
    board = SpellBoard()
    board.observe(_partida(static, minute=5.0))
    board.cast("Rival#LAN", "SummonerFlash", 290.0)
    board.set_insight("Rival#LAN", True)
    assert board.observe(Match(phase="waiting")) is True
    assert board.casts == {} and board.insight == set()


def test_si_el_reloj_retrocede_es_otra_partida(static):
    board = SpellBoard()
    board.observe(_partida(static, minute=12.0))
    board.cast("Rival#LAN", "SummonerFlash", 700.0)
    assert board.observe(_partida(static, minute=0.2)) is True
    assert board.casts == {}
    # Un bajón pequeño (el reloj del cliente da saltos) no borra nada
    board.cast("Rival#LAN", "SummonerFlash", 10.0)
    assert board.observe(_partida(static, minute=0.1)) is False
    assert board.casts


def test_el_pid_es_el_mismo_que_usa_el_historico(static):
    """Se indexa por riotId, nunca por campeón: en ARAM el mismo campeón puede estar en los dos
    equipos. Sin riotId se sintetiza con el bando, igual que en el histórico de compras."""
    assert pid_of("enemy", Player("Zed", pid="Rival#LAN")) == "Rival#LAN"
    assert pid_of("enemy", Player("Zed")) == "enemy:Zed"


# --- lo que recibe la UI ---

def test_el_tablero_llega_al_estado_con_los_diez(static):
    m = _partida(static)
    board = SpellBoard()
    board.cast("Rival#LAN", "SummonerFlash", 200.0)
    st = build_state(m, static, "tank", [], None, None, board)
    tablero = st["summoners"]
    assert st["gameTime"] == 300.0
    assert [f["side"] for f in tablero["players"]] == ["me", "enemy"]
    assert [f["player"] for f in tablero["players"]] == ["Yo#LAN", "Rival#LAN"]
    assert tablero["players"][1]["championName"] == "Zed"
    assert tablero["known"] is True
    rival = tablero["players"][1]["spells"]
    assert next(s["readyAt"] for s in rival if s["key"] == "SummonerFlash") == 500.0
    # La runa se nombra con su número real, que sale del texto del parche
    assert tablero["insightRune"] == {"name": "Perspicacia Cósmica", "haste": 18.0}


def test_fuera_de_partida_el_tablero_esta_vacio_pero_existe(static):
    st = build_state(Match(phase="waiting"), static, None, [], None, None, SpellBoard())
    assert st["summoners"] == {"players": [], "mapHaste": 0.0,
                               "insightRune": {"name": "Perspicacia Cósmica", "haste": 18.0},
                               "known": False}
    assert st["gameTime"] is None


def test_un_hechizo_que_no_esta_en_el_catalogo_no_pinta_reloj(static):
    """Si Riot saca un hechizo nuevo, mejor no enseñar un tiempo inventado."""
    m = _partida(static, spells=("SummonerFlash", "SummonerLoQueSea"))
    slots = slots_of(static, m.me, "Yo#LAN", SpellBoard(), "aram")
    assert [s["key"] for s in slots] == ["SummonerFlash"]


# --- el reloj con el que se fecha un lanzamiento ---

def test_el_hub_no_deja_atras_el_reloj_de_la_partida(static):
    """Un Destello marcado AHORA tiene que fecharse donde está el reloj ahora.

    La firma de la partida no incluye `game_time`, así que entre dos compras pueden pasar minutos
    sin que el hub repinte nada. Si `self.match` se quedara en la última vuelta que sí cambió,
    el lanzamiento se anotaría en el pasado y la cuenta atrás saldría corta.
    """
    import asyncio

    from app.live.hub import Hub
    from app.live.sources import DemoSource

    hub = Hub(static, DemoSource(), 1.0)
    asyncio.run(hub.update(_partida(static, minute=5.0)))
    asyncio.run(hub.update(_partida(static, minute=9.0)))   # misma firma, solo corrió el reloj
    assert hub.match.game_time == 540.0

    asyncio.run(hub.set_spell("Rival#LAN", "SummonerFlash", hub.match.game_time))
    fila = next(f for f in hub.state["summoners"]["players"] if f["pid"] == "Rival#LAN")
    destello = next(s for s in fila["spells"] if s["key"] == "SummonerFlash")
    assert destello["castAt"] == 540.0 and destello["readyAt"] == 840.0
