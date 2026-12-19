"""Por que se gano o se perdio: el analisis de una partida ya terminada.

Cruza tres cosas que la app ya tenia por separado:
  - el marcador final del cliente (`postgame.PostGame`): bajas, oro, dano hecho y recibido;
  - el historico de compras de esa partida (`games.sqlite`): que compro cada uno y en que minuto;
  - el MISMO motor que recomienda la build, puntuando ahora los items FINALES contra el equipo
    rival con los items FINALES que ese equipo termino llevando.

Lo ultimo es lo que hace que el resumen diga algo que no dice el marcador del cliente: no solo
"murieron mas", sino "nadie compro anticuracion contra Soraka y Aatrox".

Honestidad: esto son correlaciones medidas sobre el marcador, no una demostracion. La app no ve
las peleas, ni la posicion, ni si se acertaron las habilidades. Cada factor lleva su numero para
que se pueda discutir, y los textos no afirman causa.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..postgame import Line, PostGame, Totals, totals
from ..static_data import MAP_LABELS, Item, StaticData
from .match import ARAM_QUEUES, RIFT_QUEUES, Player
from .priors import Priors
from .profiles import ARCHETYPE_LABELS, FRONTLINE, archetype_of
from .recommender import profile_out, situation
from .review import review_purchases
from .scoring import MODE_LABELS, candidates, normalize_mode
from .synergy import build_gaps

# Un factor por debajo de esto no se cuenta ni a favor ni en contra: es ruido.
MIN_IMPACT = 0.15
# Desde aqui el dano de un equipo es claramente de un tipo y vale la pena hablar de resistencias.
LOPSIDED = 0.6
# Resistencias compradas por debajo de esto = practicamente ninguna.
SOME_RESISTS = 40.0
# Cuanto se puede desviar el reparto armadura/RM de lo que pedia el dano enemigo antes de que
# cuente como error de compra.
MIX_OFF = 0.35
MIX_OK = 0.2


def map_of(queue: int | None, game_mode: str | None) -> str:
    """En que mapa se jugo. Decide la tienda con la que se juzgan los items y si valen los
    multiplicadores de ARAM."""
    if queue in RIFT_QUEUES or game_mode in ("CLASSIC", "PRACTICETOOL"):
        return "rift"
    if queue in ARAM_QUEUES or game_mode in ("ARAM", "KIWI"):
        return "aram"
    return "aram"


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, x))


def _mil(n: float) -> str:
    """12400 -> "12,4k". Con coma decimal, que es como se escribe aca."""
    if abs(n) < 1000:
        return str(round(n))
    return f"{n / 1000:.1f}k".replace(".", ",")


def _pct(x: float) -> str:
    return f"{round(x * 100)} %"


def _mmss(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


@dataclass(frozen=True)
class Factor:
    """Una cosa medible que fue a favor o en contra, con el numero que lo sostiene."""

    key: str
    title: str
    detail: str
    impact: float   # -1..1; positivo = a favor del resultado de tu equipo
    scope: str      # equipo | tu | build
    # Como se nombra DENTRO de la frase del titular ("Se ganó sobre todo por ..."). Hace falta
    # porque hay factores que cambian de sentido: "se ganó por tus muertes" dice justo lo
    # contrario de lo que mide cuando moriste MENOS que tu equipo.
    phrase: str = ""

    def out(self) -> dict:
        lado = "neutro" if abs(self.impact) < MIN_IMPACT else (
            "pro" if self.impact > 0 else "contra")
        return {"key": self.key, "title": self.title, "detail": self.detail,
                "impact": round(self.impact, 2), "scope": self.scope, "side": lado}


# --- factores de equipo (salen del marcador final) ---

def _kills(mi: Totals, su: Totals) -> Factor | None:
    total = mi.kills + su.kills
    if total < 5:
        return None
    diff = mi.kills - su.kills
    return Factor("kills", "Cambios", phrase="los cambios",
                  impact=_clamp(2.0 * diff / total), scope="equipo",
                  detail=f"Tu equipo hizo {mi.kills} bajas y encajó {su.kills}. "
                         f"Cada muerte es tiempo de respawn sin poder volver a la pelea.")


def _gold(mi: Totals, su: Totals) -> Factor | None:
    diff = mi.gold - su.gold
    if abs(diff) < 2000:
        return None
    mas = "más" if diff > 0 else "menos"
    return Factor("gold", "Oro", phrase="la diferencia de oro",
                  impact=_clamp(diff / 15000), scope="equipo",
                  detail=f"Terminaron con {_mil(abs(diff))} de oro {mas} que el rival "
                         f"({_mil(mi.gold)} contra {_mil(su.gold)}).")


def _damage(mi: Totals, su: Totals) -> Factor | None:
    total = mi.damage + su.damage
    if total <= 0:
        return None
    share = mi.damage / total
    return Factor("damage", "Daño repartido", phrase="el daño repartido",
                  impact=_clamp(4.0 * (share - 0.5)), scope="equipo",
                  detail=f"Tu equipo repartió el {_pct(share)} del daño a campeones de la partida "
                         f"({_mil(mi.damage)} contra {_mil(su.damage)}).")


def _frontline(mi: Totals, su: Totals) -> Factor | None:
    """Quien aguanto: el dano que cada equipo se comio con resistencias y escudos."""
    total = mi.mitigated + su.mitigated
    if total <= 0:
        return None
    share = mi.mitigated / total
    if abs(share - 0.5) < 0.08:
        return None
    quien = "Tu equipo" if share > 0.5 else "El rival"
    return Factor("frontline", "Primera línea", phrase="quién aguantó la pelea",
                  impact=_clamp(2.5 * (share - 0.5)), scope="equipo",
                  detail=f"{quien} bloqueó más daño con resistencias y escudos: "
                         f"{_mil(mi.mitigated)} contra {_mil(su.mitigated)}. "
                         f"Es la señal de quién tenía con qué entrar a la pelea.")


def _support(mi: Totals, su: Totals) -> Factor | None:
    """Curacion y escudos a ALIADOS. Solo si el cliente publica el dato (no siempre lo hace)."""
    if mi.heal_allies + mi.shielded + su.heal_allies + su.shielded <= 0:
        return None
    mio, suyo = mi.heal_allies + mi.shielded, su.heal_allies + su.shielded
    total = mio + suyo
    if total <= 0:
        return None
    share = mio / total
    if abs(share - 0.5) < 0.12:
        return None
    quien = "Tu equipo" if share > 0.5 else "El rival"
    return Factor("support", "Curación y escudos", phrase="la curación y los escudos",
                  impact=_clamp(1.6 * (share - 0.5)), scope="equipo",
                  detail=f"{quien} sostuvo más a los suyos: {_mil(mio)} de curación y escudos a "
                         f"aliados contra {_mil(suyo)}.")


# --- factores tuyos ---

# Comparar a un tanque con un tirador no dice nada: el tanque SIEMPRE va a sacar menos dano por
# oro y menos parte del dano del equipo, y entonces el analisis culpa al que aguanto. Asi que el
# punto de comparacion son los jugadores del mismo papel, de los dos equipos.
SUPPORTING = FRONTLINE | {"enchanter"}


def _archetype(static: StaticData, champion: str) -> str:
    c = static.champions.get(champion)
    return archetype_of(c, static) if c is not None else ""


def _role(static: StaticData, champion: str) -> str:
    c = static.champions.get(champion)
    if c is None:
        return "dano"
    return "linea" if archetype_of(c, static) in SUPPORTING else "dano"


def _share(ln: Line, mine: Line, mi_dmg: int, su_dmg: int) -> float:
    """La parte del dano de SU PROPIO equipo: asi se comparan jugadores de partidas desparejas."""
    base = mi_dmg if ln.team == mine.team else su_dmg
    return ln.damage / base if base > 0 else 0.0


def _your_deaths(mine: Line, equipo: list[Line]) -> Factor | None:
    otros = [ln for ln in equipo if ln is not mine]
    if not otros:
        return None
    media = sum(ln.deaths for ln in otros) / len(otros)
    diff = mine.deaths - media
    if abs(diff) < 2:
        return None
    return Factor("your_deaths", "Tus muertes", scope="tu", impact=_clamp(-diff / 6),
                  phrase="lo poco que moriste" if diff < 0 else "tus muertes",
                  detail=f"Moriste {mine.deaths} veces; el resto de tu equipo murió "
                         f"{media:.1f} de media.")


def _your_damage(static: StaticData, mine: Line, todos: list[Line], mi_dmg: int,
                 su_dmg: int) -> Factor | None:
    """Tu parte del daño de tu equipo, contra la de los campeones del MISMO arquetipo.

    Mismo criterio que `_your_gold_use` y por el mismo motivo: comparar el 12 % de un Sion con el
    23 % de unos luchadores lo marcaba "en contra" por hacer exactamente su trabajo. Si no hay dos
    campeones de su tipo en la partida, no hay comparación justa y no se dice nada; lo del tanque
    ya lo cuentan "Primera línea" y "Tus muertes".
    """
    arquetipo = _archetype(static, mine.champion)
    pares = [ln for ln in todos
             if ln is not mine and _archetype(static, ln.champion) == arquetipo]
    if mi_dmg <= 0 or len(pares) < 2:
        return None
    mio = _share(mine, mine, mi_dmg, su_dmg)
    media = sum(_share(p, mine, mi_dmg, su_dmg) for p in pares) / len(pares)
    if abs(mio - media) < 0.05:
        return None
    comoyo = ARCHETYPE_LABELS.get(arquetipo, "campeones").lower()
    return Factor("your_damage", "Tu daño", phrase="tu parte del daño",
                  impact=_clamp(3.0 * (mio - media)), scope="tu",
                  detail=f"Hiciste el {_pct(mio)} del daño a campeones de tu equipo "
                         f"({_mil(mine.damage)}); los otros {len(pares)} de tipo {comoyo} "
                         f"hicieron el {_pct(media)} del de los suyos.")


def _your_gold_use(static: StaticData, mine: Line, todos: list[Line]) -> Factor | None:
    """Daño a campeones por oro gastado, contra campeones del MISMO arquetipo.

    Solo para los que están ahí para hacer daño, y solo contra su propio arquetipo. Las dos
    restricciones salen de equivocarse dos veces con esto:
    - comparando contra los diez, un tanque siempre "rendía un 46 % menos" por hacer su trabajo;
    - midiéndole al tanque el daño bloqueado en vez del daño, pasaba a "un 278 % más" porque se
      comparaba contra luchadores, que no compran resistencias.
    Un tanque no tiene con quién compararse en una partida de diez, y entonces lo honesto es no
    decir nada: lo suyo ya lo cuentan "Primera línea" y "Tus muertes", que sí son comparaciones
    justas. Por eso se exige el mismo arquetipo y al menos dos iguales.
    """
    if mine.gold_spent <= 0 or _role(static, mine.champion) != "dano":
        return None
    arquetipo = _archetype(static, mine.champion)
    pares = [ln for ln in todos
             if ln is not mine and ln.gold_spent > 0 and _archetype(static, ln.champion) == arquetipo]
    if len(pares) < 2:
        return None
    media = sum(ln.damage / ln.gold_spent for ln in pares) / len(pares)
    mio = mine.damage / mine.gold_spent
    if media <= 0 or abs(mio - media) / media < 0.2:
        return None
    rel = mio / media - 1
    mas = "más" if rel > 0 else "menos"
    comoyo = ARCHETYPE_LABELS.get(arquetipo, "campeones").lower()
    return Factor("gold_use", "Rendimiento del oro", phrase="lo que rindió tu oro",
                  impact=_clamp(1.0 * rel), scope="tu",
                  detail=f"Cada 1000 de oro que gastaste se convirtieron en {_mil(mio * 1000)} de "
                         f"daño a campeones, un {_pct(abs(rel))} {mas} que los otros "
                         f"{len(pares)} de tipo {comoyo} de la partida.")


# --- factores de build (aqui entra el motor) ---

def _resists(static: StaticData, mine: Line, su: Totals, ciego: bool) -> Factor | None:
    """Si las resistencias que compraste eran las que pedia el dano que te hicieron DE VERDAD.

    `ciego` = la build lleva algun item que el motor no tiene fichado (los de 6000 de oro de
    Mayhem, que Data Dragon marca comprables en el mapa 12 pero quedan fuera del pool). Sin sus
    stats no se puede afirmar "terminaste sin resistencias": podrian estar justo ahi.
    """
    if ciego:
        return None
    items = [static.items[i] for i in mine.items if i in static.items]
    armor = sum(i.stats.get("armor", 0.0) for i in items)
    mr = sum(i.stats.get("mr", 0.0) for i in items)
    phys = su.physical_share
    if armor + mr < SOME_RESISTS:
        if max(phys, 1 - phys) < LOPSIDED:
            return None
        tipo = "físico" if phys > 0.5 else "mágico"
        return Factor("resists", "Resistencias", impact=-0.3, scope="build",
                      detail=f"El {_pct(max(phys, 1 - phys))} del daño del equipo rival fue "
                             f"{tipo} y terminaste sin resistencias que lo frenaran "
                             f"({round(armor)} de armadura, {round(mr)} de resistencia mágica).")
    real_mr = mr / (armor + mr)
    pide_mr = 1 - phys
    desvio = real_mr - pide_mr
    detalle = (f"El daño del rival fue {_pct(phys)} físico y {_pct(1 - phys)} mágico, y compraste "
               f"{round(armor)} de armadura y {round(mr)} de resistencia mágica.")
    if abs(desvio) >= MIX_OFF:
        sobra = "resistencia mágica" if desvio > 0 else "armadura"
        return Factor("resists", "Resistencias", impact=-0.45, scope="build",
                      detail=f"{detalle} Compraste de más en {sobra}.")
    if abs(desvio) <= MIX_OK:
        return Factor("resists", "Resistencias", impact=0.35, scope="build",
                      detail=f"{detalle} El reparto fue el que pedía la partida.")
    return None


def _primero(huecos: list[str], n: int = 2) -> str:
    """Los huecos mas urgentes, en una frase. La lista entera va en `build.gaps` para la UI:
    meter siete huecos en el resumen lo vuelve ilegible y ninguno se queda con el peso."""
    if len(huecos) <= n:
        return " · ".join(huecos)
    resto = len(huecos) - n
    return f"{' · '.join(huecos[:n])} (y {resto} más)"


def _gaps(nuestros: list[str], suyos: list[str]) -> Factor | None:
    """Lo que cada equipo NUNCA cubrio contra el otro, con el mismo criterio que la build en vivo.

    Lo que pesa no es cuantos huecos hay sino la DIFERENCIA: los dos equipos dejan
    huecos casi siempre, y lo que dice algo es quien dejo menos.
    """
    if not nuestros and not suyos:
        return None
    if nuestros and not suyos:
        return Factor("gaps", "Huecos de la build", phrase="lo que no cubrió tu build",
                      impact=-0.6, scope="build",
                      detail=f"A las builds de tu equipo les faltó {_primero(nuestros)}, y el "
                             f"rival cubrió todo lo que ustedes pedían.")
    if suyos and not nuestros:
        return Factor("gaps", "Huecos de la build", phrase="lo que el rival no cubrió",
                      impact=0.5, scope="build",
                      detail=f"Ustedes cubrieron todo lo que pedía el rival, y a él le faltó "
                             f"{_primero(suyos)}.")
    diff = len(suyos) - len(nuestros)
    frase = ("lo que el rival no cubrió" if diff > 0 else "lo que no cubrió tu build")
    quien = ("Dejaron menos huecos que el rival" if diff > 0 else
             "El rival dejó menos huecos que ustedes" if diff < 0 else
             "Los dos equipos dejaron los mismos huecos")
    return Factor("gaps", "Huecos de la build", phrase=frase, impact=_clamp(0.25 * diff),
                  scope="build",
                  detail=f"{quien} ({len(nuestros)} contra {len(suyos)}). A ustedes les faltó "
                         f"{_primero(nuestros)}; a ellos, {_primero(suyos)}.")


def _build_quality(revision: list[dict], sin_juzgar: int = 0) -> Factor | None:
    """Cuantos de tus items finales habria comprado el motor contra ese equipo."""
    if not revision:
        return None
    malos = [r for r in revision if r["verdict"] == "mejorable"]
    buenos = [r for r in revision if r["verdict"] == "buena"]
    n = len(revision)
    # Los items que el motor no tiene fichados no se pueden juzgar, pero tampoco se pueden callar:
    # si no, "de tus 5 items" seria mentira en una build de 6.
    aparte = ("" if not sin_juzgar else
              " (hay otro que el motor no tiene fichado)" if sin_juzgar == 1 else
              f" (hay otros {sin_juzgar} que el motor no tiene fichados)")
    if malos:
        nombres = ", ".join(str(r["name"]) for r in malos[:3])
        verbo = "no es el que el motor habría comprado" if len(malos) == 1 else (
            "no son los que el motor habría comprado")
        return Factor("build_quality", "Tu build", phrase="tu build",
                      impact=_clamp(-0.8 * len(malos) / n), scope="build",
                      detail=f"De tus {n} ítems juzgados, {len(malos)} {verbo} contra ese "
                             f"equipo: {nombres}.{aparte}")
    if len(buenos) >= max(2, n - 1):
        plural = "Los" if n > 1 else "El"
        return Factor("build_quality", "Tu build", phrase="tu build", impact=0.4, scope="build",
                      detail=f"{plural} {n} ítems que compraste estaban entre los que el motor "
                             f"recomienda contra ese equipo.{aparte}")
    return None


def _pace(static: StaticData, purchases: list[dict], from_start: bool) -> Factor | None:
    """Cuando llego tu segundo item completo, contra cuando llegaron los del rival.

    Solo si el historico empezo con la partida: si la app entro a mitad, las primeras compras
    salen todas con la misma hora y el ritmo seria mentira.
    """
    if not from_start:
        return None

    def finales(filas: list[dict]) -> dict[str, list[float]]:
        por_jugador: dict[str, list[float]] = {}
        for row in filas:
            ref = static.refs.get(int(row["item"]))
            it = static.items.get(int(row["item"]))
            if ref is None or not ref.is_final or (it is not None and it.is_boots):
                continue
            por_jugador.setdefault(str(row["pid"]), []).append(float(row["at"]))
        return {pid: sorted(t) for pid, t in por_jugador.items()}

    mios = finales([r for r in purchases if r["side"] == "me"])
    suyos = finales([r for r in purchases if r["side"] == "enemy"])
    mi_lista = next(iter(mios.values()), [])
    n = 2
    if len(mi_lista) < n:
        return None
    rivales = [t[n - 1] for t in suyos.values() if len(t) >= n]
    if len(rivales) < 3:
        return None
    mio, suyo = mi_lista[n - 1], sum(rivales) / len(rivales)
    diff = suyo - mio   # positivo = llegaste antes
    if abs(diff) < 45:
        return None
    antes = "antes" if diff > 0 else "después"
    return Factor("pace", "Ritmo de compras", phrase="el ritmo de compras",
                  impact=_clamp(diff / 240), scope="build",
                  detail=f"Tu segundo ítem completo llegó en el minuto {_mmss(mio)} y el del "
                         f"enemigo medio en el {_mmss(suyo)}: {_mmss(abs(diff))} {antes}.")


# --- resumen ---

CAVEAT = ("Son correlaciones medidas sobre el marcador final y sobre las compras, no una "
          "demostración: la app no ve las peleas ni la posición. Cada punto lleva su número "
          "para que se pueda discutir.")


def _summary(win: bool | None, factores: list[Factor]) -> tuple[str, list[str]]:
    contra = sorted([f for f in factores if f.impact <= -MIN_IMPACT], key=lambda f: f.impact)
    favor = sorted([f for f in factores if f.impact >= MIN_IMPACT], key=lambda f: -f.impact)
    if win is None:
        cabeza = "El cliente todavía no reportó el resultado de esta partida."
        cuerpo = [f.detail for f in (contra + favor)[:3]]
        return cabeza, cuerpo
    decisivos = favor if win else contra
    otros = contra if win else favor
    if not decisivos:
        cabeza = ("Ganaron sin que nada destacara en el marcador." if win
                  else "Perdieron sin que nada destacara en el marcador: estuvo pareja.")
        return cabeza, [f.detail for f in otros[:2]]
    verbo = "Se ganó" if win else "Se perdió"
    primero = decisivos[0]
    cabeza = f"{verbo} sobre todo por {primero.phrase or primero.title.lower()}. {primero.detail}"
    cuerpo = [f.detail for f in decisivos[1:3]]
    if otros:
        # `otros` es lo que empujaba para el otro lado: en una victoria, lo que jugaba en contra.
        contrapeso = "En contra jugó:" if win else "A favor jugó:"
        cuerpo.append(f"{contrapeso} {otros[0].detail[0].lower()}{otros[0].detail[1:]}")
    return cabeza, cuerpo


# --- armado ---

def _player_out(static: StaticData, ln: Line, mine: Line, team_damage: int) -> dict:
    c = static.champions.get(ln.champion)
    items = []
    for iid in ln.items:
        ref = static.refs.get(iid)
        if ref is None or ref.is_consumable:
            continue
        items.append({"id": ref.id, "name": ref.name, "image": ref.image, "gold": ref.gold,
                      "isComponent": not ref.is_final})
    return {"champion": ln.champion, "championName": c.name if c else (ln.champion or "?"),
            "image": c.image if c else "",
            "archetypeLabel": ARCHETYPE_LABELS[archetype_of(c, static)] if c else "",
            "side": "ally" if ln.team == mine.team else "enemy", "isMe": ln is mine,
            "name": ln.name, "win": ln.win,
            "kills": ln.kills, "deaths": ln.deaths, "assists": ln.assists, "level": ln.level,
            "gold": ln.gold, "damage": ln.damage, "taken": ln.taken, "mitigated": ln.mitigated,
            "heal": ln.heal, "healAllies": ln.heal_allies, "shielded": ln.shielded,
            "cc": round(ln.cc), "minions": ln.minions,
            "damageShare": round(ln.damage / team_damage, 3) if team_damage > 0 else 0.0,
            "items": items}


def _totals_out(t: Totals) -> dict:
    return {"kills": t.kills, "deaths": t.deaths, "assists": t.assists, "gold": t.gold,
            "damage": t.damage, "taken": t.taken, "mitigated": t.mitigated, "heal": t.heal,
            "healAllies": t.heal_allies, "shielded": t.shielded, "cc": round(t.cc),
            "physicalShare": round(t.physical_share, 2), "size": t.size}


def unsupported(reason: str) -> dict:
    return {"supported": False, "reason": reason}


def analyze(static: StaticData, game: dict, pg: PostGame, priors: Priors | None = None) -> dict:
    """El analisis completo de una partida terminada, listo para la UI.

    `game` es lo que guarda `History.game()` (participantes y compras); `pg`, el marcador final.
    """
    mapa = map_of(pg.queue if pg.queue is not None else game.get("queue"),
                  pg.game_mode or game.get("gameMode"))
    mine = pg.mine(game.get("myChampion"), game.get("myPid"))
    if mine is None:
        return unsupported("El marcador final no trae tu fila: no puedo saber cuál de los diez "
                           "eras tú.")
    equipo, rival = pg.sides(mine)
    mi, su = totals(equipo), totals(rival)
    factores: list[Factor] = [f for f in (
        _kills(mi, su), _gold(mi, su), _damage(mi, su), _frontline(mi, su),
        _support(mi, su), _your_deaths(mine, equipo),
        _your_damage(static, mine, list(pg.lines), mi.damage, su.damage),
        _your_gold_use(static, mine, list(pg.lines)),
    ) if f is not None]

    # El motor: los items FINALES de todos, contra el equipo rival tal como termino.
    revision: list[dict] = []
    mis_huecos: list[str] = []
    sus_huecos: list[str] = []
    enemy_profile: dict | None = None
    # Items TERMINADOS que el motor no tiene en su pool: los de modo de 6 cifras (Ultrahidra,
    # Sombrero de Wooglet...), que en Mayhem SI salen en la tienda. Se nombran en vez de
    # desaparecer, y apagan los factores que dependerian de unas stats que no tenemos.
    # `is_final` es lo que hace la diferencia: una pieza suelta al terminar (una Daga, un Pico) no
    # es un punto ciego, es una compra a medias, y el motor la ignora igual que en la vista en
    # vivo. Sin ese filtro casi ninguna build pasaba limpia y el factor de resistencias se
    # callaba siempre.
    fuera = [ref.name for i in mine.items
             if (ref := static.refs.get(i)) is not None and ref.is_final
             and not ref.is_consumable and i not in static.items]
    if mine.champion in static.champions:
        def jugadores(lineas: list[Line]) -> list[Player]:
            return [Player(ln.champion, tuple(ln.items)) for ln in lineas
                    if ln.champion in static.champions]

        yo = Player(mine.champion, tuple(mine.items))
        aliados = jugadores([ln for ln in equipo if ln is not mine])
        enemigos = jugadores(rival)
        s = situation(static, yo, aliados, enemigos, normalize_mode(game.get("modeChosen")),
                      priors, map_key=mapa)
        ctx = s.context()
        pool = candidates(ctx)
        revision = review_purchases(ctx, s.owned_main + s.owned_boots, pool)
        enemy_profile = profile_out(s.enemy, True)
        nuestros_items: list[Item] = [static.items[i] for ln in equipo for i in ln.items
                                      if i in static.items]
        mis_huecos = build_gaps(ctx, nuestros_items)
        # El mismo calculo del otro lado: hace falta un contexto con los equipos cambiados, asi
        # que se toma como "ellos" al rival que mas dano hizo.
        punta = max(rival, key=lambda ln: ln.damage, default=None)
        if punta is not None and punta.champion in static.champions:
            os_ = situation(static, Player(punta.champion, tuple(punta.items)),
                            jugadores([ln for ln in rival if ln is not punta]),
                            jugadores(equipo), None, priors, map_key=mapa)
            sus_items = [static.items[i] for ln in rival for i in ln.items if i in static.items]
            sus_huecos = build_gaps(os_.context(), sus_items)
        factores += [f for f in (_resists(static, mine, su, bool(fuera)),
                                 _gaps(mis_huecos, sus_huecos),
                                 _build_quality(revision, len(fuera)),
                                 _pace(static, game.get("purchases") or [],
                                       bool(game.get("fromStart")))) if f is not None]

    factores.sort(key=lambda f: -abs(f.impact))
    win = mine.win if any(ln.win for ln in pg.lines) else game.get("win")
    cabeza, cuerpo = _summary(win, factores)
    modo = normalize_mode(game.get("modeChosen"))
    return {
        "supported": True,
        "gameId": pg.game_id,
        "win": win,
        "durationSec": pg.duration,
        "duration": _mmss(pg.duration),
        "gameMode": pg.game_mode or game.get("gameMode"),
        "mapKey": mapa,
        "mapLabel": MAP_LABELS[mapa],
        "queue": pg.queue if pg.queue is not None else game.get("queue"),
        "startedAt": game.get("startedAt"),
        "modeChosen": modo,
        "modeLabel": MODE_LABELS[modo] if modo else None,
        "fromStart": bool(game.get("fromStart")),
        "headline": cabeza,
        "summary": cuerpo,
        "caveat": CAVEAT,
        "factors": [f.out() for f in factores],
        "teams": {"mine": _totals_out(mi), "theirs": _totals_out(su)},
        "players": sorted(
            (_player_out(static, ln, mine, mi.damage if ln.team == mine.team else su.damage)
             for ln in pg.lines),
            key=lambda p: (p["side"] != "ally", not p["isMe"], -int(p["damage"]))),
        "build": {"items": revision, "gaps": mis_huecos, "theirGaps": sus_huecos,
                  "unknown": fuera},
        "enemyProfile": enemy_profile,
    }
