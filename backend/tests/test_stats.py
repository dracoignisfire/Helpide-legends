"""Fase 2 sin red: base sintética en memoria, limitador y priors."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.engine.match import Player
from app.engine.profiles import enemy_conditions, team_profile
from app.engine.recommender import recommend
from app.stats.aggregate import aggregate
from app.stats.db import connect, counts, next_puuids, parse_match, patch_key, save_match
from app.stats.priors import SqlitePriors, bayesian_winrate
from app.stats.riot import RateLimiter, RiotClient


def _raw_match(match_id, order_champs, chaos_champs, order_items, chaos_items, order_wins=True):
    def part(i, champ, team, items, win):
        row = {"puuid": f"p{match_id}-{i}", "championName": champ, "teamId": team, "win": win}
        for slot in range(7):
            row[f"item{slot}"] = items[slot] if slot < len(items) else 0
        return row

    parts = [part(i, c, 100, order_items, order_wins) for i, c in enumerate(order_champs)]
    parts += [part(5 + i, c, 200, chaos_items, not order_wins) for i, c in enumerate(chaos_champs)]
    return {"metadata": {"matchId": match_id},
            "info": {"queueId": 450, "gameVersion": "16.23.586.1234", "gameDuration": 1200,
                     "gameCreation": 1_700_000_000_000, "participants": parts}}


def test_patch_key():
    assert patch_key("16.23.586.1234") == "16.23"
    assert patch_key("") == "0.0"


def test_parse_match_se_queda_con_aram_y_grieta():
    """Las dos colas que la app entiende. Lo demas (Arena, URF, modos raros) se descarta: sus
    builds no se parecen a nada y ensuciarian los priors."""
    raw = _raw_match("LA1_1", ["Jinx"] * 5, ["Soraka"] * 5, [1, 2], [3])
    for cola in (450, 2400, 420, 400, 440, 430):   # ARAM, Mayhem, clasificatorias y normales
        raw["info"]["queueId"] = cola
        assert parse_match(raw) is not None, cola
    for cola in (1700, 1900, 0):                   # Arena, URF, personalizada
        raw["info"]["queueId"] = cola
        assert parse_match(raw) is None, cola
    raw["info"]["queueId"] = 450
    raw["info"]["participants"] = raw["info"]["participants"][:9]
    assert parse_match(raw) is None


def test_parse_match_guarda_items_y_puuids(static):
    conn = connect(":memory:")
    m = parse_match(_raw_match("LA1_1", ["Jinx"] * 5, ["Soraka"] * 5, [1, 2, 0], [3]))
    assert m is not None
    save_match(conn, m)
    c = counts(conn)
    assert c["matches"] == 1 and c["participants"] == 10
    assert len(next_puuids(conn, limit=20)) == 10  # todos entran a la frontera del BFS
    row = conn.execute("SELECT items FROM participant WHERE team = 100 LIMIT 1").fetchone()
    assert json.loads(row["items"]) == [1, 2]  # el 0 (slot vacío) no se guarda
    conn.close()


@pytest.fixture
def db(static):
    """80 partidas: Jinx con Kraken+IE gana 60; con Thornmail pierde 20.

    La muestra pasa de 50 picks a proposito, para que se pruebe la razon condicionada.
    """
    static.version = "16.23.1"  # los priors se buscan por parche mayor.menor
    conn = connect(":memory:")
    for i in range(60):
        gana = _raw_match(f"LA1_{i}", ["Jinx", "Lux", "Lux", "Lux", "Lux"], ["Soraka"] * 5,
                          [1, 2], [8], order_wins=True)
        m = parse_match(gana)
        assert m is not None
        save_match(conn, m)
    for i in range(60, 80):
        pierde = _raw_match(f"LA1_{i}", ["Jinx", "Lux", "Lux", "Lux", "Lux"], ["Soraka"] * 5,
                            [6], [8], order_wins=False)
        m = parse_match(pierde)
        assert m is not None
        save_match(conn, m)
    aggregate(conn, static)
    yield conn
    conn.close()


def test_aggregate_cuenta_picks_y_condiciones(db, static):
    row = db.execute("SELECT matches, wins FROM champion_stat WHERE champion='Jinx' AND cond=''").fetchone()
    assert (row["matches"], row["wins"]) == (80, 60)
    # Los 5 Soraka enemigos son curación alta: la condición se registra
    cond = db.execute("SELECT matches FROM champion_stat WHERE champion='Jinx' AND cond='healing'").fetchone()
    assert cond["matches"] == 80
    kraken = db.execute("SELECT picks, wins FROM prior WHERE champion='Jinx' AND item=1 AND cond=''").fetchone()
    assert (kraken["picks"], kraken["wins"]) == (60, 60)


def test_bayesian_winrate_no_se_cree_las_muestras_chicas():
    assert bayesian_winrate(3, 3) == pytest.approx(0.565, abs=0.01)
    assert bayesian_winrate(300, 300) == pytest.approx(0.969, abs=0.01)
    assert bayesian_winrate(0, 0) == 0.5


def test_priors_dan_pool_y_razon_condicionada(db, static, tmp_path):
    path = tmp_path / "stats.sqlite"
    disk = connect(path)
    db.backup(disk)
    disk.close()

    priors = SqlitePriors(path, min_matches=80, min_pick_rate=0.1)
    assert priors.available
    cp = priors.champion("16.23", "Jinx")
    assert cp is not None and cp.matches == 80
    assert cp.items[1].pick_rate == pytest.approx(0.75)   # Kraken en 60 de 80
    assert cp.items[1].winrate > cp.items[6].winrate      # Kraken gana, Thornmail pierde
    assert cp.pool_ids(0.1) == {1, 2, 6}

    enemy = team_profile([Player("Soraka")] * 5, static)
    conds = enemy_conditions(enemy)
    assert "healing" in conds
    res = priors.for_champion("16.23.1", "Jinx", conds)
    assert res is not None and res.pool_ids == {1, 2, 6}
    assert res.weights[1] > res.weights[6]
    # Kraken tiene 60 picks: alcanza el mínimo y la razón sale condicionada al perfil enemigo
    assert "Gana" in res.reasons[1] and "mucha curación" in res.reasons[1]
    # Thornmail solo tiene 20: no alcanza, así que cae a la razón global
    assert "Lo compra el" in res.reasons[6]
    assert priors.for_champion("16.23.1", "Malphite", conds) is None


def _priors_de_disco(db, tmp_path, **kw):
    path = tmp_path / "stats.sqlite"
    disk = connect(path)
    db.backup(disk)
    disk.close()
    return SqlitePriors(path, **kw)


def test_el_nucleo_del_pool_lo_mandan_los_datos(db, static, tmp_path):
    """Con datos reales el ítem de todos los días lo elige la gente, no las reglas: Thornmail
    entra aunque la elegibilidad por arquetipo lo rechace para una tiradora."""
    priors = _priors_de_disco(db, tmp_path, min_matches=80, min_pick_rate=0.1)
    # Enemigos que no piden nada en concreto: así solo se ve el núcleo.
    rec = recommend(static, Player("Jinx"), [], [Player("Caitlyn")] * 5, "damage", priors)
    assert rec["priorsSource"] == "stats" and rec["statsPool"] is True
    assert {i["id"] for i in rec["builds"][0]["items"]} <= {1, 2, 6}
    razones = [r for i in rec["builds"][0]["items"] for r in i["reasons"]]
    assert any("Lo compra el" in r or "contra equipos" in r for r in razones)


def test_la_respuesta_al_rival_entra_aunque_nadie_la_compre(db, static, tmp_path):
    """El pick rate es popularidad, y un ítem situacional es de pick rate bajo por definición.

    Mortal Reminder no está en los datos de Jinx, pero contra cinco Sorakas es LA respuesta
    (anticuración). Antes el pool por popularidad lo borraba y la app acababa anunciando "a tu
    build le falta anticuración" sin nada debajo que lo cubriera.
    """
    priors = _priors_de_disco(db, tmp_path, min_matches=80, min_pick_rate=0.1)
    rec = recommend(static, Player("Jinx"), [], [Player("Soraka")] * 5, "damage", priors)
    assert rec["statsPool"] is True
    alcanzables = {i["id"] for i in rec["builds"][0]["items"]} | {i["id"] for i in rec["situational"]}
    assert 3 in alcanzables, "la anticuración tiene que ser alcanzable contra un equipo que se cura"
    # Y el hueco ya no se anuncia solo: o lo cubre la build, o hay con qué cubrirlo
    assert not (rec["gaps"] and not rec["situational"])


def test_sin_base_el_motor_se_queda_con_sus_reglas(static, tmp_path):
    priors = SqlitePriors(tmp_path / "no-existe.sqlite")
    assert not priors.available
    rec = recommend(static, Player("Jinx"), [], [Player("Soraka")], "damage", priors)
    assert rec["priorsSource"] == "reglas" and rec["statsPool"] is False


def test_limitador_respeta_la_ventana():
    async def run():
        limiter = RateLimiter(((2, 0.2),))
        await limiter.acquire()
        await limiter.acquire()
        loop = asyncio.get_running_loop()
        start = loop.time()
        await limiter.acquire()  # la tercera tiene que esperar a que se libere la ventana
        return loop.time() - start

    assert asyncio.run(run()) >= 0.15


def test_429_respeta_retry_after():
    intentos = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        intentos["n"] += 1
        if intentos["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"puuid": "abc"})

    async def run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as http:
            client = RiotClient("clave", "americas", limiter=RateLimiter(((20, 0.01),)), client=http)
            return await client.puuid_by_riot_id("Yo#LAN")

    assert asyncio.run(run()) == "abc"
    assert intentos["n"] == 2


def test_404_no_explota():
    async def run():
        transport = httpx.MockTransport(lambda _: httpx.Response(404))
        async with httpx.AsyncClient(transport=transport) as http:
            client = RiotClient("clave", "americas", limiter=RateLimiter(((20, 0.01),)), client=http)
            return await client.match("LA1_999")

    assert asyncio.run(run()) is None


def test_riot_id_mal_escrito_avisa():
    client = RiotClient("clave", "americas", limiter=RateLimiter(((20, 0.01),)))
    with pytest.raises(ValueError, match="Nombre#TAG"):
        asyncio.run(client.puuid_by_riot_id("SinTag"))


def test_match_ids_acota_por_fecha():
    """Sin startTime el historial llega meses atrás y se gastan peticiones en parches viejos."""
    vistos = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append(dict(request.url.params))
        return httpx.Response(200, json=["LA1_1"])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = RiotClient("clave", "americas", limiter=RateLimiter(((20, 0.01),)), client=http)
            await client.match_ids("p1", 450, start_time=1_700_000_000)
            await client.match_ids("p1", 2400)

    asyncio.run(run())
    assert vistos[0]["startTime"] == "1700000000" and vistos[0]["queue"] == "450"
    assert "startTime" not in vistos[1]  # sin fecha no se manda el parámetro


def test_los_limites_van_con_margen():
    """Riot cuenta en ventanas fijas; pedir justo al límite produce 429 evitables."""
    from app.stats.riot import PERSONAL_LIMITS, PUBLISHED_LIMITS

    assert [w for _, w in PERSONAL_LIMITS] == [w for _, w in PUBLISHED_LIMITS]  # mismas ventanas
    for (usado, _), (publicado, _) in zip(PERSONAL_LIMITS, PUBLISHED_LIMITS, strict=True):
        assert 0 < usado < publicado, f"{usado} debería estar por debajo de {publicado}"


def _con_parche(db, tmp_path, patch):
    """Copia la base sintética cambiándole el parche, para probar el cambio de parche."""
    path = tmp_path / f"stats-{patch}.sqlite"
    disk = connect(path)
    db.backup(disk)
    with disk:
        for tabla in ("match", "champion_stat", "prior"):
            disk.execute(f"UPDATE {tabla} SET patch = ?", (patch,))
    disk.close()
    return path


def test_usa_el_parche_anterior_cuando_el_nuevo_no_tiene_datos(db, static, tmp_path):
    """Al entrar un parche nuevo la base queda vacía por días: mejor el anterior que nada."""
    path = _con_parche(db, tmp_path, "16.23")
    priors = SqlitePriors(path, min_matches=80, min_pick_rate=0.1)

    assert priors.patches() == ["16.23"]
    assert priors.patch_to_use("16.23") == "16.23"
    assert priors.patch_to_use("16.24") == "16.23"   # un parche atrás: se acepta
    assert priors.patch_to_use("16.26") is None      # tres atrás: ya no
    assert priors.patch_to_use("16.22") is None      # no se usa un parche futuro

    res = priors.for_champion("16.24.1", "Jinx", set())
    assert res is not None and res.patch == "16.23"
    assert all("parche 16.23" in r for r in res.reasons.values())  # se dice de dónde salió

    actual = priors.for_champion("16.23.1", "Jinx", set())
    assert actual is not None and actual.patch == "16.23"
    assert not any("parche" in r for r in actual.reasons.values())  # si es el actual, no se aclara


def test_health_no_miente_sobre_el_parche(db, static, tmp_path):
    path = _con_parche(db, tmp_path, "16.23")
    priors = SqlitePriors(path, min_matches=80)
    assert priors.available is True            # la base tiene datos...
    assert priors.has_data_for("16.23.1") is True
    assert priors.has_data_for("16.24.1") is True   # ...y el anterior sirve
    assert priors.has_data_for("17.01.1") is False  # otra temporada: no
