# Que el motor no se contradiga a sí mismo

La regla es que **ningún texto puede contradecir la recomendación de al lado**. Es la que más
veces se ha roto, y las impresiones no sirven para arreglarla: hay que contarla.

```bash
docker compose run --rm --no-deps backend python -m app.stats.contradictions
docker compose run --rm --no-deps backend python -m app.stats.contradictions --games 200 --seed 3
# para medir el código de disco sin reconstruir la imagen:
docker compose run --rm --no-deps -v "$PWD/backend:/app" backend python -m app.stats.contradictions
```

Arma builds para combinaciones aleatorias de campeones reales (con los priors de
`/cache/stats.sqlite` si están) y cuenta seis clases. La semilla se fija para que dos corridas
sean comparables.

## Qué cuenta cada clase

| clase | por qué es una contradicción |
|---|---|
| `choque_dentro_de_la_build` | dice "con X rinde menos" de dos ítems que acaba de poner juntos |
| `recomendado_con_avisos` | un ítem de la build recomendada lleva un "pero" |
| `recomienda_lo_que_criticaria` | un ítem de la build que su propio `judge()` llama "mejorable" |
| `hueco_sin_nada_que_comprar` | anuncia que falta algo y no ofrece con qué cubrirlo |
| `opcion_A_sin_sinergias` | la build abierta por defecto no explica ninguna multiplicación |
| `A_y_B_casi_iguales` | dos "opciones" que comparten 4 de 5 ítems |

## Resultados

Sobre 60 partidas sintéticas, parche 16.24.1, con priors reales:

| clase | antes | después |
|---|---:|---:|
| choque_dentro_de_la_build | 165 | 3 |
| recomendado_con_avisos | 171 | 8 |
| recomienda_lo_que_criticaria | 7 | 0 |
| hueco_sin_nada_que_comprar | 9 | 0 |
| opcion_A_sin_sinergias | 15 | 4 |
| A_y_B_casi_iguales | 57 | 0 |

(la columna "después" es con `--games 120 --seed 3`, el doble de muestra y otra semilla, para que
no sea el mismo sorteo que se usó para arreglarlas)

## Qué las causaba

1. **Llamar "choque" a los rendimientos decrecientes** (165). Que el segundo punto de AP rinda
   menos que el primero es la forma normal de una build, no un defecto, y no se puede accionar.
   Encima el porcentaje era relativo a un valor que en las botas es diminuto, así que salían
   frases como "las botas rinden un 82 % menos por llevar este ítem". Ahora `conflicts()` solo
   habla cuando hay una **causa que nombrar** (efecto repetido, penetración porcentual que se
   pisa) y exige una base mínima (`MIN_BASE`) para que el porcentaje signifique algo.

2. **Poner un pero de ELECCIÓN a un ítem que el propio motor eligió** (171). A un Tryndamere en
   Luchar le ponía "no da nada de resistencias y elegiste luchar" a los cuatro ítems de su propia
   build. Ahora `_warnings()` recibe `would_buy` y calla los peros sobre la elección en lo que
   entra en la build; los peros sobre el ÍTEM (penetración que se pisa, "multiplica y no tienes
   qué multiplicar") se siguen diciendo, porque esos son ciertos aunque el ítem sea la mejor
   opción. De paso: decía "elegiste" cuando el objetivo lo había puesto el motor, no el jugador.

3. **Anunciar un hueco imposible de cubrir** (9). "A tu build le falta un salvavidas contra el
   burst" sin nada debajo que comprarlo. Dos causas: el pool por pick rate borraba los ítems
   situacionales (son de pick rate bajo por definición: solo se compran cuando hacen falta), y
   el hueco se calculaba sin preguntarse si había algo al alcance. Ahora los ítems que responden
   a ESTE rival entran al pool con el mismo corte que usa `situational()`, y `actionable_gaps()`
   solo enseña los huecos que algún ítem alcanzable cubre.

4. **El greedy contra el juez** (7). El greedy elige cada ítem viendo solo los anteriores, así que
   la build final podía contener algo que `judge` —que sí mira la build entera— llamaría
   "mejorable". Ahora `improve()` repasa cada hueco con los otros cinco puestos, y
   `assemble_with_boots()` resuelve el huevo y la gallina de las botas iterando hasta que dejan
   de cambiar (elegirlas en el vacío ponía Punteras de Acero junto a una Cota de Espinas y luego
   el veredicto las bajaba al 3.º de 7).

5. **Dos "opciones" iguales** (57). La Opción B solo excluía el primer ítem, así que con un pool
   de ~23 ítems volvía a caer en la misma build. Ahora solo se ofrece si cambia al menos dos.

6. **Builds de tanque sin ninguna sinergia** (parte de los 15). El freno al apilamiento
   (`/= 1 + 0.35 × piezas defensivas`) se aplicaba también en Tanquear, y ahí cancelaba justo la
   multiplicación que hay que explicar: la vida y las resistencias **sí** se multiplican entre sí.
   Ahora el freno solo corre en modos de daño, que es donde apilar la quinta pieza defensiva es
   un error.

## Lo que queda, y por qué se queda

Los ~11 casos restantes son todos el mismo fenómeno: el motor junta dos ítems que traen el mismo
efecto especial (dos escudos mágicos, dos anti-autoataque) porque son los dos mejores por stats
contra ese equipo. **Eso no es un error**: contra un equipo de daño mágico, comprar los dos
mejores ítems de resistencia mágica es juego correcto, y el motor ya da por bueno que el efecto
repetido no suma (×0.15 en el counter).

Se probó desempatar a favor del que no repite (`TIE_BAND`) y no cambió nada: el motor no los
tiene empatados, los prefiere de verdad. Así que lo que se arregló fue **cómo se dice**: la nota
aparece una sola vez y explica por qué el ítem sigue valiendo ("el efecto ya lo da X: este entra
por sus stats"), en vez de dos veces y como si fuera un fallo.

`opcion_A_sin_sinergias` tampoco es una contradicción: es una ausencia. Si ningún par de la build
se multiplica, no decir nada es lo correcto; el panel del "por qué" sigue teniendo los ratios del
kit y lo que significa contra ese equipo.
