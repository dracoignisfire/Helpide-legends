"""API local: estado en vivo por WebSocket + endpoints de control. Uso personal, solo lectura."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import llm
from .config import settings
from .engine.augments import Offered, load_catalog, tag_vocabulary
from .engine.match import Match, Player
from .history import History
from .live.hub import Hub
from .live.sources import PushSource, RawSnapshot, make_source
from .static_data import load_static_data
from .stats.db import patch_key
from .stats.priors import SqlitePriors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aram")


@asynccontextmanager
async def lifespan(app: FastAPI):
    static = await load_static_data(settings.cache_dir, settings.locale, settings.ddragon_version)
    log.info("Parche %s: %d campeones, %d items de ARAM", static.version, len(static.champions),
             len(static.items))
    priors = SqlitePriors(settings.stats_db_path)
    app.state.priors = priors
    if priors.available:
        log.info("Priors de la fase 2 desde %s", settings.stats_db_path)
    else:
        log.info("Sin priors en %s: salen de data/core_builds.json (fase 1)", settings.stats_db_path)
    history = History(settings.history_db_path)
    app.state.history = history
    source = make_source(settings)
    app.state.hub = Hub(static, source, settings.poll_interval, priors, history)
    task = asyncio.create_task(app.state.hub.run())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await source.aclose()
        history.close()


app = FastAPI(title="ARAM Counter Builder", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def hub() -> Hub:
    return app.state.hub


class ModeIn(BaseModel):
    mode: Literal["tank", "damage"]


class ManualIn(BaseModel):
    me: str
    allies: list[str] = Field(default_factory=list, max_length=4)
    enemies: list[str] = Field(default_factory=list, max_length=5)
    mayhem: bool = False  # para probar el panel de aumentos sin estar en una partida KIWI


class AugmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=20)


class AugmentsIn(BaseModel):
    offered: list[AugmentIn] = Field(default_factory=list, max_length=3)


@app.get("/api/health")
async def health() -> dict[str, Any]:
    priors: SqlitePriors = app.state.priors
    version = hub().static.version
    return {"ok": True, "patch": version, "source": settings.live_source,
            "stats": priors.has_data_for(version), "statsPatch": priors.patch_to_use(patch_key(version))}


@app.get("/api/state")
async def get_state() -> dict[str, Any]:
    return hub().state


@app.post("/api/mode")
async def set_mode(body: ModeIn) -> dict[str, Any]:
    await hub().set_mode(body.mode)
    return hub().state


@app.get("/api/champions")
async def champions() -> list[dict[str, str]]:
    return sorted(({"key": c.key, "name": c.name, "image": c.image} for c in hub().static.champions.values()),
                  key=lambda c: c["name"])


@app.post("/api/manual")
async def manual(body: ManualIn) -> dict[str, Any]:
    static = hub().static

    def resolve(value: str) -> str:
        key = static.champion_key(value)
        if key is None:
            raise HTTPException(400, f"Campeón desconocido: {value}")
        return key

    match = Match(
        phase="manual", game_mode="KIWI" if body.mayhem else "ARAM",
        queue_id=2400 if body.mayhem else 450, map_id=12, me=Player(resolve(body.me)),
        allies=[Player(resolve(a)) for a in body.allies if a.strip()],
        enemies=[Player(resolve(e)) for e in body.enemies if e.strip()],
    )
    await hub().set_manual(match)
    return hub().state


@app.delete("/api/manual")
async def clear_manual() -> dict[str, Any]:
    await hub().set_manual(None)
    return hub().state


@app.get("/api/augments")
async def augments_meta() -> dict[str, Any]:
    """Vocabulario de etiquetas + lo que ya tengas anotado en data/mayhem_augments.json."""
    catalog = load_catalog(hub().static)
    return {"tags": tag_vocabulary(), "catalog": [{"name": n, "tags": t} for n, t in sorted(catalog.items())]}


@app.post("/api/augments")
async def set_augments(body: AugmentsIn) -> dict[str, Any]:
    await hub().set_augments([Offered(name=a.name.strip(), tags=tuple(a.tags)) for a in body.offered
                              if a.name.strip()])
    return hub().state


@app.delete("/api/augments")
async def clear_augments() -> dict[str, Any]:
    await hub().set_augments([])
    return hub().state


@app.post("/api/ingest")
async def ingest(raw: dict[str, Any]) -> dict[str, bool]:
    source = hub().source
    if not isinstance(source, PushSource):
        raise HTTPException(409, "El backend no está en LIVE_SOURCE=push")
    source.push(RawSnapshot.from_dict(raw))
    return {"ok": True}


@app.post("/api/explain")
async def explain() -> dict[str, str]:
    if not settings.ollama_url:
        raise HTTPException(400, "IA desactivada: define OLLAMA_URL y arranca con --profile llm")
    if not hub().state.get("recommendation"):
        raise HTTPException(400, "Todavía no hay build que explicar")
    try:
        return {"text": await llm.explain(hub().state)}
    except Exception as exc:
        raise HTTPException(502, f"Ollama no respondió: {exc}") from exc


@app.get("/api/games")
async def games(limit: int = 30) -> list[dict[str, Any]]:
    """Las últimas partidas guardadas (más recientes primero)."""
    history: History = app.state.history
    return history.games(max(1, min(limit, 200)))


@app.get("/api/games/{game_id}")
async def game(game_id: str) -> dict[str, Any]:
    history: History = app.state.history
    data = history.describe(game_id, hub().static)
    if data is None:
        raise HTTPException(404, f"No tengo guardada la partida {game_id}")
    return data


@app.get("/api/debug/items")
async def debug_items() -> list[dict[str, Any]]:
    return [{"id": i.id, "name": i.name_en, "gold": i.gold, "boots": i.is_boots, "stats": i.stats,
             "effects": sorted(i.effects)}
            for i in sorted(hub().static.items.values(), key=lambda i: i.name_en)]


@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    h = hub()
    await websocket.accept()
    h.clients.add(websocket)
    try:
        await websocket.send_json(h.state)
        while True:
            msg = await websocket.receive_json()
            if isinstance(msg, dict) and msg.get("type") == "mode" and msg.get("mode") in ("tank", "damage"):
                await h.set_mode(msg["mode"])
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.debug("WebSocket cerrado", exc_info=True)
    finally:
        h.clients.discard(websocket)
