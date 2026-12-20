# CLAUDE.md — Helpide Legends

## Qué es
App local (Docker) con DOS vistas, que se eligen en el menú de la barra superior (la vista va en
el hash de la URL: `#builds` / `#analisis`; no hay router, son dos):

1. **Builds** (`#builds`): lee la partida en vivo y recomienda la build para contrarrestar al
   equipo enemigo según el objetivo del jugador, uno de cinco (ver MODES en engine/scoring.py):
   **Tanquear** (`tank`), **Luchar** (`bruiser`), **DPS** (`dps`), **Reventar** (`burst`) y
   **Antitanque** (`antitank`).
2. **Análisis de partidas** (`#analisis`): con la partida ya terminada, POR QUÉ se ganó o se
   perdió. Cruza el marcador final del cliente con el histórico de compras y con el MISMO motor
   de la build, puntuando los ítems finales contra los ítems finales del rival.

Y encima de las dos, un **popup** (no una vista): el reloj de los hechizos de invocador de los
diez jugadores, que se abre con el botón flotante o con la tecla **I** y se cierra con Esc. Se
probó primero como tercera pestaña y estaba mal: esto se mira de reojo mientras se juega, no se
navega hasta ello, y obligaba a salir de la build para verlo. Cerrado deja un contador con cuántos
relojes van corriendo. Ver engine/summoners.py para el reparto entre lo que sale de la API y lo
que no.

Se ve en http://localhost:8080 en otra pantalla o el celular. Nunca es overlay.

## Dos mapas
Entiende **ARAM** (incluido Caos/Mayhem) y la **Grieta del Invocador** (normales y
clasificatorias). `Match.map_key` -> `"aram"` | `"rift"`, y el mapa manda sobre el modo y la cola
porque `mapNumber` lo da el propio juego y no miente; sin ninguno de los tres se asume ARAM.
Lo que cambia con el mapa, y SOLO eso:
- **la tienda**: el catálogo de ítems es uno solo (así el histórico y el análisis pueden nombrar
  cualquier ítem que el jugador haya llevado) y cada ítem sabe en qué mapas se vende
  (`Item.maps`); quien filtra es el motor (`in_shop`/`boots_in_shop`). Medido en 16.24.1: ARAM 112
  ítems y 7 botas, Grieta 119 y 13 (las de nivel 3). Solo 3 finales son exclusivos de Grieta
  (Ángel Guardián, Bastionbreaker, Hubris); el resto de la diferencia son botas.
- **los multiplicadores de Riot** (`Champion.aram`): existen solo en ARAM. `profiles.aram_mods()`
  es el único sitio que los lee, y en Grieta devuelve `{}`: aplicarlos allí falsearía el perfil.
- **cuánto dura la partida**: se mide por mapa (`SqlitePriors.game_minutes(map_key)`). Si no hay
  muestra de ese mapa se usa `FALLBACK_MINUTES` y el estado lo dice (`gameMinutesMeasured`), para
  que el reloj no presuma de medido.
- **el rol**: solo existe en Grieta (`Player.role`, normalizado en `match.role_of`). Sale de
  `assignedPosition` en selección de campeón y de `position` en el Live Client. De momento ajusta
  el objetivo sugerido (`_BY_ROLE`: soporte -> tanquear, tirador -> DPS).

Lo que la app NO mete en la build de la Grieta, y por eso lo avisa en pantalla: runas, hechizos de
invocador (su reloj existe en los dos mapas, pero no cambia qué ítem se recomienda), objetivos
(dragón/barón), fase de líneas y farmeo. Y los priors salen de partidas de ARAM hasta que el
crawler junte muestra de Grieta (ya pide esas colas, ver `db.WANTED_QUEUES`).

## Reglas no negociables
1. Solo lectura: GET a la LCU (credenciales del lockfile) y a la Live Client Data API (puerto 2999).
   Nada de POST/PATCH al cliente, leer memoria, inyectar, capturar pantalla o paquetes (Vanguard + políticas de Riot).
2. Solo información visible para el jugador (marcador, selección de campeón). Nada de LEER del
   juego el estado de habilidades o hechizos de nadie: ninguna API lo publica (el puerto 2999 da
   marcador, ítems y eventos, no cooldowns) y sacarlo exigiría justo lo que prohíbe la regla 1.
   El reloj de invocadores (el popup) no es una excepción a esto: la app no averigua cuándo lanzó nadie
   nada, lo marca el jugador con un clic cuando lo VE, igual que los aumentos de Mayhem (regla 4),
   y lo único que la app pone es la cuenta atrás con el tiempo de la ficha del parche. Si algún
   día una API publicara el estado de los hechizos enemigos, no se usa sin revisar esta regla.
3. Sin overlays ni ventanas sobre el juego. Sin apuestas. Uso personal.
4. Aumentos de Mayhem: sin API oficial → solo entrada manual.
5. El motor de reglas decide los ítems; el LLM (opcional) solo explica.

## Arquitectura
- backend/app/static_data.py — Data Dragon (+ Meraki opcional) → Champion/Item. Caché en /cache/<versión>.
  Cada Champion trae también sus stats base (`base`: `hp`, `hp_lvl`, `ad`, `as_base`…) y su
  `kit` (ver app/kit.py): son la materia prima del modelo de daño.
  `items` = pool del motor: comprables en mapa 12, finales (sin mejora comprable) o botas.
  `refs` = TODO lo comprable del mapa 12 (componentes y copias de otros modos incluidas): para
  mostrar y para juzgar piezas de receta. `is_final` se decide con los datos del ítem, nunca por
  estar en `items`: si no, un ítem que el motor excluye pero el jugador tiene equipado se pintaría
  como componente. Los `refs` traen `effects` (mismo texto y mismos overrides que `items`) porque
  hay componentes que YA dan el efecto que importa: el Orbe del Olvido reduce curación a 1600.
  Stats/efectos se parsean del texto en_US.
  `summoners` = los hechizos de invocador con su tiempo de recarga y en qué modos se juega cada
  uno (`modes`): Marca solo existe en ARAM y Teleportación/Castigo solo en la Grieta. Si un modo
  le cambia el tiempo a un hechizo, Riot publica OTRO con otro id (SummonerHeal_Jade dura 300 y
  el normal 240), así que ARAM usando los mismos ids se lee como "mismo tiempo". `spell_of()` lo
  encuentra venga como venga (id numérico, clave, el nombre crudo del Live Client o el traducido)
  y entre dos con el mismo nombre gana el de id más bajo, que es el de siempre.
- backend/app/kit.py — habilidades del campeón desde Meraki → ChampionKit: ratios (% AP, % bonus AD,
  % de vida del objetivo…), tipo de daño y cooldown de cada habilidad. NO hay ratios escritos a
  mano: si Riot cambia un escalado, el número cambia al bajar el parche. Sin Meraki el kit queda
  vacío y el motor usa un kit de relleno (`damage.generic_kit`), pero las frases que citan ratios
  concretos se callan (`Context.real_kit`).
- backend/app/live/sources.py — DirectSource (LCU + 2999 vía host.docker.internal) | PushSource (puente) | DemoSource.
  SOLO puede importar httpx + stdlib (lo reutiliza bridge/bridge.py).
  `game_detail(gid)` baja el marcador final de UNA partida ya jugada
  (`/lol-match-history/v1/games/<id>`); `trim_game` lo recorta a la lista blanca `STAT_KEYS`
  porque el bloque `stats` de la LCU trae ~100 claves por jugador y el snapshot viaja por
  /api/ingest. Lee las estadísticas de `stats` o del propio participante: el cliente puede
  devolver el esquema viejo de la LCU o el de Match-V5 y no se sabe cuál toca. El puuid no se
  copia: para cruzar jugadores basta el campeón y el equipo.
  La LCU exige `Host: 127.0.0.1:<puerto>`: con cualquier otro valor responde 403 aunque las
  credenciales del lockfile sean correctas. El puerto 2999 no lo pide.
- backend/app/live/hub.py — bucle ~1 Hz: fuente → Match → estado JSON → WebSocket /ws. Resetea el modo al entrar a champ select.
  Fuera de partida completa el victoria/derrota y, de a DETAILS_PER_CYCLE, el marcador final de
  las partidas guardadas a las que les falta: es una petición por partida y una sola vez en su
  vida, así que no hay prisa en ponerse al día.
- backend/app/engine/match.py — Player/Match y parseo de LCU / Live Client. ARAM permite campeones repetidos
  entre equipos: nunca indexar jugadores por campeón.
- backend/app/engine/profiles.py — arquetipo del campeón, vector de amenaza, perfil de equipo (0..1 por
  dimensión) + los números duros del equipo (`hp`/`armor`/`mr` del campeón medio, con sus ítems).
- backend/app/engine/damage.py — el modelo: simula el daño (autoataques + habilidades según su
  cooldown) y la vida efectiva del campeón CON y SIN el ítem, contando los ítems que ya lleva, y
  contra las resistencias reales del enemigo. El valor de un ítem es esa diferencia. De aquí sale
  la sinergia sin ninguna tabla: la velocidad de ataque rinde más con AD, el daño crítico no vale
  nada con 0 % de crítico, la armadura multiplica la vida. Supuestos explícitos (nivel 13, pelea
  de 10 s, 70 % del tiempo pegando) en las constantes del módulo.
- NINGÚN texto puede contradecir la recomendación de al lado. Es la regla que más veces se ha
  roto, así que se mide: el script de `docs/contradicciones.md` cuenta los casos sobre 60
  partidas sintéticas (de ~409 casos a ~11). Dos cosas la rompían a cientos: nombrar como "choque" lo que solo eran
  rendimientos decrecientes (165 casos) y poner un pero de ELECCIÓN a un ítem que el propio motor
  acababa de elegir (171). Por eso `conflicts()` solo habla cuando hay una causa que nombrar
  (efecto repetido, penetración que se pisa) y `_warnings()` recibe `would_buy` para callar los
  peros de elección en lo que entra en la build.
- backend/app/engine/synergy.py — las explicaciones, todas con número: lo que le FALTA a la build
  contra ese equipo (`build_gaps`: "anticuración contra Warwick"), con qué ítem se multiplica
  (`pair_gain` = cuánto más vale el ítem por tener el otro, medido con el MISMO score del motor),
  con qué se pisa (`conflicts`), qué habilidad usa la stat (`kit_notes`) y qué significa contra
  este equipo (`enemy_notes`, con la armadura/RM que llevan ahora). Las frases son plantillas en
  español; qué frase y con qué número lo decide el cálculo.
- backend/app/engine/scoring.py — puntuación de ítems, elegibilidad, armado greedy de builds.
  El armado NO es solo greedy: `improve()` repasa cada hueco con los otros cinco puestos. El
  greedy elige cada ítem viendo solo los anteriores, así que la build final podía contener algo
  que `judge` —que sí mira la build entera— llamaría "mejorable". `assemble_with_boots` resuelve
  el huevo y la gallina de las botas (dependen de la build y la build de ellas) en dos pasadas,
  porque elegirlas en el vacío hacía que el motor recomendara Punteras de Acero junto a una Cota
  de Espinas y luego su propio veredicto las bajara al 3.º puesto.
  `Context.minute` + `game_minutes` son el RELOJ: con ellos `stats_of()` cuenta de un ítem que se
  potencia (`Item.ramp`) solo las cargas que le va a dar tiempo a juntar, y `timing_note()` dice
  si conviene comprarlo pronto o si ya no le da tiempo. Así el Corazón de Acero vale 5.61 en el
  minuto 1 y 3.93 en el 19, sin una regla aparte de "ítems tempranos".
  La ofensiva y la defensa las da el modelo de daño; los pesos por arquetipo (OFFENSE_WEIGHTS)
  quedan para la elegibilidad, el "encaja con tu campeón" y las stats que el modelo no simula
  (movimiento, maná, regeneración, tenacidad, poder de curación: RESIDUAL_STATS).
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
  Los avisos de un ítem son solo cosas del ÍTEM. "No trae efectos contra este equipo" no lo es:
  salía como un pero al lado de "buena compra, 4.ª de 19" y se leía como una contradicción (casi
  ningún ítem de daño trae counters). Eso se mide ahora contra la build entera (`build_gaps`) y
  se enseña una vez, encima de los situacionales que lo cubren.
  Un COMPONENTE (`evaluate_component`) no se puntúa contra el pool: cuesta la mitad y le falta el
  efecto del final. Vale lo que valga el ítem al que lleva, juzgado con el mismo `judge()`, así que
  la pieza no puede contradecir al ítem final. Excepción: si la pieza ya trae un efecto que vale
  ≥ PART_FX contra ese equipo, sube a "ok" aunque su destino sea malo (Cota de Espinas contra un
  equipo que se cura se compra y ahí se queda).
- backend/app/engine/timeline.py — histórico de compras de la partida. El Live Client solo dice
  qué tiene cada uno AHORA, así que el hub observa a ~1 Hz y anota la primera vez que ve cada
  ítem. Lleva CONTEO por ítem, no un set: un jugador puede llevar dos componentes iguales y puede
  recomprar uno tras combinarlo. Se indexa por `pid` (riotId), nunca por campeón.
- backend/app/engine/summoners.py — el reloj de los hechizos de invocador. El reparto importa:
  QUIÉN lleva qué lo publica el cliente (`summonerSpells` del Live Client en partida,
  `spell1Id`/`spell2Id` de la LCU en selección de campeón; se parsea en match.py y viaja en
  `Player.spells`); CUÁNTO dura sale de la ficha de Data Dragon menos la aceleración que la app
  puede VER (las Botas de Lucidez dan 10 y el Live Client ya dice que las compró; el número se
  lee del texto del ítem, nunca por id); CUÁNDO lo lanzó no lo dice ninguna API y lo marca el
  jugador. El lanzamiento se guarda en tiempo de PARTIDA, no en hora de reloj: así recargar la
  página, mirarla en el celular o reiniciar el backend no descuadra los tiempos. Se borra al
  salir de la partida y cuando el reloj retrocede, con la misma regla que el histórico de compras.
  Perspicacia Cósmica (+18) no se puede ver de los demás —no es runa principal— así que es una
  casilla que marca el jugador; el 18 sale de runesReforged.json, no escrito a mano.
- backend/app/postgame.py — el marcador FINAL de una partida (`PostGame`/`Line`/`Totals`): bajas,
  oro, daño hecho y recibido, curación, control e ítems finales de los diez. Se guarda crudo y el
  análisis se calcula AL LEER, no al guardar: así una mejora del motor también mejora el resumen
  de las partidas viejas. `heal_allies`/`shielded` quedan en 0 si el cliente no los publica, y los
  factores que dependen de ellos se callan en vez de inventar un cero.
- backend/app/engine/postmortem.py — por qué se ganó o se perdió. Cada `Factor` lleva su número y
  un `impact` de -1 a 1; el resumen son los factores que más pesaron, y nunca afirma causa (la app
  no ve las peleas ni la posición: eso lo dice `CAVEAT`, que va siempre en la tarjeta). Los
  factores de build salen del motor de siempre: `review_purchases` sobre los ítems finales
  (incluidas las botas) y `build_gaps` a los DOS lados, porque "ustedes no compraron anticuración
  y ellos sí cubrieron lo suyo" es lo que el marcador del cliente no dice.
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
  participantes, objetivo elegido, resultado) + `game_postgame`, el marcador final. Esa tabla va
  aparte porque llega después y puede no llegar nunca (el cliente solo guarda las últimas
  partidas): su AUSENCIA es justo lo que marca una partida como no analizable, y la UI la etiqueta
  «sin análisis» en vez de inventarse el resumen. Separado de stats.sqlite a propósito: esa base la
  puede volver a bajar el crawler, esta no se recupera. El id es el `gameId` de la LCU, que es el
  mismo de Match-V5; sin LCU se sintetiza con la hora. El win/loss lo completa el historial del
  propio cliente (`/lol-match-history/...`), consultado fuera de partida cada 30 s.
- backend/data/*.json — overrides editables + catálogo de aumentos (reiniciar backend tras editarlos).
  `summoner_overrides.json` guarda lo único del reloj de invocadores que no sale de ninguna API:
  la aceleración que regala el propio mapa. Por defecto 0 en los dos (ver el `_fuente` del
  archivo: los ids y los tiempos de ARAM son los mismos que los de la Grieta).
- frontend/ — React + Vite + TS; nginx sirve la UI y hace proxy de /api y /ws.
  App.tsx es solo el armazón: la barra, el menú de las dos vistas y el estado en vivo. La vista de
  builds vive en `BuildsView` (mismo App.tsx) y la de análisis en src/analysis.tsx;
  src/summoners.tsx no es una vista sino el popup, montado una sola vez fuera del switch para que
  esté encima de las dos.
  El estado NO se reenvía cada segundo (solo cuando algo cambia), así que los relojes de
  invocador extrapolan: `state.gameTime` + lo que ha pasado desde que llegó ese mensaje
  (`receivedAt`, hora de ESTE aparato, porque el celular no tiene por qué coincidir con el PC).
  El histórico de compras solo lista partidas guardadas en la vista de análisis
  (`<TimelinePanel saved={false}>` en builds): las guardadas se miran donde además se explican.
  styles.css define los tokens (color, radio, sombra) en :root: el color va ahí, no suelto
  en las reglas. La página se lee de arriba abajo en cinco secciones (`Section` + índice pegajoso
  `.secnav`): **objetivo** (tu campeón + con qué escala + el ítem que toca comprar), **enemigo**
  (sus números y su perfil), **build**, **revisión** (lo comprado + el evaluador) y
  **herramientas** (aumentos, histórico, manual). Dentro de cada sección las tarjetas se reparten
  en columnas (`.trio`/`.duo`), que colapsan en celular.
  El "por qué" de cada ítem va en `WhyDetails` (plegado: son 4-5 frases por ítem) y lo de un
  vistazo en `GainChips` (+% de daño y de aguante). El buscador del evaluador trae /api/items =
  pool + componentes; los finales se sugieren antes que las piezas (quien escribe "morello"
  quiere el ítem, no el Orbe).
- bridge/bridge.py — plan B nativo que envía snapshots a POST /api/ingest.

## Estados
waiting → champ_select (aliados + banca; enemigos desconocidos → build base) → loading → in_game → waiting.
manual = equipos ingresados a mano (sin partida).
El histórico en memoria se limpia al salir de in_game, pero antes ya quedó guardado en
games.sqlite (se escribe en cada compra nueva). Marca `fromStart: false` si la primera observación
llegó después de 90 s de partida (backend reiniciado a mitad): así no finge un histórico completo.

## Motor
score = w_off·ofensiva + w_def·defensa + residual + counters + prior
- ofensiva y defensa salen del MODELO (damage.py), no de sumar oro:
  `gain = (output(build + ítem) - output(build)) / output(campeón desnudo)`, con `output` =
  autoataques (AD × velocidad × crítico × mitigación) + habilidades (ratios del kit, cada una
  según su cooldown y la aceleración) contra la vida y las resistencias reales del enemigo.
  La defensa es vida efectiva (vida × (1 + resistencia/100), ponderada por el tipo de daño que
  hace ese equipo) + lo que te curas en la pelea, dividida por (1 + 0.35·ítems defensivos ya
  elegidos) para que en modo daño un tanque no apile la quinta pieza defensiva.
  Como la cuenta es con los ítems ya puestos, el mismo ítem puntúa distinto según la build: eso
  ES la sinergia. Lo que se le muestra al jugador es la ganancia sobre lo que ya lleva
  (`Gain.damage_now`), no sobre el campeón desnudo.
- residual: Σ valor_oro(stat) × peso del arquetipo, SOLO para las stats que el modelo no simula.
- counters: efectos (grievous, anti_shield, stasis, cleanse, anti_crit, …) × intensidad del perfil enemigo;
  efecto repetido ×0.15; dos ítems de penetración % ×0.4.
- prior: core_builds.json; con /cache/stats.sqlite pasa a ser pick rate + winrate bayesiano (50 %, k=20)
  Al entrar un parche nuevo la base queda sin datos de ese parche por días: se cae UN parche atrás
  y la razón lo dice ("· parche 16.23"). `/api/health` reporta `statsPatch` con el que realmente usa.
  y la razón se vuelve el winrate condicionado ("Gana 54 % contra equipos con mucha curación").
  Con ≥200 partidas del campeón el pool lo reemplazan los ítems con pick rate ≥3 %.
- el pool de candidatos: con datos reales el NÚCLEO lo manda la gente (pick rate ≥3 %), pero el
  pick rate es popularidad y un ítem situacional es por definición de pick rate bajo. Filtrar por
  popularidad borraba justo la clase de ítem que la app existe para encontrar (medido: Sona con
  492 partidas -> 16 ítems, y Zhonya con counter 0.90 contra Brand y Zed fuera por un 1.2 % de
  pick rate, mientras la pantalla imprimía "te falta un salvavidas" sin nada debajo). Así que los
  ítems que responden a ESTE rival vuelven a entrar con el mismo corte que usa `situational()`
  (SITUATIONAL_COUNTER): si el motor lo va a proponer como respuesta, tiene que poder elegirlo.
- elegibilidad: ≥40 % del oro del ítem en stats que valora el arquetipo; ítems ≥75 % defensivos solo
  para primera línea. El aviso "solo el N % de su oro te sirve" se calla cuando el modelo no le da
  la razón: si no, le diría a un campeón cuya R escala con AP que el AP no le sirve.
- 5 ítems greedy + botas + una pasada de mejora; los ítems ya comprados se fijan primero. El
  ORDEN sale de cuándo rinde cada ítem: lo que se potencia mientras lo llevas va primero (cada
  minuto son cargas) y la penetración % y el crítico al final (multiplican lo que ya tengas).
  Lo primero solo mientras quede partida para cargarlo.
- los cinco objetivos (MODES) no son pesos con nombre distinto: lo que los separa es `window`
  (cuánto dura la pelea de referencia: Reventar 3 s = un combo, DPS 16 s = autoataques manda) y
  `target` (contra quién se mide: Reventar apunta al enemigo más blando, Antitanque al más duro,
  el resto al medio). Así el daño por % de vida, la penetración y la velocidad de ataque cambian
  de valor solos, sin reglas aparte por modo.
  `normalize_mode` traduce el id viejo `damage` -> `dps` (hay partidas guardadas con él) y
  descarta cualquier otro; se aplica en el propio `Context`, así que ningún camino puede colarse.
  El objetivo sugerido sale del arquetipo (_BY_ARCHETYPE) y se ajusta por el equipo (sin primera
  línea, te toca tanquear) y por el rival (contra un equipo gordo, antitanque).
  La tercera build ofrece el CONTRASTE (`contrast_mode`), no "el otro modo", que ya no existe; el
  evaluador prueba los cuatro restantes y ofrece el que mejor deja al ítem.

## Comandos
- docker compose up -d --build            (normal)
- LIVE_SOURCE=demo en .env                (partida simulada)
- docker compose run --rm backend pytest -q
  (OJO: la imagen COPIA el código al construirla, así que esto prueba el código del ÚLTIMO build.
  Para probar lo que está en disco sin reconstruir:
  `docker compose run --rm --no-deps -v "$PWD/backend:/app" backend pytest -q`)
- docker compose --profile stats up -d crawler  (fase 2; necesita RIOT_API_KEY y RIOT_ID)
- docker compose run --rm --no-deps crawler python -m app.stats.crawler --aggregate-only
- docker compose run --rm --no-deps crawler python -m app.stats.crawler --max-matches 50
- docker compose run --rm --no-deps crawler python -m app.stats.backtest --per-champion
- docker compose run --rm --no-deps backend python -m app.stats.contradictions
  (cuenta las veces que el motor se contradice a si mismo; ver docs/contradicciones.md. Correrlo
  ANTES y DESPUES de tocar scoring/synergy/review: es la unica forma de saber si una mejora de
  los textos rompio otra cosa)
  (los comandos de stats van en el servicio `crawler`: el backend no recibe la clave a propósito)
- docker compose logs -f backend
- curl http://localhost:8000/api/debug/items   (auditar ítems tras cada parche)
- curl http://localhost:8000/api/games          (últimas partidas guardadas; /api/games/<id> el detalle)
- curl http://localhost:8000/api/games/<id>/analysis
  (por qué se ganó o se perdió. Responde 200 con `supported: false` y el motivo cuando no se
  puede analizar: eso es una etiqueta para la UI, no un error)
- curl -X POST http://localhost:8000/api/summoners/cast -H 'Content-Type: application/json' -d '{"pid":"Alguien#LAN","spell":"destello","ago":3}'
  (arranca el reloj de un hechizo: lo viste lanzarse hace 3 s. `/ready` lo borra, `/insight`
  marca la runa y DELETE /api/summoners borra todo. Solo acepta jugadores de la partida en curso
  y hechizos que el cliente dice que llevan: la UI no puede inventarse una fila)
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
  Grieta: colas 400/410/420/430/440/480/490/700/3140 / gameMode CLASSIC / mapa 11. Las listas
  viven en `engine/match.py` y de ahí las toma `stats/db.py`: tenerlas dos veces garantiza que
  un día el crawler baje una cola que el motor no reconoce.
- El historial del propio cliente guarda ~20 partidas: lo que salga de ahí antes de que el hub
  baje su marcador final se queda sin análisis para siempre. Por eso se pide en cuanto se puede
  (cada vez que se está fuera de partida) y no al terminar la partida, que es cuando el cliente
  todavía está escribiendo el resultado.
- Riot API (fase 2): dev key caduca cada 24 h; personal key 20 req/s y 100 req/2 min. La clave nunca va al
  frontend ni aparece en el estado JSON: solo la leen el backend y el servicio crawler.
- Meraki es comunitario y opcional: si falla, se sigue con Data Dragon y overrides.
- Verificado en Windows con Docker Desktop: host.docker.internal SÍ alcanza la LCU y el 2999
  aunque escuchen solo en 127.0.0.1, así que LIVE_SOURCE=direct funciona y el puente es plan B real.
- Data Dragon publica copias de ítems de otros modos (Arena 12xxxx/22xxxx, throwback 77xxxx, Golden Spatula
  994403) marcadas como comprables en el mapa 12: se filtran por MODE_VARIANT_ID (ids de 6 cifras).
- Guardian Angel trae maps["12"] = false: no hay ítem con `revive` en ARAM, pero sí en la Grieta.
  Está en el catálogo marcado `maps={"rift"}` y es el motor quien lo deja fuera de un ARAM.
- El reloj de invocadores no sabe si el hechizo se lanzó de verdad: lo que cuenta es lo que el
  jugador marcó. Tampoco ve las runas de los demás (Perspicacia Cósmica se marca a mano) ni los
  aumentos de Mayhem que pudieran tocar los hechizos.
- Lo que el modelo de daño NO sabe, y por eso no se presume en los textos: si aciertas las
  habilidades, el maná durante la pelea, los escudos de aliados, los aumentos de Mayhem y los
  efectos con texto propio (esos los puntúa EFFECT_COUNTERS). Los ratios se leen al rango máximo,
  así que un campeón que escala con cargas (Smolder) se mide como si estuviera a tope.
- Meraki publica variantes del mismo golpe ("Maximum Damage with Infinity Edge"): se descartan en
  kit.py, porque contarlas duplicaría el daño y el Filo del Infinito se subiría su propio ratio.