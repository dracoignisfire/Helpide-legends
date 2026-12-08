# ARAM Counter

Te dice qué build armar en ARAM según si quieres **aguantar** o **hacer daño**, contra el equipo enemigo real.

## Arranque
1. Instala Docker Desktop.
2. `cp .env.example .env` y ajusta `LOL_DIR` si League no está en la ruta por defecto.
3. `docker compose up -d --build`
4. Abre http://localhost:8080 en tu segundo monitor, o desde el celular: `http://IP-DE-TU-PC:8080`.

## Probar sin jugar
- Pon `LIVE_SOURCE=demo` en `.env` y ejecuta `docker compose up -d`, o
- usa "Modo manual" en la UI.

## Si no detecta la partida (plan B)
1. Pon `LIVE_SOURCE=push` en `.env` y ejecuta `docker compose up -d`.
2. En Windows: `py -m pip install httpx` y luego `py bridge/bridge.py`. Deja el puente abierto mientras juegas.

## IA local (opcional)
1. Pon `OLLAMA_URL=http://ollama:11434` en `.env`.
2. `docker compose --profile llm up -d`
3. `docker compose exec ollama ollama pull llama3.1:8b`

## Tests
`docker compose run --rm backend pytest -q`