# Backtesting: ¿la build recomendada gana más?

La fase 1 recomienda con reglas escritas a mano. Esto mide si esas reglas aciertan, comparando
partidas reales de ARAM: **winrate de los jugadores cuya build final coincide en ≥4 de 6 ítems
con la recomendación, contra el winrate de los demás**.

## La pregunta exacta

Para cada participante de cada partida de la base (`/cache/stats.sqlite`, que llena el servicio
`crawler` de la fase 2):

1. Se reconstruye el estado al inicio: su campeón, sus 4 aliados y los 5 enemigos.
2. Se le pide al motor la **Opción A** con el objetivo que le corresponde (`suggestedMode`), sin
   mirar nada de lo que pasó en la partida.
3. Se compara ese conjunto de 6 ítems (5 + botas) con los 6 que terminó teniendo.
4. `coincidencias = |recomendados ∩ finales|`. El grupo "sigue la recomendación" es `coincidencias >= 4`.

Resultado: dos winrates, su diferencia, y el intervalo de confianza del 95 % de la diferencia.

## Por qué el número no se puede leer como "la app te hace ganar"

Hay que decirlo en el mismo renglón que el resultado, porque si no el número engaña:

- **No es causal.** Quien arma la build "estándar" suele ser quien va ganando: con oro de sobra
  completas 6 ítems, y perdiendo 4-20 no llegas. Parte de la diferencia es *ganar → build completa*,
  no *build completa → ganar*.
- **Sesgo de duración.** Las partidas cortas tienen builds incompletas. Hay que reportar también
  la diferencia **controlando por duración** (solo partidas de 15-25 min, por ejemplo) o por
  número de ítems completados.
- **El motor conoce los ítems finales del enemigo, el jugador no.** Al reconstruir la
  recomendación se usan los campeones enemigos (eso sí es visible desde el minuto 0) pero
  **nunca** sus ítems finales, porque eso sería hacer trampa.
- **Las reglas y los datos se tocan.** Los priors de SQLite salen de las mismas partidas que se
  están midiendo. Por eso el comando corre **con las reglas solas** por defecto: así no hay fuga.
  `--with-priors` existe para comparar, pero ese número está inflado y no sirve como evidencia
  (para que sirviera habría que calcular los priors solo con partidas anteriores a un corte de
  fecha, y eso todavía no está implementado).
- **Muestra pequeña.** Con una clave personal (20 req/s, 100 req/2 min) juntar decenas de miles de
  partidas toma días. Debajo de ~2000 participantes por campeón el intervalo de confianza es tan
  ancho que no dice nada; conviene reportar el agregado y solo los campeones con muestra suficiente.

## Cómo correrlo

Requiere la fase 2 andando (`RIOT_API_KEY` en el `.env` y el perfil `stats` levantado al menos una vez
para tener partidas en `/cache/stats.sqlite`):

```bash
docker compose --profile stats up -d crawler      # junta partidas (se puede dejar corriendo)
docker compose run --rm --no-deps crawler python -m app.stats.backtest --per-champion
```

Imprime la tabla en Markdown por stdout: pégala en la sección **Resultados** de este archivo.

Opciones:

| Opción | Para qué |
|---|---|
| `--match N` | umbral de coincidencias sobre 6 (4 por defecto) |
| `--duration 900-1500` | solo partidas en ese rango de segundos, para el sesgo de duración |
| `--mode tank\|damage` | forzar un objetivo en vez del que sugiere el motor |
| `--champion Jinx` | un campeón concreto |
| `--per-champion` | además, la tabla por campeón |
| `--min-matches N` | muestra mínima para que un campeón salga en esa tabla (100 por defecto) |
| `--with-priors` | incluir los priors de SQLite (ojo: hay fuga, ver arriba) |

## Resultados

_Pendiente: no hay partidas en la base todavía. Corre el `crawler` y después el comando de arriba._

| Grupo | Participantes | Winrate | Δ vs. el resto | IC 95 % |
|---|---|---|---|---|
| Coincide ≥4/6 | — | — | — | — |
| El resto | — | — | — | — |

## Qué hacer con el resultado

- **Δ positiva y fuera del IC**: las reglas aportan. Vale subir el peso de los priors.
- **Δ ~0**: las reglas están empatando con lo que la gente ya hace. Toca mirar por campeón cuáles
  fallan (`--per-champion`).
- **Δ negativa**: alguna regla está empujando ítems malos. Revisa primero las de mayor peso en
  `scoring.py` (`EFFECT_COUNTERS`) y los arquetipos de `champion_overrides.json`.
