# El nombre de la app

Estado: **decidido**. La app se llama **Helpide Legends** desde que dejó de ser solo de ARAM y
pasó a entender también la Grieta del Invocador. Antes del cambio de alcance se llamó
*Helpide Aram* durante unas horas, y antes *ARAM Counter Builder*. Lo de abajo es el análisis que llevó ahí y queda como registro; el único
punto que seguía abierto (el volumen de caché) está resuelto: `docker-compose.yml` declara
`cache` y `ollama` con `name:` fijo (`aram-counter_cache`, `aram-counter_ollama`), así que
renombrar el proyecto de compose ya NO mueve los datos.

El histórico: hasta ese momento la app se llamaba *ARAM Counter Builder* / *ARAM Counter* en todas
partes.

## Qué hace la app, en una frase

Lee tu partida de **ARAM** o **ARAM: Caos (Mayhem)** en vivo y te dice **qué comprar**: la build
completa, el próximo ítem, por qué conviene contra ese equipo y qué tan buena fue cada compra que
ya hiciste.

## ¿Sirve el nombre actual?

**No del todo.** Problemas concretos, de más grave a menos:

1. **"Counter" apunta a lo secundario.** Contrarrestar al enemigo es *una parte* del criterio; las
   otras son tu campeón y sus escalados, tus ítems ya comprados y tu objetivo (aguantar o hacer
   daño). Quien lee "counter" espera una tabla de *counter-picks* de campeones, que es justo lo que
   la app **no** hace (el ranking de la banca es un extra chico).
2. **"Builder" promete un editor.** Suena a herramienta donde tú armas y guardas builds. Aquí la
   build la calcula el motor y tú la lees; lo que tú eliges es el objetivo.
3. **No dice que es en vivo**, que es la diferencia real contra una página de builds: lee la partida
   mientras juegas.
4. **Caos / Mayhem no aparece**, y es la mitad de las partidas del usuario.
5. Dos nombres en circulación: *ARAM Counter Builder* (repo, CLAUDE.md, FastAPI) y *ARAM Counter*
   (barra superior, README, `package.json`). Conviene quedarse con uno.

Lo que **sí** está bien: empieza por "ARAM", que ubica a cualquiera en dos letras, y es corto.

## Criterios para el nombre nuevo

- Que diga **ARAM** (incluido Caos) y que diga **build/compra**, no "counter".
- Que insinúe **en vivo**: la app te acompaña mientras juegas.
- Corto para la barra superior (≤ 18 caracteres se lee bien en una pantalla secundaria o celular).
- En español, porque la UI es en español, pero sin tildes en identificadores técnicos
  (contenedores, paquetes, carpeta del repo).
- Que no suene a herramienta prohibida: nada de "hack", "assist", "aim", "overlay".

## Propuestas

| Nombre | Lema de una línea | A favor | En contra |
| --- | --- | --- | --- |
| **ARAM Build Live** | *Tu build, calculada mientras juegas* | dice ARAM + build + en vivo; técnico y claro; `aram-build-live` queda limpio | mezcla inglés y español |
| **Build de Abismo** | *Qué comprar en ARAM y en Caos* | español, evoca el Abismo de los Lamentos (el mapa); se abrevia "Abismo" | "Abismo" solo no dice que sea de builds |
| **Tienda ARAM** | *Te dice qué comprar, compra por compra* | clarísimo: la app es sobre la tienda; corto | puede sonar a tienda de verdad (comprar algo) |
| **ARAM Compra Ya** | *El próximo ítem, siempre a la vista* | describe el uso real (mirar el próximo ítem) | imperativo, envejece raro |
| **Abismo Builder** | *Builds para ARAM y Caos* | mantiene la continuidad con el nombre actual | sigue con "Builder", que es parte del problema |

**Recomendación: `ARAM Build Live`** (visible) con el identificador técnico `aram-build-live`.
Es el único que cubre los tres ejes (ARAM + build + en vivo) y se entiende sin explicación. Si se
prefiere todo en español, la segunda es **Build de Abismo**.

Nombre largo para README y FastAPI: *ARAM Build Live — qué comprar en ARAM y ARAM: Caos, en vivo*.

## Dónde aparece el nombre hoy (orden sugerido de cambio)

De lo más barato e inofensivo a lo que rompe cosas:

1. **Texto visible** (nada se rompe):
   - `frontend/src/App.tsx` → el `<h1>` de la barra superior.
   - `frontend/index.html` → `<title>`.
   - `README.md` → título y primera línea.
   - `backend/app/main.py` → `FastAPI(title=...)` (solo sale en `/docs`).
   - `CLAUDE.md` → encabezado.
2. **Identificadores de desarrollo** (hay que reconstruir, pero no se pierde nada):
   - `frontend/package.json` + `package-lock.json` → `"name"`.
   - `docker-compose.yml` → `name:` del proyecto y el tag `image:` de backend/crawler.
     Ojo: cambiar `name:` crea contenedores nuevos; los viejos quedan parados y hay que borrarlos
     a mano (`docker compose -p aram-counter down`).
3. **Lo que toca datos** (hacer solo si de verdad molesta):
   - Carpeta del repo `ARAM_Counter_Builder` → renombrarla cambia la ruta de trabajo y, con ella,
     la carpeta de memoria de Claude Code y el recordatorio del puerto 8088.
   - El volumen de caché. Si cambia el nombre del proyecto de compose, el volumen pasa a llamarse
     distinto y se pierden `/cache/stats.sqlite` (los priors, ~5000 partidas) y
     `/cache/games.sqlite` (tu histórico). **Antes de tocar esto hay que copiar los dos archivos**
     y volverlos a montar, o declarar el volumen con `name:` externo fijo para que no dependa del
     nombre del proyecto.

## Lo que se hizo

Pasos 1 y 2 completos con el nombre **Helpide Legends**: texto visible (barra, `<title>`, README,
`FastAPI(title=...)`, CLAUDE.md), `frontend/package.json` y, en `docker-compose.yml`, el `name:`
del proyecto y el tag `image:` de backend y crawler.

Del paso 3 se hizo lo que importaba: los volúmenes `cache` y `ollama` llevan `name:` fijo
(`aram-counter_cache`, `aram-counter_ollama`), que es lo que evita la única pérdida real de datos.
Queda sin hacer, a propósito, renombrar la carpeta del repo: cambiaría la ruta de trabajo y con
ella la carpeta de memoria de Claude Code, y no se gana nada.

Al levantar la primera vez con el nombre nuevo, los contenedores viejos quedan parados y hay que
borrarlos a mano: `docker compose -p aram-counter down` (y, tras el segundo rename,
`docker compose -p helpide-aram down`).
