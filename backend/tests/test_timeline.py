"""Histórico de compras y veredicto sobre lo comprado. Sin red."""
from __future__ import annotations

from app.engine.match import Match, Player
from app.engine.profiles import archetype_of, team_profile
from app.engine.recommender import recommend, timeline_out
from app.engine.review import review_purchases
from app.engine.scoring import Context, candidates, weights_for
from app.engine.timeline import Timeline


def _match(me_items=(), ally_items=(), enemy_items=(), t=10.0):
    return Match(phase="in_game", game_mode="ARAM", map_id=12, game_time=t,
                 me=Player("Jinx", tuple(me_items), "Yo#LAN"),
                 allies=[Player("Lux", tuple(ally_items), "Aliado#LAN")],
                 enemies=[Player("Soraka", tuple(enemy_items), "Rival#LAN")])


def test_anota_cada_compra_con_su_minuto():
    tl = Timeline()
    assert tl.observe(_match(me_items=(1037,), t=60))
    assert not tl.observe(_match(me_items=(1037,), t=75))  # nada nuevo
    assert tl.observe(_match(me_items=(1,), t=130))  # el componente se combinó en Kraken
    tiempos = [(e.at, e.item, e.side) for e in tl.events]
    assert tiempos == [(60, 1037, "me"), (130, 1, "me")]


def test_distingue_jugadores_con_el_mismo_campeon():
    """En ARAM el mismo campeón puede estar en los dos equipos: hay que indexar por pid."""
    tl = Timeline()
    m = Match(phase="in_game", game_time=60.0,
              me=Player("Jinx", (1,), "Yo#LAN"),
              enemies=[Player("Jinx", (2,), "Rival#LAN")])
    tl.observe(m)
    assert {(e.pid, e.item) for e in tl.events} == {("Yo#LAN", 1), ("Rival#LAN", 2)}


def test_partida_nueva_limpia_el_historico():
    tl = Timeline()
    tl.observe(_match(me_items=(1,), t=600))
    tl.observe(Match(phase="waiting"))  # volvió al lobby
    assert tl.events == []
    tl.observe(_match(me_items=(2,), t=30))
    assert [e.item for e in tl.events] == [2]


def test_avisa_si_arranco_a_mitad_de_partida():
    tl = Timeline()
    tl.observe(_match(me_items=(1,), t=20))
    assert tl.from_start is True
    tarde = Timeline()
    tarde.observe(_match(me_items=(1,), t=900))
    assert tarde.from_start is False  # el backend arrancó tarde: el histórico está incompleto


def test_el_historico_del_estado_omite_consumibles(static):
    tl = Timeline()
    tl.observe(_match(me_items=(1, 2003), t=60))  # Kraken + poción
    out = timeline_out(static, tl)
    assert [e["item"]["name"] for e in out["events"]] == ["Kraken Slayer"]
    assert out["events"][0]["at"] == 60 and out["events"][0]["side"] == "me"
    # Y quien lo compro, con el nombre que publica el Live Client
    assert out["events"][0]["player"] == "Yo#LAN"


def _ctx(static, mode="damage", confirmed=False):
    champ = static.champions["Jinx"]
    arche = archetype_of(champ, static)
    enemy = team_profile([Player("Soraka"), Player("Malphite")], static)
    return Context(static=static, me=champ, archetype=arche, mode=mode, enemy=enemy,
                   ally=team_profile([], static), weights=weights_for(arche, mode, 0.9),
                   mode_confirmed=confirmed)


def test_un_item_que_no_encaja_sale_como_mejorable(static):
    ctx = _ctx(static)
    thornmail = static.items[6]  # puro tanque para una tiradora: ni entra al pool elegible
    out = review_purchases(ctx, [thornmail], candidates(ctx))
    assert out[0]["verdict"] == "mejorable"
    assert "no lo ofrecería" in out[0]["label"]
    assert out[0]["alternative"] is not None
    textos = " ".join(out[0]["warnings"])
    assert "defensivo" in textos and "el objetivo sugerido es hacer daño sostenido" in textos


def test_no_le_echa_en_cara_un_objetivo_que_no_eligio(static):
    """"elegiste tanquear" cuando nadie eligio nada era el motor echandole en cara al jugador una
    decision que tomo el propio motor."""
    thornmail = static.items[6]
    sugerido = review_purchases(_ctx(static), [thornmail], candidates(_ctx(static)))
    elegido = review_purchases(_ctx(static, confirmed=True), [thornmail],
                               candidates(_ctx(static, confirmed=True)))
    assert any("el objetivo sugerido es" in w for w in sugerido[0]["warnings"])
    assert any("elegiste" in w for w in elegido[0]["warnings"])


def test_un_item_que_encaja_sale_bien(static):
    """Filo del Infinito en una tiradora: aunque contra sanadores haya algo mejor, no es mala compra."""
    ctx = _ctx(static)
    out = review_purchases(ctx, [static.items[2]], candidates(ctx))  # Infinity Edge
    assert out[0]["verdict"] == "buena", out[0]["label"]
    assert out[0]["rank"] <= 5 and out[0]["alternative"] is None
    assert not [w for w in out[0]["warnings"] if "de su oro" in w]


def test_detecta_el_efecto_repetido(static):
    ctx = _ctx(static)
    # Mortal Reminder y Thornmail traen los dos anticuración
    out = {r["name"]: r for r in review_purchases(ctx, [static.items[3], static.items[6]], candidates(ctx))}
    assert any("ya lo tenías" in w for w in out["Thornmail"]["warnings"])


def test_el_veredicto_viaja_en_el_estado(static):
    rec = recommend(static, Player("Jinx", (6,)), [], [Player("Soraka")], "damage")
    compras = {c["name"]: c for c in rec["purchases"]}
    assert "Thornmail" in compras and compras["Thornmail"]["verdict"] == "mejorable"


def test_dos_componentes_iguales_cuentan_como_dos():
    tl = Timeline()
    tl.observe(_match(me_items=(1036, 1036), t=60))
    assert [e.item for e in tl.events] == [1036, 1036]


def test_recomprar_despues_de_combinar_se_registra():
    """Compra una Espada Larga, la combina (desaparece) y compra otra: son dos compras."""
    tl = Timeline()
    tl.observe(_match(me_items=(1036,), t=60))
    tl.observe(_match(me_items=(1,), t=120))          # se combinó en Kraken
    tl.observe(_match(me_items=(1, 1036), t=200))     # compra otra Espada Larga
    assert [(int(e.at), e.item) for e in tl.events] == [(60, 1036), (120, 1), (200, 1036)]


def test_no_duplica_si_el_inventario_no_cambia():
    tl = Timeline()
    tl.observe(_match(me_items=(1, 1036), t=60))
    assert not tl.observe(_match(me_items=(1036, 1), t=61))  # mismo inventario, otro orden
    assert len(tl.events) == 2
