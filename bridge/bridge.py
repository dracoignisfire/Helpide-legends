"""Plan B: si el contenedor no logra leer el juego, este script corre en Windows/Mac y envía el estado al backend.

Windows:  py -m pip install httpx   y luego   py bridge/bridge.py
En .env:  LIVE_SOURCE=push   (luego: docker compose up -d)
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx

from app.live.sources import DirectSource  # solo depende de httpx

DEFAULT_LOCKFILES = [
    r"C:\Riot Games\League of Legends\lockfile",
    "/Applications/League of Legends.app/Contents/LoL/lockfile",
]


async def main() -> None:
    parser = argparse.ArgumentParser(description="Envía el estado de LoL al backend en Docker")
    parser.add_argument("--backend", default="http://localhost:8000")
    parser.add_argument("--lockfile", default=None, help="Ruta al lockfile si LoL está en otra carpeta")
    parser.add_argument("--interval", type=float, default=1.0)
    args = parser.parse_args()
    lockfile = args.lockfile or next((p for p in DEFAULT_LOCKFILES if Path(p).exists()),
                                     DEFAULT_LOCKFILES[0])
    source = DirectSource(host="127.0.0.1", lockfile_path=lockfile)
    print(f"Puente activo -> {args.backend} (lockfile: {lockfile}). Ctrl+C para salir.")
    async with httpx.AsyncClient(timeout=3) as client:
        try:
            while True:
                raw = await source.fetch()
                try:
                    await client.post(f"{args.backend}/api/ingest", json=raw.to_dict())
                except httpx.HTTPError as exc:
                    print(f"Backend no disponible: {exc}")
                await asyncio.sleep(args.interval)
        finally:
            await source.aclose()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
