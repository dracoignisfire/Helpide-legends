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
- **Lo que compraste**: veredicto de cada ítem tuyo (buena compra / sirve / había mejor) con su
  posición en el ranking del motor y el motivo concreto si flojea, más la alternativa que
  preferiría. Los ítems comprados se respetan en la build; esto solo los juzga.
- **Histórico de compras**: en qué minuto compró cada cosa cada uno de los 10 jugadores, con
  filtro por bando, para revisar en qué orden se armaron las builds. Se arma mirando la partida
  a ~1 Hz, así que hay que tener la app abierta desde el inicio; si no, lo avisa.
  Las partidas quedan guardadas en `games.sqlite` y el selector te deja abrir las últimas 30,
  con el campeón, el modo y si ganaste. El resultado lo completa el cliente al terminar.
- **Aumentos de Mayhem**: Riot no los publica por API, así que el panel te deja escribir los 3 que te
  ofrecen y marcar qué hacen; los rankea con las mismas reglas. Si anotas el aumento en
  `backend/data/mayhem_augments.json` ya no tienes que marcar sus etiquetas otra vez.

## Probar sin jugar
- Pon `LIVE_SOURCE=demo` en `.env` y ejecuta `docker compose up -d`, o
- usa "Modo manual" en la UI (la casilla *ARAM: Mayhem* te deja probar el panel de aumentos).

## Si no detecta la partida (plan B)
Primero mira `docker compose logs backend`. Si ves `403 Forbidden` contra la LCU, es la cabecera
`Host` (ya corregida). Si ves errores de conexión o timeouts, ahí sí toca el puente:

1. Pon `LIVE_SOURCE=push` en `.env` y ejecuta `docker compose up -d`.
2. En Windows: `py -m pip install httpx` y luego `py bridge/bridge.py`. Deja el puente abierto mientras juegas.

## Estadísticas reales (fase 2, opcional)
Sin esto la app funciona igual: las builds salen de las reglas. Con una clave de Riot, además
aprende de partidas reales (qué compra la gente con tu campeón y con qué winrate).

1. En el `.env`: `RIOT_API_KEY`, `RIOT_PLATFORM` (p. ej. `la1`) y `RIOT_ID` (`TuNombre#TAG`).
2. `docker compose --profile stats up -d crawler` y déjalo correr un rato (la clave personal
   permite 20 peticiones/s y 100 cada 2 min, así que juntar muestra toma horas).
3. `docker compose logs -f crawler` para ver cuántas partidas lleva.

Por defecto solo trae partidas de los últimos 21 días (`--since-days`): los priors se
indexan por parche, así que traer historial viejo gasta peticiones en datos que nunca se
consultan.

Cuando haya datos, la UI pasa de mostrar *📐 reglas* a *📊 partidas reales* y las razones de los
ítems cambian a cosas como "Gana 54 % contra equipos con mucha curación". Con menos de 200
partidas del campeón los ítems siguen saliendo de las reglas y solo se les ajusta el peso.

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