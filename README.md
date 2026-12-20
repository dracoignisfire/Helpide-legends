# Helpide Legends

Dos vistas:

- **Builds**: qué comprar en la partida en curso, contra el equipo enemigo real, según cuál de los
  cinco objetivos elijas (Tanquear, Luchar, DPS, Reventar, Antitanque).
- **Análisis de partidas**: una vez terminada, por qué se ganó o se perdió, cruzando el marcador
  final del cliente con lo que compró cada uno y con el mismo motor que recomienda la build.

Y encima de las dos, el **popup de invocadores** (botón ⏱ abajo a la derecha, o la tecla **I**):
el reloj de los hechizos de los diez, para saber si el rival tiene Destello.

Funciona en **ARAM** (incluido Caos/Mayhem) y en la **Grieta del Invocador**, normales y
clasificatorias. Detecta el mapa solo y cambia lo que tiene que cambiar: la tienda (la Grieta
tiene el Ángel Guardián y las botas de nivel 3; ARAM no), los ajustes que Riot aplica solo en
ARAM, y cuánto dura una partida.

**Qué esperar en Grieta, con honestidad**: el motor mide ítems contra el equipo rival, y eso
funciona igual en los dos mapas. Lo que no entra en la recomendación de ítems son las runas, los
hechizos de invocador (su reloj sí está, en el popup), los objetivos y la fase de líneas; y los
priors (lo que la gente compra de verdad) salen de partidas de ARAM hasta que el crawler junte
muestra de Grieta. Toma en cuenta tu rol para sugerirte el
objetivo, pero todavía no para condicionar los ítems.

## Arranque (la primera vez)
1. Instala Docker Desktop.
2. `cp .env.example .env` y ajusta `LOL_DIR` si League no está en la ruta por defecto.
3. `docker compose up -d --build`
4. Abre http://localhost:8080 en tu segundo monitor, o desde el celular: `http://IP-DE-TU-PC:8080`.
   Si el 8080 ya está ocupado, cambia `UI_PORT` en el `.env`.

## Después: se queda arriba sola
`backend` y `frontend` llevan `restart: unless-stopped`, así que **al abrir Docker Desktop vuelven
solos** y la app ya está en el navegador. No hay que correr nada.

La excepción es la palabra *unless*: si alguna vez los paras a propósito (`docker compose stop` o
`down`, o el botón de parar en Docker Desktop), Docker respeta esa decisión y **no** los vuelve a
levantar. Para volver al modo "arranca sola", una vez:

```bash
docker compose up -d
```

Si además quieres que no haya ni que abrir Docker Desktop: *Settings → General → "Start Docker
Desktop when you sign in to your computer"*. Es un ajuste de Docker, no del proyecto.

### Cuándo hace falta reconstruir
La imagen del backend **copia el código al construirla**, así que abrir Docker ejecuta la última
imagen que construiste, no lo que tengas en disco.

| Situación | Comando |
|---|---|
| Solo reiniciaste el PC o Docker | nada, ya está corriendo |
| Cambiaste código, o hiciste `git pull` | `docker compose up -d --build` |
| Cambiaste algo de `backend/data/*.json` | `docker compose restart backend` (van montados, no copiados) |
| Cambiaste el `.env` | `docker compose up -d` |

### Actualizar a la última versión
```bash
git pull
docker compose up -d --build
```
Los datos no se tocan: `/cache/stats.sqlite` (los priors) y `/cache/games.sqlite` (tu histórico)
viven en un volumen con nombre fijo, que sobrevive a reconstrucciones e incluso a renombrar el
proyecto (ver `docs/naming.md`).

## Qué ves en Builds
- **Tu objetivo**: al entrar a selección de campeón te sugiere uno de los cinco con su motivo.
- **Builds**: opción A, una variante (solo si de verdad cambia algo) y la del otro objetivo. Los
  ítems que ya compraste quedan fijos y marcados.
- **Cuándo comprar cada cosa**: el orden no es solo por puntuación. Lo que se potencia mientras lo
  llevas (Corazón de Acero, Vara de las Edades, Flechas de Yun Tal…) va primero y te dice cuánto
  vas a acumular si lo compras ya; la penetración porcentual y el crítico van al final, porque
  multiplican lo que ya tengas. Pasado cierto minuto te avisa de lo contrario: que a ese ítem ya
  no le daría tiempo a cargarse. Cuánto dura una partida de ARAM no está escrito a mano, sale de
  la mediana de las partidas que bajó el crawler.
- **Banca**: en selección de campeón te dice cuál de la banca encaja mejor con tus aliados y por qué;
  tu pick actual aparece al final como referencia.
- **Lo que compraste**: veredicto de cada ítem tuyo (buena compra / sirve / había mejor) con su
  posición en el ranking del motor y el motivo concreto si flojea, más la alternativa que
  preferiría. Los ítems comprados se respetan en la build; esto solo los juzga.
- **Histórico de compras**: en qué minuto compró cada cosa cada uno de los 10 jugadores, con
  filtro por bando, para revisar en qué orden se armaron las builds. Se arma mirando la partida
  a ~1 Hz, así que hay que tener la app abierta desde el inicio; si no, lo avisa.
  Las partidas quedan guardadas en `games.sqlite` y se miran en la vista de Análisis.
- **Aumentos de Mayhem**: Riot no los publica por API, así que el panel te deja escribir los 3 que te
  ofrecen y marcar qué hacen; los rankea con las mismas reglas. Si anotas el aumento en
  `backend/data/mayhem_augments.json` ya no tienes que marcar sus etiquetas otra vez.

## El popup de invocadores
Se abre con el **botón ⏱ de abajo a la derecha** o con la tecla **I**, desde cualquiera de las dos
vistas, y se cierra con Esc. No es una pestaña a propósito: esto se mira de reojo mientras juegas,
y tener que salir de la build para verlo no servía. Cerrado, el botón lleva un contador con
cuántos relojes van corriendo.

Dentro, una línea por jugador (los enemigos primero, que son los que hay que vigilar) con sus
hechizos y lo que les queda. **Toca el hechizo cuando lo veas lanzarse** y empieza la cuenta; si lo
marcaste tarde, tócalo otra vez y salen `−5s` / `+5s` / `reiniciar` / `borrar`. La estrellita de
cada fila marca a quien lleve Perspicacia Cósmica.

El reparto es importante, y la vista lo dice en pantalla:

- **Quién lleva qué** lo publica el cliente: en partida los lee del Live Client y en selección de
  campeón ya sabe los de tu equipo.
- **Cuánto dura cada uno** sale de la ficha del parche, menos la aceleración que la app te puede
  ver: si alguien compra las Botas Jonias de la Lucidez (+10), su Destello pasa de 300 a 273 s
  solo, porque el cliente ya dice qué lleva puesto. El tiempo del que parte se ve pasando el ratón
  por encima. Perspicacia Cósmica (+18) **no** se puede ver de los demás, así que es la estrellita
  que marcas tú si la deduces.
- **Cuándo lo lanzó no lo dice ninguna API**, ni de los enemigos ni de los tuyos. Eso lo pones tú
  con un clic al verlo: la app no averigua nada que no hayas visto, solo lleva la cuenta.

Los tiempos se guardan en el reloj de la PARTIDA, no en el del computador: puedes recargar la
página, abrirla en el celular o reiniciar el backend sin perderlos ni descuadrarlos. Al terminar
la partida se borran solos.

## Qué ves en Análisis de partidas
Una lista de tus últimas partidas y, para cada una, por qué se decidió:

- **El veredicto**: una frase con el factor que más pesó y su número
  ("Se perdió sobre todo por cambios: tu equipo hizo 23 bajas y encajó 41").
- **Lo que se midió**: cada factor con su barra y su cifra — cambios, oro, daño repartido, quién
  aguantó, curación y escudos a aliados, tus muertes contra las del resto de tu equipo, tu parte
  del daño, cuánto daño sacaste por oro gastado, si las resistencias que compraste eran las que
  pedía el daño que te hicieron de verdad, qué huecos dejó cada build y el ritmo de compras.
- **El marcador completo** de los diez, con sus ítems finales, y los totales de los dos equipos.
- **Tus ítems al final**, juzgados por el mismo motor de la build pero ya contra los ítems
  finales que el rival terminó llevando.

El resumen es correlación, no demostración: la app no ve las peleas ni la posición. Por eso cada
punto va con su número y la tarjeta lo dice.

### Partidas sin análisis
El análisis necesita el marcador final, que la app baja del historial del propio cliente (el mismo
GET de solo lectura con el que ya completaba el victoria/derrota). Hay dos casos en los que no lo
puede conseguir y la partida sale etiquetada **sin análisis**:

- se jugó antes de esta versión, o el cliente ya no la tiene en su historial reciente;
- se guardó sin el identificador del cliente, porque la app arrancó con la partida empezada.

Las compras de esas partidas sí están guardadas y se siguen viendo.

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