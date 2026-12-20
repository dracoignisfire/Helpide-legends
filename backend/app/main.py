"""API local: estado en vivo por WebSocket + endpoints de control. Uso personal, solo lectura."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import llm
from .config import settings
from .engine.augments import Offered, load_catalog, tag_vocabulary
from .engine.match import Match, Player
from .engine.postmortem import analyze, unsupported
from .engine.recommender import evaluate, evaluate_parts, recipe_out, ref_out, situation
from .engine.scoring import MODES, normalize_mode
from .engine.summoners import pid_of, players_of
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


app = FastAPI(title="Helpide Legends", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def hub() -> Hub:
    return app.state.hub


class ModeIn(BaseModel):
    mode: str


class ManualIn(BaseModel):
    me: str
    allies: list[str] = Field(default_factory=list, max_length=4)
    enemies: list[str] = Field(default_factory=list, max_length=5)
    mayhem: bool = False  # para probar el panel de aumentos sin estar en una partida KIWI


class EvaluateIn(BaseModel):
    item: str = Field(min_length=1, max_length=80)
    # Opcional: "¿y si fuera a aguantar?" sin cambiar el objetivo de la partida.
    mode: str | None = None


class AugmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=20)


class AugmentsIn(BaseModel):
    offered: list[AugmentIn] = Field(default_factory=list, max_length=3)


class SpellIn(BaseModel):
    """Un hechizo de invocador que el jugador acaba de VER lanzar."""

    pid: str = Field(min_length=1, max_length=120)
    spell: str = Field(min_length=1, max_length=60)
    # Segundos que pasaron desde que lo vio hasta que lo marcó: nadie pulsa en el mismo instante.
    ago: float = Field(default=0.0, ge=0, le=900)


class InsightIn(BaseModel):
    pid: str = Field(min_length=1, max_length=120)
    on: bool = True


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
    modo = normalize_mode(body.mode)
    if modo is None:
        raise HTTPException(422, f"Objetivo desconocido: «{body.mode}». Son: {', '.join(MODES)}")
    await hub().set_mode(modo)
    return hub().state


@app.get("/api/champions")
async def champions() -> list[dict[str, str]]:
    return sorted(({"key": c.key, "name": c.name, "image": c.image} for c in hub().static.champions.values()),
                  key=lambda c: c["name"])


@app.get("/api/items")
async def items() -> list[dict[str, Any]]:
    """Lo buscable en "¿me conviene este ítem?": el pool del motor + los componentes.

    Los componentes van porque son una compra real: muchas veces no se junta el oro del ítem
    final y la pregunta es si conviene la pieza (el Orbe del Olvido, no el Morellonomicón).
    """
    static = hub().static
    pool = [{"id": i.id, "name": i.name, "nameEn": i.name_en, "gold": i.gold,
             "image": i.image, "isBoots": i.is_boots, "isComponent": False}
            for i in static.items.values()]
    partes = [{"id": r.id, "name": r.name, "nameEn": r.name_en, "gold": r.gold,
               "image": r.image, "isBoots": False, "isComponent": True}
              for r in static.parts() if not r.is_consumable]
    return sorted(pool + partes, key=lambda i: str(i["name"]))


@app.post("/api/evaluate")
async def evaluate_purchase(body: EvaluateIn) -> dict[str, Any]:
    """Juzga un ítem ANTES de comprarlo, con el mismo motor que arma la build recomendada."""
    h = hub()
    static, match = h.static, h.match
    if match.me is None or match.me.key not in static.champions:
        raise HTTPException(409, "Todavía no sé tu campeón: entra a una partida o usa el modo manual")
    iid = static.ref_id(body.item)
    if iid is None:
        # Nombre parcial ("rabadon", "olvido"): si hay uno solo se evalúa, si hay varios se preguntan.
        # El pool va primero: quien escribe "morello" quiere el ítem final, no una de sus piezas.
        encontrados = static.search_items(body.item) + static.search_refs(body.item)
        if not encontrados:
            raise HTTPException(404, f"No conozco ningún ítem llamado «{body.item}»")
        if len(encontrados) > 1:
            return {"kind": "choices", "query": body.item,
                    "options": [out for i in encontrados[:8] if (out := ref_out(static, i)) is not None]}
        iid = encontrados[0]
    if body.mode and normalize_mode(body.mode) is None:
        raise HTTPException(422, f"Objetivo desconocido: «{body.mode}». Son: {', '.join(MODES)}")
    # El mismo reloj que la build: `Situation` es lo que las mantiene de acuerdo, y un item que
    # se potencia vale distinto segun lo que quede de partida.
    minuto = match.game_time / 60.0 if match.phase == "in_game" and match.game_time > 0 else None
    s = situation(static, match.me, match.allies, match.enemies, body.mode or h.mode, h.priors,
                  minuto)
    if iid not in static.items:
        ref = static.refs.get(iid)
        if ref is None:
            raise HTTPException(404, f"No conozco ningún ítem llamado «{body.item}»")
        if ref.is_consumable:
            # Una poción no se puntúa contra ítems de 3000 de oro: no es una compra de build.
            return {"kind": "component", "item": ref_out(static, iid), "verdict": None,
                    "label": "Es un consumible: no cuenta como ítem de la build.",
                    "reasons": [], "buildsInto": [], "more": 0, "recipe": []}
        return {"kind": "component", **evaluate_parts(s, ref), "knownEnemies": len(match.enemies)}
    return {"kind": "item", **evaluate(s, static.items[iid]),
            "recipe": recipe_out(static, iid), "knownEnemies": len(match.enemies)}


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


def _spell_key(pid: str, spell: str) -> str:
    """Comprueba que ese jugador existe y lleva ese hechizo, y devuelve su clave.

    Es lo que impide que la UI (o un curl) invente una fila: el tablero solo puede hablar de los
    hechizos que el cliente publicó.
    """
    h = hub()
    sp = h.static.spell_of(spell)
    if sp is None:
        raise HTTPException(404, f"No conozco ningún hechizo llamado «{spell}»")
    for side, p in players_of(h.match):
        if pid_of(side, p) == pid:
            if sp.key not in p.spells:
                raise HTTPException(404, f"Ese jugador no lleva {sp.name}")
            return sp.key
    raise HTTPException(404, f"No hay ningún jugador «{pid}» en la partida")


@app.post("/api/summoners/cast")
async def spell_cast(body: SpellIn) -> dict[str, Any]:
    """Arranca el reloj de un hechizo: lo viste lanzarse hace `ago` segundos.

    Ninguna API dice cuándo lanza nadie sus hechizos, ni los tuyos: esto es lo que el jugador
    vio, anotado a mano, igual que los aumentos de Mayhem.
    """
    h = hub()
    if h.match.phase != "in_game":
        raise HTTPException(409, "El reloj de invocadores solo corre dentro de una partida")
    key = _spell_key(body.pid, body.spell)
    await h.set_spell(body.pid, key, h.match.game_time - body.ago)
    return h.state


@app.post("/api/summoners/ready")
async def spell_ready(body: SpellIn) -> dict[str, Any]:
    """Borra el reloj: estaba mal marcado, o el hechizo ya volvió."""
    h = hub()
    await h.set_spell(body.pid, _spell_key(body.pid, body.spell), None)
    return h.state


@app.post("/api/summoners/insight")
async def spell_insight(body: InsightIn) -> dict[str, Any]:
    """Marca que ese jugador lleva Perspicacia Cósmica (no se puede ver: se deduce)."""
    h = hub()
    if not any(pid_of(side, p) == body.pid for side, p in players_of(h.match)):
        raise HTTPException(404, f"No hay ningún jugador «{body.pid}» en la partida")
    await h.set_insight(body.pid, body.on)
    return h.state


@app.delete("/api/summoners")
async def spells_clear() -> dict[str, Any]:
    await hub().clear_spells()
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


@app.get("/api/games/{game_id}/analysis")
async def game_analysis(game_id: str) -> dict[str, Any]:
    """Por que se gano o se perdio esa partida.

    Devuelve 200 con `supported: false` cuando la partida no se puede analizar (se jugo antes de
    que la app guardara el marcador final, o el cliente ya no la tiene en su historial): es una
    etiqueta para la UI, no un error.
    """
    history: History = app.state.history
    data = history.game(game_id)
    if data is None:
        raise HTTPException(404, f"No tengo guardada la partida {game_id}")
    pg = history.postgame(game_id)
    if pg is None:
        # Un id sintetico (no numerico) nunca se va a poder cruzar con el cliente: la app arranco
        # con la partida empezada y no llego a leer el gameId. Conviene decir cual de los dos es.
        motivo = ("No tengo el marcador final de esta partida: se jugó antes de que la app lo "
                  "guardara, o el cliente de League ya no la tiene en su historial reciente."
                  if game_id.isdigit() else
                  "Esta partida se guardó sin el identificador del cliente (la app arrancó con la "
                  "partida ya empezada), así que no puedo cruzarla con el marcador final.")
        return {**unsupported(motivo), "gameId": game_id, "startedAt": data.get("startedAt"),
                "myChampion": data.get("myChampion"), "win": data.get("win")}
    return analyze(hub().static, data, pg, app.state.priors)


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
            # Se guarda el id ya traducido: una pestaña vieja manda "damage" y el estado tiene
            # que salir con "dps", o la UI nueva no sabria que boton pintar activo.
            modo = normalize_mode(str(msg.get("mode") or "")) if isinstance(msg, dict) else None
            if isinstance(msg, dict) and msg.get("type") == "mode" and modo is not None:
                await h.set_mode(modo)
    except WebSocketDisconnect:
        pass
    except Exception:  # noqa: BLE001
        log.debug("WebSocket cerrado", exc_info=True)
    finally:
        h.clients.discard(websocket)
