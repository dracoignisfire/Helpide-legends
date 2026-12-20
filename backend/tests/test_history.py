"""Historial de partidas en /cache/games.sqlite. Sin red."""
from __future__ import annotations

from app.engine.match import Match, Player
from app.engine.timeline import Timeline
from app.history import GameKey, History


def _timeline(items_por_tiempo):
    tl = Timeline()
    for t, items in items_por_tiempo:
        tl.observe(Match(phase="in_game", game_mode="ARAM", game_time=t,
                         me=Player("Jinx", tuple(items), "Yo#LAN"),
                         enemies=[Player("Soraka", (), "Rival#LAN")]))
    return tl


def _key(gid="1768038749", mode="damage"):
    return GameKey(id=gid, queue=450, game_mode="ARAM", my_champion="Jinx", my_pid="Yo#LAN",
                   mode_chosen=mode)


def test_guarda_y_devuelve_una_partida(tmp_path):
    h = History(tmp_path / "games.sqlite")
    tl = _timeline([(30, (1037,)), (120, (1,))])
    h.save(_key(), tl, [("Yo#LAN", "Jinx", "me"), ("Rival#LAN", "Soraka", "enemy")])

    assert [g["id"] for g in h.games()] == ["1768038749"]
    g = h.game("1768038749")
    assert g is not None
    assert g["myChampion"] == "Jinx" and g["modeChosen"] == "damage" and g["win"] is None
    assert [(p["at"], p["item"]) for p in g["purchases"]] == [(30, 1037), (120, 1)]
    assert {p["champion"] for p in g["participants"]} == {"Jinx", "Soraka"}
    h.close()


def test_guardar_dos_veces_no_duplica_compras(tmp_path):
    """Se llama en cada compra nueva: tiene que reemplazar, no acumular."""
    h = History(tmp_path / "games.sqlite")
    parts = [("Yo#LAN", "Jinx", "me")]
    h.save(_key(), _timeline([(30, (1037,))]), parts)
    h.save(_key(), _timeline([(30, (1037,)), (120, (1,))]), parts)
    g = h.game("1768038749")
    assert g is not None and len(g["purchases"]) == 2
    assert len(h.games()) == 1
    h.close()


def test_conserva_la_hora_de_inicio_entre_guardados(tmp_path):
    h = History(tmp_path / "games.sqlite")
    parts = [("Yo#LAN", "Jinx", "me")]
    h.save(_key(), _timeline([(30, (1037,))]), parts)
    primero = h.games()[0]["startedAt"]
    h.save(_key(), _timeline([(30, (1037,)), (200, (1,))]), parts)
    assert h.games()[0]["startedAt"] == primero
    h.close()


def test_completa_el_resultado_una_sola_vez(tmp_path):
    h = History(tmp_path / "games.sqlite")
    h.save(_key(), _timeline([(30, (1,))]), [("Yo#LAN", "Jinx", "me")])
    assert h.set_results({"1768038749": True}) == 1
    assert h.games()[0]["win"] is True
    # Un segundo pase no lo sobreescribe ni cuenta de nuevo
    assert h.set_results({"1768038749": False}) == 0
    assert h.games()[0]["win"] is True
    h.close()


def test_partida_desconocida_devuelve_none(tmp_path):
    h = History(tmp_path / "games.sqlite")
    assert h.game("no-existe") is None
    assert h.games() == []
    h.close()


def test_el_hub_guarda_la_partida_en_curso(static, tmp_path):
    import asyncio

    from app.live.hub import Hub
    from app.live.sources import DemoSource

    h = History(tmp_path / "games.sqlite")
    hub = Hub(static, DemoSource(), 1.0, None, h)
    m = Match(phase="in_game", game_mode="ARAM", queue_id=450, map_id=12, game_time=45.0,
              game_id="999", me=Player("Jinx", (1,), "Yo#LAN"),
              enemies=[Player("Soraka", (6,), "Rival#LAN")])
    asyncio.run(hub.update(m))
    guardada = h.game("999")
    assert guardada is not None
    assert {p["item"] for p in guardada["purchases"]} == {1, 6}
    assert guardada["myChampion"] == "Jinx"
    h.close()


def test_sin_gameid_se_sintetiza_uno(static, tmp_path):
    import asyncio

    from app.live.hub import Hub
    from app.live.sources import DemoSource

    h = History(tmp_path / "games.sqlite")
    hub = Hub(static, DemoSource(), 1.0, None, h)
    asyncio.run(hub.update(Match(phase="in_game", game_mode="ARAM", game_time=60.0,
                                 me=Player("Jinx", (1,), "Yo#LAN"))))
    guardadas = h.games()
    assert len(guardadas) == 1 and guardadas[0]["id"].startswith("t")
    h.close()


def test_describe_resuelve_nombres_y_quita_consumibles(static, tmp_path):
    h = History(tmp_path / "games.sqlite")
    # Kraken (final), Pico (componente) y una poción (consumible, se guarda pero no se muestra)
    tl = _timeline([(30, (1037,)), (60, (1037, 2003)), (120, (1,))])
    h.save(_key(), tl, [("Yo#LAN", "Jinx", "me")])

    crudo = h.game("1768038749")
    assert crudo is not None and 2003 in {p["item"] for p in crudo["purchases"]}  # en la base sí está

    vista = h.describe("1768038749", static)
    assert vista is not None
    assert [(p["itemName"], p["isComponent"]) for p in vista["purchases"]] == [
        ("Pico", True), ("Kraken Slayer", False),
    ]
    assert vista["purchases"][0]["championName"] == "Jinx"
    assert h.describe("no-existe", static) is None
    h.close()


def test_describe_trae_el_nombre_del_invocador(static, tmp_path):
    """El pid ES el riotId cuando el Live Client lo publica: son los mismos nombres que se ven en
    el marcador de la partida, asi que el historico puede decir quien compro que."""
    h = History(tmp_path / "games.sqlite")
    h.save(_key(), _timeline([(30, (1,))]),
           [("Draco Ignisfire#LAN", "Jinx", "me"), ("El Sobas#LAN", "Soraka", "enemy")])
    vista = h.describe("1768038749", static)
    assert vista is not None
    # Las compras traen el pid de quien las hizo (el del Timeline, "Yo#LAN" en este fixture)
    assert vista["purchases"][0]["playerName"] == "Yo#LAN"
    por_bando = {p["side"]: p for p in vista["participants"]}
    assert por_bando["enemy"]["playerName"] == "El Sobas#LAN"
    assert por_bando["enemy"]["championName"] == "Soraka"
    h.close()


def test_un_pid_sintetico_no_se_pinta_como_nombre(static, tmp_path):
    """Sin riotId el pid se sintetiza con el bando y el campeon ("enemy:Soraka") para no perder la
    fila. Eso no es un nombre y no se puede ensenar como si lo fuera."""
    from app.engine.timeline import player_name
    assert player_name("Draco Ignisfire#LAN") == "Draco Ignisfire#LAN"
    assert player_name("enemy:Soraka") == ""
    assert player_name("") == ""

    h = History(tmp_path / "games.sqlite")
    h.save(_key(), _timeline([(30, (1,))]), [("enemy:Soraka", "Soraka", "enemy")])
    vista = h.describe("1768038749", static)
    assert vista is not None
    assert all(p["playerName"] == "" for p in vista["participants"])
    h.close()


def test_describe_descarta_los_items_que_no_son_de_build(static, tmp_path):
    """Un id que no esta en `refs` es un abalorio o un consumible fuera de tienda (Porogalletas):
    antes se pintaba como el numero crudo."""
    h = History(tmp_path / "games.sqlite")
    h.save(_key(), _timeline([(30, (220013,)), (120, (1,))]), [("Yo#LAN", "Jinx", "me")])
    vista = h.describe("1768038749", static)
    assert vista is not None
    assert [p["itemName"] for p in vista["purchases"]] == ["Kraken Slayer"]
    h.close()
