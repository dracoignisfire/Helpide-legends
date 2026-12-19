"""Analisis de partidas terminadas: parseo del marcador final y resumen. Sin red.

Los datos son sinteticos y siguen la forma que publica el historial del cliente (LCU), con las
estadisticas anidadas en `stats`. El caso plano (Match-V5) tambien se prueba: la app no sabe cual
de los dos esquemas le va a tocar.
"""
from __future__ import annotations

from app.engine.postmortem import analyze
from app.engine.timeline import Timeline
from app.history import GameKey, History
from app.live.sources import trim_game
from app.postgame import PostGame, parse_game, totals


def _stats(win, k, d, a, gold, dmg, phys=0, magic=0, taken=0, mitigated=0, items=(), heal=0):
    llenos = list(items) + [0] * (7 - len(items))
    return {"win": win, "kills": k, "deaths": d, "assists": a, "champLevel": 18,
            "goldEarned": gold, "goldSpent": int(gold * 0.95),
            "totalDamageDealtToChampions": dmg, "physicalDamageDealtToChampions": phys,
            "magicDamageDealtToChampions": magic, "trueDamageDealtToChampions": 0,
            "totalDamageTaken": taken, "damageSelfMitigated": mitigated, "totalHeal": heal,
            "timeCCingOthers": 12, "totalMinionsKilled": 30, "largestKillingSpree": 3,
            **{f"item{i}": iid for i, iid in enumerate(llenos)},
            # Ruido que la lista blanca tiene que dejar fuera:
            "perk0": 8005, "firstBloodKill": False, "wardsPlaced": 2}


def _part(pid, champ_num, team, stats):
    return {"participantId": pid, "championId": champ_num, "teamId": team, "stats": stats}


def _ident(pid, name, tag):
    return {"participantId": pid, "player": {"gameName": name, "tagLine": tag,
                                             "summonerName": name, "puuid": "no-copiar"}}


def _lcu_game(gid=777, mi_equipo_gana=False):
    """Yo (Jinx) + 4 aliados contra un equipo rival que se cura (Soraka, Aatrox).

    El rival hace casi todo su dano fisico y gana los cambios: es la partida que el resumen
    tiene que saber explicar.
    """
    gano, perdio = mi_equipo_gana, not mi_equipo_gana
    return {
        "gameId": gid, "gameCreation": 1766000000000, "gameDuration": 1140,
        "gameMode": "ARAM", "queueId": 450, "mapId": 12,
        "participants": [
            # mi equipo (100): pego mucho pero el equipo muere
            _part(1, 1, 100, _stats(gano, 6, 11, 9, 14000, 32000, phys=31000, taken=38000,
                                    mitigated=9000, items=[1, 2, 11, 12, 20])),
            _part(2, 8, 100, _stats(gano, 3, 10, 7, 11000, 17000, magic=17000, taken=30000,
                                    mitigated=7000, items=[8])),
            _part(3, 5, 100, _stats(gano, 5, 12, 4, 11500, 15000, phys=15000, taken=28000,
                                    mitigated=6000, items=[2])),
            _part(4, 6, 100, _stats(gano, 4, 9, 6, 11000, 14000, phys=14000, taken=25000,
                                    mitigated=6000, items=[1])),
            _part(5, 9, 100, _stats(gano, 2, 11, 8, 10500, 12000, magic=12000, taken=26000,
                                    mitigated=5000, items=[8])),
            # el rival (200): se cura y aguanta
            _part(6, 2, 200, _stats(perdio, 9, 4, 18, 14500, 16000, magic=16000, taken=24000,
                                    mitigated=20000, items=[7], heal=22000)),
            _part(7, 3, 200, _stats(perdio, 13, 5, 10, 16000, 27000, phys=27000, taken=42000,
                                    mitigated=31000, items=[13, 9], heal=18000)),
            _part(8, 4, 200, _stats(perdio, 11, 4, 12, 15000, 24000, phys=24000, taken=40000,
                                    mitigated=29000, items=[10, 5])),
            _part(9, 7, 200, _stats(perdio, 6, 3, 19, 13000, 11000, magic=11000, taken=36000,
                                    mitigated=33000, items=[5, 7])),
            _part(10, 10, 200, _stats(perdio, 14, 5, 9, 15500, 23000, phys=23000, taken=30000,
                                      mitigated=22000, items=[10, 9])),
        ],
        "participantIdentities": [_ident(1, "Yo", "LAN")] + [
            _ident(i, f"P{i}", "LAN") for i in range(2, 11)],
    }


def _saved_game(gid="777", from_start=True):
    """Lo que guarda games.sqlite de esa misma partida."""
    compras = []
    for at, pid, side, champ, item in [
        (30.0, "Yo#LAN", "me", "Jinx", 1037), (300.0, "Yo#LAN", "me", "Jinx", 1),
        (620.0, "Yo#LAN", "me", "Jinx", 2), (900.0, "Yo#LAN", "me", "Jinx", 11),
        (260.0, "P7#LAN", "enemy", "Aatrox", 13), (540.0, "P7#LAN", "enemy", "Aatrox", 9),
        (280.0, "P8#LAN", "enemy", "Darius", 10), (560.0, "P8#LAN", "enemy", "Darius", 5),
        (300.0, "P10#LAN", "enemy", "Sett", 10), (580.0, "P10#LAN", "enemy", "Sett", 9),
    ]:
        compras.append({"at": at, "pid": pid, "champion": champ, "side": side, "item": item})
    return {"id": gid, "queue": 450, "gameMode": "ARAM", "myChampion": "Jinx",
            "myPid": "Yo#LAN", "modeChosen": "dps", "fromStart": from_start,
            "startedAt": 1766000000, "win": False,
            "participants": [{"pid": "Yo#LAN", "champion": "Jinx", "side": "me"}],
            "purchases": compras}


# --- recorte y parseo ---

def test_el_recorte_deja_solo_lo_necesario_y_no_copia_el_puuid():
    recortada = trim_game(_lcu_game())
    assert recortada is not None
    p = recortada["participants"][0]
    assert "perk0" not in p["stats"] and "wardsPlaced" not in p["stats"]
    assert p["stats"]["kills"] == 6 and p["stats"]["item0"] == 1
    assert "puuid" not in str(recortada["participantIdentities"])
    assert recortada["participantIdentities"][0]["gameName"] == "Yo"


def test_una_partida_sin_gameid_no_se_recorta():
    assert trim_game({"participants": []}) is None
    assert trim_game("no es un dict") is None


def test_parseo_de_la_lcu(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    assert pg.game_id == "777" and pg.duration == 1140 and len(pg.lines) == 10
    yo = pg.mine("Jinx", "Yo#LAN")
    assert yo is not None and yo.champion == "Jinx" and yo.kills == 6 and yo.deaths == 11
    assert yo.items == (1, 2, 11, 12, 20)
    equipo, rival = pg.sides(yo)
    assert len(equipo) == 5 and len(rival) == 5
    assert totals(rival).kills == 53


def test_parseo_del_esquema_plano_de_match_v5(static):
    """Match-V5 no anida en `stats` ni trae participantIdentities: se lee igual."""
    plano = {"gameId": 9, "gameDuration": 900, "gameMode": "ARAM", "queueId": 450,
             "participants": [{"participantId": 1, "championName": "Jinx", "teamId": 100,
                               "riotIdGameName": "Yo", "riotIdTagline": "LAN",
                               **_stats(True, 7, 2, 5, 12000, 20000, phys=20000, items=[1])}]}
    recortada = trim_game(plano)
    assert recortada is not None
    pg = parse_game(recortada, static)
    assert pg is not None
    yo = pg.mine("Jinx", "Yo#LAN")
    assert yo is not None and yo.kills == 7 and yo.items == (1,)


def test_una_partida_sin_datos_utiles_no_se_guarda(static):
    vacia = {"gameId": 5, "participants": [_part(1, 1, 100, _stats(False, 0, 0, 0, 0, 0))]}
    assert parse_game(trim_game(vacia) or {}, static) is None


def test_el_marcador_sobrevive_al_viaje_por_json(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    vuelta = PostGame.from_json("777", pg.to_json())
    assert vuelta is not None and vuelta.lines == pg.lines


# --- el analisis ---

def test_el_resumen_explica_la_derrota(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    out = analyze(static, _saved_game(), pg)
    assert out["supported"] is True and out["win"] is False
    assert out["duration"] == "19:00"
    assert "Se perdió" in out["headline"]
    claves = {f["key"] for f in out["factors"]}
    # Los cambios y el oro los perdieron de calle: tienen que estar y tienen que ir en contra.
    assert {"kills", "gold", "damage"} <= claves
    kills = next(f for f in out["factors"] if f["key"] == "kills")
    assert kills["side"] == "contra" and "53" in kills["detail"]
    # Jinx es la unica tiradora de la partida: sin otros dos de su tipo no hay comparacion justa
    # de su parte del dano, y entonces no se dice nada en vez de compararla con un tanque.
    assert "your_damage" not in claves
    assert out["caveat"]


def test_tu_parte_del_dano_solo_se_compara_entre_iguales(static):
    """Con tres magos en la partida sí hay comparación, y ahí el factor aparece."""
    crudo = _lcu_game()
    # Lux (8) y Brand (9) ya estan en mi equipo; pongo un tercer mago enfrente en vez de Malphite
    crudo["participants"][8]["championId"] = 9
    pg = parse_game(trim_game(crudo) or {}, static)
    assert pg is not None
    # Yo paso a ser Lux: tres magos en la partida (Lux, Brand, Brand)
    mia = {**_saved_game(), "myChampion": "Lux", "myPid": "P2#LAN"}
    out = analyze(static, mia, pg)
    factor = next((f for f in out["factors"] if f["key"] == "your_damage"), None)
    assert factor is not None and "de tipo mago ap" in factor["detail"]


def test_el_titular_no_dice_que_se_gano_por_tus_muertes(static):
    """"Se ganó sobre todo por tus muertes" decía justo lo contrario de lo que mide el factor
    cuando moriste MENOS que tu equipo. Cada factor lleva su frase para el titular."""
    from app.engine.postmortem import _your_deaths
    from app.postgame import Line

    def linea(muertes, team=100):
        return Line(champion="Jinx", team=team, win=True, deaths=muertes)

    yo = linea(2)
    pocas = _your_deaths(yo, [yo, linea(9), linea(10), linea(8), linea(9)])
    assert pocas is not None and pocas.impact > 0 and pocas.phrase == "lo poco que moriste"
    yo2 = linea(14)
    muchas = _your_deaths(yo2, [yo2, linea(3), linea(2), linea(4), linea(3)])
    assert muchas is not None and muchas.impact < 0 and muchas.phrase == "tus muertes"


def test_el_oro_solo_se_compara_entre_iguales(static):
    """Un tanque no tiene con quién compararse en daño por oro, y entonces no se dice nada.

    Se intentó dos veces y las dos salieron mal: contra los diez, un Sion que hizo su trabajo
    "rendía un 46 % menos"; midiéndole el daño bloqueado, pasaba a "un 278 % más" porque se
    comparaba contra luchadores, que no compran resistencias.
    """
    from app.engine.postmortem import _your_gold_use
    from app.postgame import Line

    def linea(champ, dmg, mit=0, oro=10000):
        return Line(champion=champ, team=100, win=True, damage=dmg, mitigated=mit, gold_spent=oro)

    tanque = linea("Malphite", 10000, 60000)
    todos = [tanque, linea("Sett", 12000, 20000), linea("Aatrox", 11000, 18000),
             linea("Jinx", 40000), linea("Caitlyn", 38000), linea("Lux", 36000)]
    assert _your_gold_use(static, tanque, todos) is None

    # Jinx contra las otras dos tiradoras: ahí sí hay comparación, y rindió más
    jinx = todos[3]
    g = _your_gold_use(static, jinx, [*todos, linea("Caitlyn", 20000)])
    assert g is not None and "daño a campeones" in g.detail and "tirador" in g.detail
    assert g.impact > 0


def test_el_resumen_de_huecos_no_es_una_lista_infinita(static):
    """Siete huecos en una frase no los lee nadie; la lista entera va en `build.gaps`."""
    from app.engine.postmortem import _gaps
    nuestros = [f"hueco {i}" for i in range(4)]
    suyos = [f"suyo {i}" for i in range(3)]
    f = _gaps(nuestros, suyos)
    assert f is not None
    assert "y 2 más" in f.detail and "y 1 más" in f.detail
    assert f.detail.count("·") == 2  # dos por lado, no siete
    assert "4 contra 3" in f.detail


def test_el_motor_senala_el_hueco_de_anticuracion(static):
    """Soraka y Aatrox se curan (heavy_healing en el fixture) y mi build no lo cubre."""
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    out = analyze(static, _saved_game(), pg)
    assert any("anticuración" in g for g in out["build"]["gaps"])
    huecos = next(f for f in out["factors"] if f["key"] == "gaps")
    assert huecos["side"] == "contra" and "anticuración" in huecos["detail"]


def test_la_revision_juzga_los_items_finales_incluidas_las_botas(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    out = analyze(static, _saved_game(), pg)
    revisados = {r["name"] for r in out["build"]["items"]}
    assert "Berserker's Greaves" in revisados   # las botas tambien se juzgan
    assert "Kraken Slayer" in revisados
    assert all(r["pool"] > 0 for r in out["build"]["items"])


def test_el_ritmo_solo_se_mide_si_el_historico_empezo_con_la_partida(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    con = analyze(static, _saved_game(from_start=True), pg)
    sin = analyze(static, _saved_game(from_start=False), pg)
    assert any(f["key"] == "pace" for f in con["factors"])
    assert not any(f["key"] == "pace" for f in sin["factors"])


def test_la_tabla_pone_tu_equipo_primero_y_a_ti_arriba(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    jugadores = analyze(static, _saved_game(), pg)["players"]
    assert len(jugadores) == 10
    assert jugadores[0]["isMe"] is True and jugadores[0]["championName"] == "Jinx"
    assert [p["side"] for p in jugadores[:5]] == ["ally"] * 5
    assert [p["side"] for p in jugadores[5:]] == ["enemy"] * 5


def test_un_item_que_el_motor_no_ficha_se_nombra_y_calla_lo_que_no_puede_saber(static):
    """Los ítems de 6 cifras (Ultrahidra y compañía) salen en la tienda de Mayhem pero no están en
    el pool del motor. Sin sus stats no se puede decir "terminaste sin resistencias"."""
    from app.static_data import ItemRef
    static.refs[226668] = ItemRef(id=226668, name="Ultrahidra", name_en="Ultra Hydra", gold=6000,
                                  image="", is_final=True)
    crudo = _lcu_game()
    # Mi fila cambia el Kraken por el item de modo
    crudo["participants"][0]["stats"]["item0"] = 226668
    pg = parse_game(trim_game(crudo) or {}, static)
    assert pg is not None
    out = analyze(static, _saved_game(), pg)
    assert out["build"]["unknown"] == ["Ultrahidra"]
    # El rival hace 66 % de daño físico: sin saber qué da la Ultrahidra, el factor se calla
    assert not any(f["key"] == "resists" for f in out["factors"])
    calidad = next(f for f in out["factors"] if f["key"] == "build_quality")
    assert "el motor no tiene fichado" in calidad["detail"]
    # Y el ítem igual se ve en el marcador, con su nombre
    yo = next(p for p in out["players"] if p["isMe"])
    assert "Ultrahidra" in [i["name"] for i in yo["items"]]


def test_una_pieza_suelta_al_terminar_no_es_un_punto_ciego(static):
    """Un componente sin combinar (una Daga, un Pico) no apaga nada: el motor lo ignora igual que
    en la vista en vivo. Antes entraba como "ítem que el motor no ficha" y, de paso, silenciaba
    el factor de resistencias en casi toda build real."""
    crudo = _lcu_game()
    crudo["participants"][0]["stats"]["item5"] = 1037      # Pico: componente, no final
    pg = parse_game(trim_game(crudo) or {}, static)
    assert pg is not None
    out = analyze(static, _saved_game(), pg)
    assert out["build"]["unknown"] == []
    assert any(f["key"] == "resists" for f in out["factors"])
    # Y la pieza igual se ve en el marcador, marcada como componente
    yo = next(p for p in out["players"] if p["isMe"])
    assert ("Pico", True) in [(i["name"], i["isComponent"]) for i in yo["items"]]


def test_la_concordancia_del_veredicto_de_build():
    """"1 no es", no "1 no son": la frase la lee una persona."""
    from app.engine.postmortem import _build_quality

    def rev(*veredictos):
        return [{"verdict": v, "name": f"Ítem {i}"} for i, v in enumerate(veredictos)]

    uno = _build_quality(rev("mejorable", "ok", "ok", "buena"))
    assert uno is not None and "1 no es el que el motor habría comprado" in uno.detail
    dos = _build_quality(rev("mejorable", "mejorable", "ok", "buena"))
    assert dos is not None and "2 no son los que el motor habría comprado" in dos.detail
    # Y los que el motor no ficha se dicen aparte, en vez de bajar el total en silencio
    con_fuera = _build_quality(rev("mejorable", "ok", "ok"), sin_juzgar=1)
    assert con_fuera is not None and "hay otro que el motor no tiene fichado" in con_fuera.detail


def test_una_victoria_se_explica_al_reves(static):
    pg = parse_game(trim_game(_lcu_game(mi_equipo_gana=True)) or {}, static)
    assert pg is not None
    out = analyze(static, {**_saved_game(), "win": True}, pg)
    assert out["win"] is True and "Se ganó" in out["headline"]


def test_sin_poder_identificarte_la_partida_no_se_analiza(static):
    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    out = analyze(static, {**_saved_game(), "myChampion": "Malphite", "myPid": "Otro#LAN"}, pg)
    # Malphite esta en el rival, pero el pid no calza: no se inventa una fila
    assert out["supported"] is True  # calza por campeon unico
    out2 = analyze(static, {**_saved_game(), "myChampion": None, "myPid": None}, pg)
    assert out2["supported"] is False and "cuál de los diez" in out2["reason"]


# --- lo que se guarda ---

def test_el_historial_marca_que_partidas_se_pueden_analizar(static, tmp_path):
    h = History(tmp_path / "games.sqlite")
    tl = Timeline()
    from app.engine.match import Match, Player
    tl.observe(Match(phase="in_game", game_mode="ARAM", game_time=30.0,
                     me=Player("Jinx", (1,), "Yo#LAN")))
    h.save(GameKey(id="777", queue=450, game_mode="ARAM", my_champion="Jinx", my_pid="Yo#LAN"),
           tl, [("Yo#LAN", "Jinx", "me")])
    h.save(GameKey(id="778", queue=450, game_mode="ARAM", my_champion="Lux", my_pid="Yo#LAN"),
           tl, [("Yo#LAN", "Lux", "me")])

    assert {g["id"]: g["analyzed"] for g in h.games()} == {"777": False, "778": False}
    assert set(h.pending_postgame(["777", "778", "999"])) == {"777", "778"}

    pg = parse_game(trim_game(_lcu_game()) or {}, static)
    assert pg is not None
    h.save_postgame("777", pg)
    assert {g["id"]: g["analyzed"] for g in h.games()} == {"777": True, "778": False}
    assert h.pending_postgame(["777", "778"]) == ["778"]
    guardado = h.postgame("777")
    assert guardado is not None and len(guardado.lines) == 10
    assert h.postgame("778") is None
    h.close()
