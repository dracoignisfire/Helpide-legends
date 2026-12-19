"""Los dos mapas: ARAM y Grieta del Invocador. Sin red.

Lo que se afirma aqui es que el mapa cambia tres cosas concretas —la tienda, los multiplicadores
de Riot y cuanto dura la partida— y que el rol, que solo existe en la Grieta, llega hasta el
objetivo sugerido.
"""
from __future__ import annotations

from app.engine.champselect import score_champion
from app.engine.match import Match, Player, match_from_raw, role_of
from app.engine.postmortem import map_of
from app.engine.profiles import aram_mods
from app.engine.recommender import build_state, recommend, situation, suggest_mode
from app.engine.scoring import boots_in_shop, candidates, in_shop
from app.live.sources import RawSnapshot
from app.static_data import Item


def _solo_grieta(static, iid=970, name="Bastionbreaker"):
    """Un item que no se vende en ARAM, como el Angel Guardian o el Hubris."""
    static.items[iid] = Item(id=iid, name=name, name_en=name, gold=3000, tags=[],
                             stats={"ad": 55, "armor": 30}, effects=set(), is_boots=False,
                             image="", maps=frozenset({"rift"}))
    return static.items[iid]


def _botas_de_grieta(static, iid=971):
    static.items[iid] = Item(id=iid, name="Marcha Veloz", name_en="Swiftmarch", gold=1000, tags=[],
                             stats={"ms": 55}, effects=set(), is_boots=True, image="",
                             maps=frozenset({"rift"}))
    return static.items[iid]


# --- de donde sale el mapa ---

def test_el_mapa_manda_sobre_el_modo_y_la_cola():
    """`mapNumber` lo da el juego y no miente; una cola nueva puede no estar en las listas."""
    assert Match(map_id=11).map_key == "rift"
    assert Match(map_id=12).map_key == "aram"
    # Sin mapa se deduce de la cola o del modo
    assert Match(queue_id=420).map_key == "rift"          # clasificatoria en solitario
    assert Match(queue_id=440).map_key == "rift"          # flexible
    assert Match(queue_id=400).map_key == "rift"          # normal draft
    assert Match(queue_id=450).map_key == "aram"
    assert Match(queue_id=2400).map_key == "aram"         # Caos
    assert Match(game_mode="CLASSIC").map_key == "rift"
    assert Match(game_mode="KIWI").map_key == "aram"
    # Sin nada se asume ARAM, que es para lo que nacio la app
    assert Match().map_key == "aram"
    # Y un mapa raro con cola de ARAM no se va a la Grieta
    assert Match(map_id=12, game_mode="CLASSIC").map_key == "aram"


def test_la_clasificatoria_es_grieta():
    m = Match(queue_id=420, game_mode="CLASSIC", map_id=11)
    assert m.is_rift and not m.is_aram and not m.is_mayhem


def test_el_mapa_llega_desde_la_seleccion_de_campeon(static):
    """En seleccion de campeon el Live Client no existe: el mapa solo puede venir de la LCU."""
    raw = RawSnapshot(lcu_phase="ChampSelect", lcu_queue_id=420, lcu_game_mode="CLASSIC",
                      lcu_map_id=11, champ_select={"localPlayerCellId": 0, "myTeam": [
                          {"cellId": 0, "championId": 1, "assignedPosition": "middle"},
                          {"cellId": 1, "championId": 7, "assignedPosition": "top"}]})
    m = match_from_raw(raw, static)
    assert m.phase == "champ_select" and m.map_key == "rift"
    assert m.me is not None and m.me.role == "medio"
    assert m.allies[0].role == "top"


def test_el_rol_se_normaliza_venga_como_venga():
    assert role_of("MIDDLE") == "medio" and role_of("middle") == "medio"
    assert role_of("UTILITY") == "soporte" and role_of("BOTTOM") == "tirador"
    assert role_of("JUNGLE") == "jungla" and role_of("TOP") == "top"
    # En ARAM el cliente manda cadena vacia, y eso no es un rol
    assert role_of("") == "" and role_of(None) == "" and role_of("NONE") == ""


def test_el_analisis_deduce_el_mapa_de_la_cola():
    assert map_of(420, "CLASSIC") == "rift"
    assert map_of(450, "ARAM") == "aram"
    assert map_of(2400, "KIWI") == "aram"
    assert map_of(None, None) == "aram"


# --- la tienda ---

def test_la_tienda_depende_del_mapa(static):
    _solo_grieta(static)
    _botas_de_grieta(static)
    en_aram = situation(static, Player("Sett"), [], [Player("Zed")], "tank", map_key="aram").context()
    en_grieta = situation(static, Player("Sett"), [], [Player("Zed")], "tank", map_key="rift").context()

    assert 970 not in {i.id for i in in_shop(en_aram)}
    assert 970 in {i.id for i in in_shop(en_grieta)}
    assert 971 not in {b.id for b in boots_in_shop(en_aram)}
    assert 971 in {b.id for b in boots_in_shop(en_grieta)}
    # Y el pool de candidatos hereda el filtro
    assert 970 not in {i.id for i in candidates(en_aram)}
    assert 970 in {i.id for i in candidates(en_grieta)}


def test_un_item_de_otro_mapa_nunca_entra_a_la_build(static):
    _solo_grieta(static)
    rec = recommend(static, Player("Sett"), [], [Player("Zed")], "tank", map_key="aram")
    todos = {it["id"] for b in rec["builds"] for it in b["items"]}
    assert 970 not in todos


def test_el_catalogo_si_lo_conoce_para_poder_nombrarlo(static):
    """El historico y el analisis tienen que poder nombrar un item que el jugador llevo en otra
    partida, aunque hoy este en ARAM: por eso el catalogo es uno solo y quien filtra es el motor."""
    it = _solo_grieta(static)
    assert static.items[it.id].name == "Bastionbreaker"


# --- los multiplicadores de Riot ---

def test_los_ajustes_de_aram_no_se_aplican_en_la_grieta(static):
    """Soraka lleva multiplicadores de ARAM en el fixture; en la Grieta no existen."""
    soraka = static.champions["Soraka"]
    soraka.aram = {"dmg_dealt": 0.9, "dmg_taken": 1.1, "healing": 0.8}
    assert aram_mods(soraka, "aram") == soraka.aram
    assert aram_mods(soraka, "rift") == {}

    # Se mide sobre la amenaza del campeon y no sobre el perfil del equipo, que satura en 1.0
    from app.engine.profiles import threat_of
    en_aram = threat_of(soraka, static, [], "aram")
    en_grieta = threat_of(soraka, static, [], "rift")
    assert en_grieta.healing > en_aram.healing   # en ARAM Riot le recorta la curacion
    assert en_grieta.physical + en_grieta.magic > en_aram.physical + en_aram.magic

    # Y en un tanque, el "recibe mas dano en ARAM" tambien se nota
    malphite = static.champions["Malphite"]
    malphite.aram = {"dmg_taken": 1.2}
    assert (threat_of(malphite, static, [], "rift").tank
            > threat_of(malphite, static, [], "aram").tank)


def test_la_banca_no_cita_ajustes_de_aram_en_la_grieta(static):
    static.champions["Soraka"].aram = {"dmg_dealt": 1.6}
    _, razones_aram = score_champion("Soraka", static, ["Jinx"], "aram")
    _, razones_rift = score_champion("Soraka", static, ["Jinx"], "rift")
    assert any("en ARAM" in r for r in razones_aram)
    assert not any("en ARAM" in r for r in razones_rift)


# --- el rol ---

def test_el_rol_cambia_el_objetivo_sugerido(static):
    """Un tirador que juega de soporte no juega para hacer daño: el rol manda sobre el arquetipo."""
    sin_rol, _ = suggest_mode("marksman", [], static)
    soporte, motivo = suggest_mode("marksman", [], static, role="soporte")
    tirador, _ = suggest_mode("marksman", [], static, role="tirador")
    assert sin_rol == "dps" and tirador == "dps"
    assert soporte == "tank" and "soporte" in motivo


def test_el_rol_viaja_hasta_el_estado(static):
    m = Match(phase="in_game", game_mode="CLASSIC", queue_id=420, map_id=11, game_time=600,
              me=Player("Jinx", role="tirador"), enemies=[Player("Zed")])
    st = build_state(m, static, None)
    assert st["mapKey"] == "rift" and st["mapLabel"] == "Grieta del Invocador"
    assert st["isRift"] is True and st["isAram"] is False
    assert st["me"]["role"] == "tirador"
    assert st["recommendation"]["role"] == "tirador"
    assert st["recommendation"]["mapKey"] == "rift"
    # Y el aviso de lo que el motor NO sabe de la Grieta
    assert "runas" in st["message"]


def test_en_aram_no_hay_rol_y_no_se_inventa(static):
    m = Match(phase="in_game", game_mode="ARAM", queue_id=450, map_id=12, game_time=600,
              me=Player("Jinx"), enemies=[Player("Zed")])
    st = build_state(m, static, None)
    assert st["mapKey"] == "aram" and st["me"]["role"] is None
    assert st["recommendation"]["role"] is None


# --- cuanto dura la partida ---

class _PriorsPorMapa:
    def for_champion(self, _version, _champion, _conditions):
        return None

    def game_minutes(self, map_key="aram"):
        return {"aram": 20.0, "rift": 31.0}.get(map_key)


def test_sin_datos_del_mapa_el_respaldo_es_el_suyo(static):
    """Sin partidas de Grieta en la base, usar los 20 min de ARAM haria que el motor dijera "ya no
    le da tiempo a cargarse" en el minuto 15 de una partida a la que le quedan otros 15. Y se
    DICE que es un respaldo: el reloj no puede presumir de medido cuando no lo esta."""
    class _SinDatos:
        def for_champion(self, _v, _c, _cond):
            return None

        def game_minutes(self, _map_key="aram"):
            return None

    aram = situation(static, Player("Sett"), [], [Player("Zed")], "tank", _SinDatos(), 5.0, "aram")
    rift = situation(static, Player("Sett"), [], [Player("Zed")], "tank", _SinDatos(), 5.0, "rift")
    assert aram.game_minutes == 20.0 and rift.game_minutes == 30.0
    assert aram.measured is False and rift.measured is False
    medido = situation(static, Player("Sett"), [], [Player("Zed")], "tank", _PriorsPorMapa(),
                       5.0, "rift")
    assert medido.game_minutes == 31.0 and medido.measured is True


def test_la_duracion_se_mide_por_mapa(static):
    """Un ARAM dura ~20 min y una de Grieta bastante mas: de ahi sale cuanto le da tiempo a
    cargarse a un item que se potencia."""
    priors = _PriorsPorMapa()
    aram = situation(static, Player("Sett"), [], [Player("Zed")], "tank", priors, 5.0, "aram")
    rift = situation(static, Player("Sett"), [], [Player("Zed")], "tank", priors, 5.0, "rift")
    assert aram.game_minutes == 20.0 and rift.game_minutes == 31.0
    assert aram.context().remaining == 15.0 and rift.context().remaining == 26.0
