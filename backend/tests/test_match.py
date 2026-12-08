import asyncio

import httpx

from app.engine.match import match_from_raw
from app.live.sources import DemoSource, DirectSource, RawSnapshot


def test_demo_snapshot_parses(static):
    m = match_from_raw(asyncio.run(DemoSource().fetch()), static)
    assert m.phase == "in_game" and m.is_aram
    assert m.me is not None and m.me.key == "Sett"
    assert len(m.allies) == 4 and len(m.enemies) == 5


def test_champ_select_parses(static):
    raw = RawSnapshot(lcu_phase="ChampSelect", lcu_queue_id=450, lcu_game_mode="ARAM", champ_select={
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": 10}, {"cellId": 1, "championId": 8}],
        "benchChampions": [{"championId": 1}],
    })
    m = match_from_raw(raw, static)
    assert m.phase == "champ_select"
    assert m.me is not None and m.me.key == "Sett"
    assert [p.key for p in m.allies] == ["Lux"] and m.bench == ["Jinx"]


def test_lcu_recibe_host_127_y_credenciales(tmp_path):
    """La LCU devuelve 403 si el Host no es 127.0.0.1:<puerto>, aunque la clave sea correcta."""
    lockfile = tmp_path / "lockfile"
    lockfile.write_text("LeagueClient:31636:61501:A9vffZCJftODcDYS3_S8oQ:https", encoding="utf-8")
    vistos = []

    def handler(request: httpx.Request) -> httpx.Response:
        vistos.append((str(request.url), request.headers.get("host"), request.headers.get("authorization")))
        if "gameflow-phase" in str(request.url):
            return httpx.Response(200, json="ChampSelect")
        if "champ-select" in str(request.url):
            return httpx.Response(200, json={"localPlayerCellId": 0, "myTeam": []})
        if "playerlist" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, json={})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            src = DirectSource("host.docker.internal", str(lockfile), client=http)
            return await src.fetch()

    snap = asyncio.run(run())
    assert snap.lcu_phase == "ChampSelect"
    lcu = [v for v in vistos if ":61501" in v[0]]
    assert lcu, "no se consultó la LCU"
    for url, host, auth in lcu:
        assert host == "127.0.0.1:61501", f"{url} fue con Host {host!r}"
        # base64("riot:A9vffZCJftODcDYS3_S8oQ")
        assert auth == "Basic cmlvdDpBOXZmZlpDSmZ0T0RjRFlTM19TOG9R"


def test_lockfile_ausente_no_rompe(tmp_path):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as http:
            src = DirectSource("host.docker.internal", str(tmp_path / "no-existe"), client=http)
            return await src.fetch()

    snap = asyncio.run(run())
    assert snap.lcu_phase is None and snap.live is None


def test_champ_select_sin_sesion_no_parece_falta_de_partida(static):
    """Si la LCU dice ChampSelect pero la sesión no llega, la fase se reporta igual."""
    raw = RawSnapshot(lcu_phase="ChampSelect", lcu_queue_id=2400, lcu_game_mode="KIWI", champ_select=None)
    m = match_from_raw(raw, static)
    assert m.phase == "champ_select" and m.me is None
    assert m.is_aram and m.is_mayhem
