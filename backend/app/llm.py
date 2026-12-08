"""Explicación opcional con un LLM local (Ollama). Nunca decide ítems: solo explica la build del motor."""
from __future__ import annotations

import httpx

from .config import settings


def build_prompt(state: dict) -> str:
    rec = state.get("recommendation") or {}
    me = (state.get("me") or {}).get("name", "?")
    allies = ", ".join(c["name"] for c in state.get("allies", [])) or "desconocidos"
    enemies = ", ".join(c["name"] for c in state.get("enemies", [])) or "desconocidos"
    build = (rec.get("builds") or [{}])[0]
    picks = ([build["boots"]] if build.get("boots") else []) + build.get("items", [])
    lines = "\n".join(f"- {p['name']}: {'; '.join(p['reasons']) or 'stats'}" for p in picks)
    profile = "; ".join((rec.get("enemyProfile") or {}).get("highlights", []))
    goal = "aguantar" if rec.get("mode") == "tank" else "hacer daño"
    return (
        "Eres un coach de League of Legends experto en ARAM. Responde en español, máximo 6 viñetas cortas.\n"
        f"Juego {me} ({rec.get('archetypeLabel', '')}) y quiero {goal}.\n"
        f"Aliados: {allies}. Enemigos: {enemies}. Perfil enemigo: {profile}.\n"
        "Un motor de reglas calculó esta build. NO cambies ni inventes ítems: explica por qué encaja "
        "y da 1-2 consejos para jugarla en ARAM.\n" + lines
    )


async def explain(state: dict) -> str:
    async with httpx.AsyncClient(timeout=90) as client:
        resp = await client.post(
            f"{settings.ollama_url.rstrip('/')}/api/generate",
            json={"model": settings.ollama_model, "prompt": build_prompt(state), "stream": False},
        )
        resp.raise_for_status()
        return str(resp.json().get("response", "")).strip()
