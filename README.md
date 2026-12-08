# ARAM Counter

Te dice qué build armar en ARAM según si quieres **aguantar** o **hacer daño**, contra el equipo enemigo real.

## Arranque
1. Instala Docker Desktop.
2. `cp .env.example .env` y ajusta `LOL_DIR` si League no está en la ruta por defecto.
3. `docker compose up -d --build`
4. Abre http://localhost:8080 en tu segundo monitor, o desde el celular: `http://IP-DE-TU-PC:8080`.
   Si el 8080 ya está ocupado, cambia `UI_PORT` en el `.env`.

## Qué ves
- **Aguantar o hacer daño**: al entrar a selección de campeón te lo pregunta y te sugiere uno con su motivo.
- **Builds**: opción A, una variante, y la del otro objetivo. Los ítems que ya compraste quedan fijos y marcados.
- **Banca**: en selección de campeón te dice cuál de la banca encaja mejor con tus aliados y por qué;
  tu pick actual aparece al final como referencia.
- **Aumentos de Mayhem**: Riot no los publica por API, así que el panel te deja escribir los 3 que te
  ofrecen y marcar qué hacen; los rankea con las mismas reglas. Si anotas el aumento en
  `backend/data/mayhem_augments.json` ya no tienes que marcar sus etiquetas otra vez.

## Probar sin jugar
- Pon `LIVE_SOURCE=demo` en `.env` y ejecuta `docker compose up -d`, o
- usa "Modo manual" en la UI (la casilla *ARAM: Mayhem* te deja probar el panel de aumentos).

## Si no detecta la partida (plan B)
1. Pon `LIVE_SOURCE=push` en `.env` y ejecuta `docker compose up -d`.
2. En Windows: `py -m pip install httpx` y luego `py bridge/bridge.py`. Deja el puente abierto mientras juegas.

## IA local (opcional)
1. Pon `OLLAMA_URL=http://ollama:11434` en `.env`.
2. `docker compose --profile llm up -d`
3. `docker compose exec ollama ollama pull llama3.1:8b`

## Tests y calidad
```bash
docker compose run --rm backend pytest -q     # tests
pip install -r backend/requirements-dev.txt   # solo la primera vez
ruff check . && (cd backend && mypy)          # lint y tipos del backend + el puente
cd frontend && npm run lint                   # ESLint
```
GitHub Actions corre las tres cosas más `docker compose build` en cada push.

## Backtesting
`docs/backtest.md` explica cómo medir si la build recomendada gana más, y por qué ese número
no se puede leer como "la app te hace ganar". Necesita la fase 2 con datos.