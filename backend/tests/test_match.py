import asyncio

from app.engine.match import match_from_raw
from app.live.sources import DemoSource, RawSnapshot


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
