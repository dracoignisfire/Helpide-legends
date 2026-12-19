"""El reloj de la partida: un ítem que se potencia no vale lo mismo pronto que tarde. Sin red.

Lo que se afirma aquí es que el motor cuenta las cargas que al ítem le va a DAR TIEMPO a juntar,
no las que tendría al final de una partida infinita, y que por eso lo manda a comprar pronto.
"""
from __future__ import annotations

from app.engine.match import Player
from app.engine.profiles import archetype_of, team_profile
from app.engine.recommender import recommend, situation
from app.engine.scoring import GAME_MINUTES, Context, assemble, candidates, score_item, weights_for
from app.static_data import Item


def _ctx(static, minute=None, mode="tank", game_minutes=GAME_MINUTES, champ="Sett"):
    c = static.champions[champ]
    arche = archetype_of(c, static)
    return Context(static=static, me=c, archetype=arche, mode=mode,
                   enemy=team_profile([Player("Caitlyn"), Player("Zed")], static),
                   ally=team_profile([], static),
                   weights=weights_for(arche, mode, 0.9),
                   minute=minute, game_minutes=game_minutes)


def _con_cargas(static, iid=960, **ramp):
    """Un ítem gemelo del Corazón de Acero: vida base y vida que se acumula con el tiempo."""
    minutes = ramp.pop("minutes", 10.0)
    static.items[iid] = Item(id=iid, name="Corazón de prueba", name_en="Test Heart", gold=3000,
                             tags=[], stats={"hp": 400}, effects=set(), is_boots=False, image="",
                             ramp=ramp or {"hp": 600}, ramp_minutes=minutes)
    return static.items[iid]


# --- cuánto alcanza a cargar ---

def test_fuera_de_partida_cuenta_la_partida_entera(static):
    it = _con_cargas(static)
    assert _ctx(static, minute=None).ramp_share(it) == 1.0


def test_al_principio_le_da_tiempo_a_todo_y_al_final_a_nada(static):
    it = _con_cargas(static, hp=600, minutes=10)
    assert _ctx(static, minute=0).ramp_share(it) == 1.0
    assert _ctx(static, minute=15).ramp_share(it) == 0.5      # quedan 5 de los 10 que necesita
    assert _ctx(static, minute=20).ramp_share(it) == 0.0      # ya no queda partida
    assert _ctx(static, minute=99).ramp_share(it) == 0.0      # ni en una que se alargó


def test_un_item_normal_no_tiene_cargas(static):
    assert _ctx(static, minute=5).ramp_share(static.items[7]) == 0.0  # Force of Nature


def test_las_stats_que_se_puntuan_incluyen_lo_que_va_a_cargar(static):
    it = _con_cargas(static, hp=600, minutes=10)
    pronto = _ctx(static, minute=0).stats_of(it)
    tarde = _ctx(static, minute=18).stats_of(it)
    assert pronto["hp"] == 1000            # 400 de base + las 600 que carga
    assert tarde["hp"] == 400 + 600 * 0.2  # a los 18 min solo le quedan 2 de los 10
    # Las stats del ítem no se tocan: lo que cambia es con qué se le puntúa
    assert it.stats["hp"] == 400


# --- y qué hace el motor con eso ---

def test_vale_mas_pronto_que_tarde(static):
    it = _con_cargas(static, hp=600, minutes=10)
    pronto = score_item(it, _ctx(static, minute=2))
    tarde = score_item(it, _ctx(static, minute=18))
    assert pronto.score > tarde.score
    assert pronto.survival > tarde.survival


def test_lo_dice_con_el_numero_y_los_minutos_que_quedan(static):
    """La nota va en su propio campo: compitiendo con las razones de daño no salía casi nunca,
    y es el único sitio donde se puede leer el consejo de cuándo comprarlo."""
    it = _con_cargas(static, hp=600, minutes=10)
    pronto = score_item(it, _ctx(static, minute=2))
    assert "Cómpralo pronto" in pronto.timing and "+600 de vida" in pronto.timing
    assert "quedan ~18 min" in pronto.timing
    tarde = score_item(it, _ctx(static, minute=18))
    assert "ya quedan ~2 min" in tarde.timing and "poco de sus cargas" in tarde.timing
    # Un ítem sin cargas no dice nada del reloj
    assert score_item(static.items[7], _ctx(static, minute=2)).timing == ""


def test_pasado_el_punto_el_orden_vuelve_a_mandarlo_el_score(static):
    """Adelantar un ítem de cargas en el minuto 18 ya no gana nada: no quedan minutos que cargar."""
    _con_cargas(static, hp=600, minutes=10)
    pronto = _ctx(static, minute=1)
    tarde = _ctx(static, minute=18)
    primero_pronto = assemble(pronto, candidates(pronto), [])[0].item.id
    orden_tarde = [p.item.id for p in assemble(tarde, candidates(tarde), [])]
    assert primero_pronto == 960
    assert orden_tarde[0] != 960 or orden_tarde == sorted(
        orden_tarde, key=lambda i: -score_item(static.items[i], tarde).score)


def test_un_item_que_se_potencia_se_compra_antes(static):
    """Es la petición concreta: cuanto antes lo tenga, más cargas acumula."""
    _con_cargas(static, hp=600, minutes=10)
    ctx = _ctx(static, minute=1)
    orden = [p.item.id for p in assemble(ctx, candidates(ctx), [])]
    assert 960 in orden and orden[0] == 960


def test_la_duracion_de_la_partida_la_pone_la_base_de_datos(static):
    """El motor no se inventa cuánto dura un ARAM: sale de las partidas que bajó el crawler."""
    it = _con_cargas(static, hp=600, minutes=10)
    corta = _ctx(static, minute=10, game_minutes=14)   # quedan 4
    larga = _ctx(static, minute=10, game_minutes=30)   # quedan 20
    assert corta.ramp_share(it) == 0.4 and larga.ramp_share(it) == 1.0


class _PriorsCortos:
    """Una base cuyas partidas duran 12 minutos."""

    def for_champion(self, _version, _champion, _enemy_conditions):
        return None

    def game_minutes(self, map_key="aram"):
        return 12.0 if map_key == "aram" else 30.0


def test_la_situacion_toma_la_duracion_de_los_priors(static):
    s = situation(static, Player("Sett"), [], [Player("Zed")], "tank", _PriorsCortos(), minute=6.0)
    assert s.game_minutes == 12.0
    assert s.context().remaining == 6.0


def test_el_reloj_llega_al_estado_que_recibe_la_UI(static):
    """El camino de verdad es build_state(match), no recommend(): es el JSON que viaja por el
    WebSocket. Probando solo recommend() no se veria si el reloj se pierde en el medio."""
    from app.engine.match import Match
    from app.engine.recommender import build_state

    en_partida = Match(phase="in_game", game_mode="ARAM", queue_id=450, map_id=12,
                       game_time=7.5 * 60, me=Player("Sett"), enemies=[Player("Zed")])
    rec = build_state(en_partida, static, "tank")["recommendation"]
    assert rec["minute"] == 7.5 and rec["remainingMinutes"] == 12

    # En seleccion de campeon no hay reloj y se asume la partida entera por delante
    seleccion = Match(phase="champ_select", game_mode="ARAM", me=Player("Sett"))
    rec2 = build_state(seleccion, static, "tank")["recommendation"]
    assert rec2["minute"] is None and rec2["remainingMinutes"] == round(GAME_MINUTES)

    # Y un reloj en cero (la partida acaba de arrancar) no se confunde con "sin reloj"
    arranque = Match(phase="in_game", game_mode="ARAM", game_time=0.0, me=Player("Sett"))
    assert build_state(arranque, static, "tank")["recommendation"]["minute"] is None


def test_el_estado_dice_con_que_reloj_puntuo(static):
    _con_cargas(static, hp=600, minutes=10)
    rec = recommend(static, Player("Sett"), [], [Player("Zed")], "tank", None, minute=7.0)
    assert rec["minute"] == 7.0 and rec["remainingMinutes"] == 13
    assert rec["gameMinutes"] == GAME_MINUTES
    fuera = recommend(static, Player("Sett"), [], [Player("Zed")], "tank", None)
    assert fuera["minute"] is None and fuera["remainingMinutes"] == round(GAME_MINUTES)
