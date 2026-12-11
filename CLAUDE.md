# CLAUDE.md — ARAM Counter Builder

## Qué es
App local (Docker) que lee una partida de ARAM / ARAM: Mayhem en vivo y recomienda la build para
contrarrestar al equipo enemigo según el objetivo del jugador: **Aguantar** (`tank`) o **Hacer daño**
(`damage`). Se ve en http://localhost:8080 en otra pantalla o el celular. Nunca es overlay.

## Reglas no negociables
1. Solo lectura: GET a la LCU (credenciales del lockfile) y a la Live Client Data API (puerto 2999).
   Nada de POST/PATCH al cliente, leer memoria, inyectar, capturar pantalla o paquetes (Vanguard + políticas de Riot).
2. Solo información visible para el jugador (marcador, selección de campeón). Nada de cooldowns ni timers enemigos.
3. Sin overlays ni ventanas sobre el juego. Sin apuestas. Uso personal.
4. Aumentos de Mayhem: sin API oficial → solo entrada manual.
5. El motor de reglas decide los ítems; el LLM (opcional) solo explica.

## Arquitectura
- backend/app/static_data.py — Data Dragon (+ Meraki opcional) → Champion/Item. Caché en /cache/<versión>.
  `items` = pool del motor: comprables en mapa 12, finales (sin mejora comprable) o botas.
  `refs` = TODO lo comprable del mapa 12 (componentes y copias de otros modos incluidas): para
  mostrar y para juzgar piezas de receta. `is_final` se decide con los datos del ítem, nunca por
  estar en `items`: si no, un ítem que el motor excluye pero el jugador tiene equipado se pintaría
  como componente. Los `refs` traen `effects` (mismo texto y mismos overrides que `items`) porque
  hay componentes que YA dan el efecto que importa: el Orbe del Olvido reduce curación a 1600.
  Stats/efectos se parsean del texto en_US.
- backend/app/live/sources.py — DirectSource (LCU + 2999 vía host.docker.internal) | PushSource (puente) | DemoSource.
  SOLO puede importar httpx + stdlib (lo reutiliza bridge/bridge.py).
  La LCU exige `Host: 127.0.0.1:<puerto>`: con cualquier otro valor responde 403 aunque las
  credenciales del lockfile sean correctas. El puerto 2999 no lo pide.
- backend/app/live/hub.py — bucle ~1 Hz: fuente → Match → estado JSON → WebSocket /ws. Resetea el modo al entrar a champ select.
- backend/app/engine/match.py — Player/Match y parseo de LCU / Live Client. ARAM permite campeones repetidos
  entre equipos: nunca indexar jugadores por campeón.
- backend/app/engine/profiles.py — arquetipo del campeón, vector de amenaza, perfil de equipo (0..1 por dimensión).
- backend/app/engine/scoring.py — puntuación de ítems, elegibilidad, armado greedy de builds.
- backend/app/engine/champselect.py — ranking de la banca por encaje con los aliados (hueco de primera línea,
  mezcla AD/AP, control, poke/sustento, multiplicadores de ARAM). Tu pick actual va al final como referencia.
- backend/app/engine/augments.py — aumentos de Mayhem por etiquetas (TAG_LABELS). Sin API oficial: el panel
  pide nombre + etiquetas y data/mayhem_augments.json es el catálogo que el usuario va llenando.
- backend/app/engine/review.py — veredicto de ítems, comprados y por comprar. El armado greedy
  fija los comprados primero, así que una compra mala igual sale en la Opción A: esto la mide
  aparte por su POSICIÓN en el ranking del motor (comparar contra el ítem #1 haría que todo lo
  que no sea el mejor parezca malo). `judge()` es el único camino: lo usan `review_purchases`
  (lo ya comprado) y `evaluate_item` (POST /api/evaluate, antes de comprar), porque si fueran dos
  caminos el veredicto cambiaría al comprar el ítem. Las botas se comparan contra botas.
  Fuera del pool = "mejorable", diciendo por qué: la regla del arquetipo, o que nadie lo compra
  en ese campeón si el pool sale de datos.
  Un COMPONENTE (`evaluate_component`) no se puntúa contra el pool: cuesta la mitad y le falta el
  efecto del final. Vale lo que valga el ítem al que lleva, juzgado con el mismo `judge()`, así que
  la pieza no puede contradecir al ítem final. Excepción: si la pieza ya trae un efecto que vale
  ≥ PART_FX contra ese equipo, sube a "ok" aunque su destino sea malo (Cota de Espinas contra un
  equipo que se cura se compra y ahí se queda).
- backend/app/engine/timeline.py — histórico de compras de la partida. El Live Client solo dice
  qué tiene cada uno AHORA, así que el hub observa a ~1 Hz y anota la primera vez que ve cada
  ítem. Lleva CONTEO por ítem, no un set: un jugador puede llevar dos componentes iguales y puede
  recomprar uno tras combinarlo. Se indexa por `pid` (riotId), nunca por campeón.
- backend/app/engine/recommender.py — sugerencia de modo, opciones A/B/otro modo, situacionales, JSON de estado.
  `Situation` arma el Context una sola vez y la comparten la build y el evaluador: si cada uno
  armara el suyo, el veredicto de un ítem podría no coincidir con la build de la misma pantalla.
- backend/app/engine/priors.py — contrato (Protocol) de priors: el motor no sabe si vienen de
  core_builds.json o de SQLite, así que sigue siendo testeable sin red ni base.
- backend/app/stats/ — fase 2. riot.py (token bucket 20/s + 100/2 min, backoff con Retry-After),
  db.py (/cache/stats.sqlite), crawler.py (semilla por Riot ID → BFS por participantes),
  aggregate.py (priors por parche/campeón/ítem y condicionados al perfil enemigo),
  priors.py (SqlitePriors), backtest.py.
- backend/app/history.py — /cache/games.sqlite: TUS partidas observadas en vivo (compras,
  participantes, objetivo elegido, resultado). Separado de stats.sqlite a propósito: esa base la
  puede volver a bajar el crawler, esta no se recupera. El id es el `gameId` de la LCU, que es el
  mismo de Match-V5; sin LCU se sintetiza con la hora. El win/loss lo completa el historial del
  propio cliente (`/lol-match-history/...`), consultado fuera de partida cada 30 s.
- backend/data/*.json — overrides editables + catálogo de aumentos (reiniciar backend tras editarlos).
- frontend/ — React + Vite + TS; nginx sirve la UI y hace proxy de /api y /ws.
  styles.css define los tokens (color, radio, sombra) en :root: el color va ahí, no suelto
  en las reglas. Dos columnas (equipos | build) que colapsan a una en <=1040px, y el
  evaluador de ítems al lado del próximo ítem. El buscador del evaluador trae /api/items = pool
  + componentes; los finales se sugieren antes que las piezas (quien escribe "morello" quiere
  el ítem, no el Orbe).
- bridge/bridge.py — plan B nativo que envía snapshots a POST /api/ingest.

## Estados
waiting → champ_select (aliados + banca; enemigos desconocidos → build base) → loading → in_game → waiting.
manual = equipos ingresados a mano (sin partida).
El histórico en memoria se limpia al salir de in_game, pero antes ya quedó guardado en
games.sqlite (se escribe en cada compra nueva). Marca `fromStart: false` si la primera observación
llegó después de 90 s de partida (backend reiniciado a mitad): así no finge un histórico completo.

## Motor
score = w_off·ofensiva + w_def·defensa + counters + prior
- ofensiva: Σ valor_oro(stat) × peso del arquetipo (OFFENSE_WEIGHTS).
- defensa: vida + armadura·2·%AD_enemigo + RM·2·%AP_enemigo, dividida por (1 + 0.35·ítems defensivos ya elegidos).
- counters: efectos (grievous, anti_shield, stasis, cleanse, anti_crit, …) × intensidad del perfil enemigo;
  efecto repetido ×0.15; dos ítems de penetración % ×0.4.
- prior: core_builds.json; con /cache/stats.sqlite pasa a ser pick rate + winrate bayesiano (50 %, k=20)
  Al entrar un parche nuevo la base queda sin datos de ese parche por días: se cae UN parche atrás
  y la razón lo dice ("· parche 16.23"). `/api/health` reporta `statsPatch` con el que realmente usa.
  y la razón se vuelve el winrate condicionado ("Gana 54 % contra equipos con mucha curación").
  Con ≥200 partidas del campeón el pool lo reemplazan los ítems con pick rate ≥3 %.
- elegibilidad: ≥40 % del oro del ítem en stats que valora el arquetipo; ítems ≥75 % defensivos solo para primera línea.
- 5 ítems greedy + botas; los ítems ya comprados se fijan primero; penetración % al final del orden.
- MODE_WEIGHTS: damage {off 1, def .25, off_fx 1, def_fx .55}; tank {off .35, def 1, off_fx .7, def_fx 1}.

## Comandos
- docker compose up -d --build            (normal)
- LIVE_SOURCE=demo en .env                (partida simulada)
- docker compose run --rm backend pytest -q
- docker compose --profile stats up -d crawler  (fase 2; necesita RIOT_API_KEY y RIOT_ID)
- docker compose run --rm --no-deps crawler python -m app.stats.crawler --aggregate-only
- docker compose run --rm --no-deps crawler python -m app.stats.crawler --max-matches 50
- docker compose run --rm --no-deps crawler python -m app.stats.backtest --per-champion
  (los comandos de stats van en el servicio `crawler`: el backend no recibe la clave a propósito)
- docker compose logs -f backend
- curl http://localhost:8000/api/debug/items   (auditar ítems tras cada parche)
- curl http://localhost:8000/api/games          (últimas partidas guardadas; /api/games/<id> el detalle)
- curl -X POST http://localhost:8000/api/evaluate -H 'Content-Type: application/json' -d '{"item":"rabadon"}'
  (veredicto antes de comprar; nombre parcial y sin tildes. `mode` opcional para preguntar por el
  otro objetivo. Varios calces → kind "choices". Una pieza de receta ("orbe del olvido") → kind
  "component" con su veredicto y el de cada ítem final que arma; un consumible → verdict null)
- cd frontend && npm install && npm run dev   (UI en :5173 con proxy a :8000)
- ruff check . && (cd backend && mypy)        (lint y tipos; necesita backend/requirements-dev.txt)
- cd frontend && npm run lint                 (ESLint con tipos)

## Convenciones
- Python 3.12 tipado, dataclasses; dependencias: fastapi, uvicorn, httpx, pydantic, pytest. No añadir otras sin motivo.
- Textos de UI en español. Claves de campeón = id de Data Dragon (MonkeyKing, KogMaw, Velkoz…).
- Overrides de ítems por nombre EXACTO en inglés; nunca hardcodear IDs de ítems (cambian entre temporadas).
- `_norm` (static_data) quita tildes antes de comparar: el jugador escribe "pocion" y "rabadon".
  `item_id` = pool del motor, `ref_id` = todo lo comprable (el id base gana a las copias de otros
  modos), `search_items` = pool por pedazo del nombre, `search_refs` = componentes por pedazo
  (los más caros primero, consumibles al final), `parts()` = lo comprable que no es del pool.
- Todo cambio en profiles/scoring lleva test con datos sintéticos (sin red).
- Ruff (ruff.toml en la raíz, cubre backend/ y bridge/) y mypy (backend/pyproject.toml) deben pasar;
  ESLint del frontend usa reglas con tipos, así que `response.json()` hay que tiparlo a mano.

## Datos y límites
- ARAM: cola 450 / gameMode ARAM / mapa 12. Mayhem: cola 2400 / gameMode KIWI.
- Riot API (fase 2): dev key caduca cada 24 h; personal key 20 req/s y 100 req/2 min. La clave nunca va al
  frontend ni aparece en el estado JSON: solo la leen el backend y el servicio crawler.
- Meraki es comunitario y opcional: si falla, se sigue con Data Dragon y overrides.
- Verificado en Windows con Docker Desktop: host.docker.internal SÍ alcanza la LCU y el 2999
  aunque escuchen solo en 127.0.0.1, así que LIVE_SOURCE=direct funciona y el puente es plan B real.
- Data Dragon publica copias de ítems de otros modos (Arena 12xxxx/22xxxx, throwback 77xxxx, Golden Spatula
  994403) marcadas como comprables en el mapa 12: se filtran por MODE_VARIANT_ID (ids de 6 cifras).
- En 16.23.1 Guardian Angel trae maps["12"] = false, así que no hay ítem con `revive` en ARAM.