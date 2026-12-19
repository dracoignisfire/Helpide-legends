"""Por qué un ítem encaja (o no) con tu build, tus habilidades y lo que compró el enemigo.

Las tres preguntas que contesta, todas con números del modelo de `damage.py`:

1. **Sinergia entre ítems.** Cuánto MÁS vale este ítem por tener ya otro puesto. Es la
   interacción de toda la vida: lo que suman juntos menos lo que suman por separado. Si sale
   positiva se multiplican (AD con velocidad de ataque, vida con armadura); si sale negativa se
   pisan (dos penetraciones porcentuales).
2. **Sinergia con tus habilidades.** Sale de los ratios del kit (ver app/kit.py): si tu Q escala
   un 100 % con AP, un ítem de AP vale más en tus manos que en las de otro campeón.
3. **Contra ESTE equipo.** La mitigación real: cuánta armadura lleva el enemigo medio ahora
   mismo (con lo que se compró) y cuánto daño te está comiendo.

Las frases son plantillas en español porque la UI es en español, pero el NÚMERO y la decisión de
mostrar la frase salen siempre del cálculo: ninguna sinergia está escrita a mano.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..static_data import Item
from .damage import magic_mult, output, physical_mult
from .profiles import GOLD_VALUE
from .scoring import EXCLUSIVE_STATS, BuildState, Context, score_item

# Mínimos para que algo se cuente como sinergia: por debajo es ruido de redondeo y ensucia la UI.
MIN_PAIR = 0.05     # el ítem tiene que rendir un 5 % más (o menos) por el otro
# Por debajo de este valor absoluto el ítem casi no puntúa, y entonces el tanto por ciento de
# `_pair` es ruido: un cambio minúsculo sobre una base minúscula sale como un 80 %.
MIN_BASE = 0.25
MIN_NOTE = 0.15     # un ratio de habilidad por debajo del 15 % no merece una frase
# Cuando pasa menos de la mitad del daño, el enemigo está lo bastante blindado como para que
# valga avisarlo: 0.55 son unos 82 de resistencia, que es lo que da un ítem defensivo.
BLOCKED = 0.55
# Pares de stats que se multiplican en el juego. El número lo da el modelo; esto solo pone el
# por qué en palabras, y el orden importa poco porque se elige el par con más oro en juego.
_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("ad", "as", "el AD se multiplica por la velocidad de ataque"),
    ("crit", "crit_dmg", "más crítico y más daño crítico se multiplican"),
    ("ad", "crit", "el crítico multiplica todo tu AD"),
    ("as", "crit", "más golpes por segundo = más críticos"),
    ("ad", "crit_dmg", "el daño crítico escala con el AD que ya tienes"),
    ("ad", "armor_pen", "la penetración hace pasar el AD que ya tienes"),
    ("ad", "lethality", "la penetración plana hace pasar el AD que ya tienes"),
    ("ap", "magic_pen_pct", "la penetración mágica hace pasar todo tu AP"),
    ("ap", "magic_pen", "la penetración mágica hace pasar todo tu AP"),
    ("ap", "ah", "con más aceleración lanzas más veces el mismo AP"),
    ("ad", "ah", "con más aceleración repites antes las habilidades"),
    ("hp", "armor", "la vida y la armadura se multiplican entre sí"),
    ("hp", "mr", "la vida y la resistencia mágica se multiplican entre sí"),
    ("ad", "lifesteal", "robas más vida porque pegas más fuerte"),
    ("as", "lifesteal", "robas vida en cada golpe y pegas más veces"),
    ("ap", "omnivamp", "te curas con el daño de habilidad que ya haces"),
    ("ap", "hsp", "tus curaciones escalan con AP y el poder de curación las sube otra vez"),
)
# Ratios del kit -> la stat del ítem que los activa, el verbo y cómo decirlo. El texto va en
# singular/plural según cuántas habilidades usen el escalado, que es como se lee natural.
_RATIO_NOTES: tuple[tuple[str, str, str], ...] = (
    ("ap", "ap", "{slots} escala{n} un {pct} % con AP"),
    ("bonus_ad", "ad", "{slots} escala{n} un {pct} % con el AD que dan los ítems"),
    ("ad", "ad", "{slots} escala{n} un {pct} % con tu AD"),
    ("own_hp", "hp", "{slots} pega{n} con el {pct} % de tu propia vida"),
    ("armor", "armor", "{slots} pega{n} con el {pct} % de tu armadura"),
    ("mr", "mr", "{slots} pega{n} con el {pct} % de tu resistencia mágica"),
)
# Etiqueta para el resumen del campeón: con qué escala su kit, en palabras del jugador.
SCALING_LABELS = {"ap": "AP", "bonus_ad": "AD de ítems", "ad": "AD total", "own_hp": "tu vida",
                  "armor": "tu armadura", "mr": "tu RM", "target_hp": "vida del rival",
                  "target_missing": "vida que le falta al rival"}


def de(nombre: str) -> str:
    """"de" + nombre, contrayendo el articulo: "de el enemigo medio" se lee mal."""
    return f"del {nombre[3:]}" if nombre.lower().startswith("el ") else f"de {nombre}"


# Lo que un equipo enemigo PIDE y con qué se cubre: dimensión del perfil -> efectos que la
# responden -> cómo se le dice al jugador lo que le falta. Se mide contra la build entera, no
# contra un ítem: "este ítem no trae anticuración" es ruido en cinco ítems seguidos, pero "a tu
# build le falta anticuración contra Warwick" es algo que se puede arreglar comprando.
COUNTER_GAPS: tuple[tuple[str, frozenset[str], str], ...] = (
    ("healing", frozenset({"grievous"}), "anticuración"),
    ("shields", frozenset({"anti_shield"}), "algo que rompa escudos"),
    ("crit", frozenset({"anti_crit"}), "reducción de críticos"),
    ("autos", frozenset({"anti_as", "anti_aa"}), "algo que frene los autoataques"),
    ("cc", frozenset({"cleanse", "spellshield"}), "tenacidad o quitar el control"),
    ("burst", frozenset({"stasis", "lifeline", "revive"}), "un salvavidas contra el burst"),
    ("tank", frozenset({"max_hp_dmg", "armor_shred", "mr_shred"}), "daño por % de vida"),
)
# Desde aquí una dimensión del equipo enemigo define la partida y vale la pena contrarrestarla.
GAP_DIM = 0.5


def covered_effects(items: list[Item]) -> set[str]:
    """Los efectos que esta lista de ítems ya cubre. La tenacidad cuenta como quitar el control,
    aunque sea una stat y no un efecto."""
    cubierto = {fx for it in items for fx in it.effects}
    if any(it.stats.get("tenacity") for it in items):
        cubierto.add("cleanse")
    return cubierto


def gap_rows(ctx: Context, items: list[Item]) -> list[tuple[float, frozenset[str], str]]:
    """(fuerza, con qué efectos se cubre, cómo se le dice al jugador), de más urgente a menos.

    Devuelve los efectos y no solo el texto para que quien llama pueda preguntarse lo siguiente:
    ¿hay algo al alcance que cubra esto? Anunciar un hueco que no se puede cubrir es un callejón
    sin salida, y era el caso en 9 de cada 60 partidas de prueba.
    """
    cubierto = covered_effects(items)
    huecos = []
    for dim, efectos, label in COUNTER_GAPS:
        fuerza = float(getattr(ctx.enemy, dim, 0.0))
        if fuerza >= GAP_DIM and not (efectos & cubierto):
            quien = ", ".join(ctx.enemy.top.get(dim) or []) or "este equipo"
            huecos.append((fuerza, efectos, f"{label} contra {quien}"))
    huecos.sort(key=lambda h: -h[0])
    return huecos


def build_gaps(ctx: Context, items: list[Item]) -> list[str]:
    """Lo que este equipo enemigo pide y la build todavía no cubre, de más urgente a menos.

    Responde a la pregunta correcta: no "¿este ítem es el counter?" (casi ninguno lo es), sino
    "¿me falta algo contra ellos?".
    """
    return [texto for _, _, texto in gap_rows(ctx, items)]


def actionable_gaps(ctx: Context, items: list[Item], reachable: list[Item]) -> list[str]:
    """Solo los huecos que el jugador puede hacer algo con ellos.

    `reachable` son los ítems que el motor puede ofrecer ahora mismo. Un hueco que ningún ítem
    alcanzable cubre no es un consejo: es el motor diciendo "te falta algo" y encogiéndose de
    hombros. Eso se queda para el análisis de la partida terminada (ahí "nadie lo cubrió" SÍ
    explica algo), no para la pantalla donde hay que gastar oro.
    """
    disponibles = covered_effects(reachable)
    return [texto for _, efectos, texto in gap_rows(ctx, items) if efectos & disponibles]


@dataclass(frozen=True)
class Synergy:
    """Un ítem de la build y cuánto sube el valor de otro por estar puesto."""

    item: Item
    gain: float
    why: str

    def out(self) -> dict:
        return {"id": self.item.id, "name": self.item.name, "image": self.item.image,
                "gain": round(self.gain, 3), "why": self.why}


def _value(ctx: Context, item: Item, bs: BuildState) -> float:
    """Lo que vale el ítem encima de esa build: EL MISMO número con el que el motor decide.

    Se usa el score completo y no solo el daño porque los choques viven ahí: dos penetraciones
    porcentuales, un efecto repetido o la quinta pieza defensiva pierden valor por reglas que no
    están en el modelo de daño. Si la sinergia se midiera solo con el daño, el motor penalizaría
    el ítem y la explicación diría que todo va bien.
    """
    return score_item(item, ctx, bs).score


def _state(items: list[Item]) -> BuildState:
    bs = BuildState()
    for it in items:
        bs.add(it)
    return bs


def _pair(ctx: Context, item: Item, other: Item, rest: list[Item]) -> tuple[float, float]:
    """(cuanto cambia en tanto por uno, lo que valia solo). Lo segundo es para poder descartar.

    Un porcentaje sobre una base diminuta no dice nada: unas botas valen poco en el score, asi
    que cualquier cambio absoluto minusculo sale como "-82 %". Por eso quien llama mira tambien
    la base (MIN_BASE) antes de ensenar la frase.
    """
    sin_el = [o for o in rest if o.id not in (item.id, other.id)]
    solo = _value(ctx, item, _state(sin_el))
    con = _value(ctx, item, _state([*sin_el, other]))
    return (con - solo) / max(abs(solo), 0.1), solo


def pair_gain(ctx: Context, item: Item, other: Item, rest: list[Item]) -> float:
    """Cuánto MÁS (o menos) rinde `item` por tener `other`, con `rest` puesto en los dos casos.

    Es la interacción de siempre (`v(item | rest+other) - v(item | rest)`) pero en tanto por uno
    sobre lo que valía solo, que es como se puede decir en una frase: "+20 % junto a X".
    Positiva = se multiplican; negativa = se pisan.
    """
    return _pair(ctx, item, other, rest)[0]


def relevance(ctx: Context) -> dict[str, float]:
    """Cuánto le sirve cada stat a ESTE campeón, de 0 a ~1.

    Sirve para elegir la frase correcta: un Diente de Nashor y una Sablepistola comparten AD y
    velocidad de ataque, pero a Lux hay que decirle lo del AP, no lo del AD. Sale de los ratios
    del kit y de qué parte de su daño son autoataques, así que no es una tabla por arquetipo.
    """
    kit = ctx.kit
    base = output(kit, ctx.base, ctx.target, ctx.base.get("ad"), ctx.spec.window)
    autos = base.autos / base.total if base.total else 0.5
    ap = min(1.0, kit.ratio("ap") / 200)
    ad_ratio = min(1.0, (kit.ratio("ad") + kit.ratio("bonus_ad")) / 200)
    ad = max(ad_ratio, autos)
    rel = {"ap": ap, "ad": ad, "as": autos, "crit": autos, "crit_dmg": autos,
           "lifesteal": autos, "armor_pen": ad, "lethality": ad,
           "magic_pen": ap, "magic_pen_pct": ap, "omnivamp": max(ap, autos),
           "ah": 1.0, "hp": 1.0, "armor": 1.0, "mr": 1.0, "hsp": 1.0}
    # Nunca cero: si no, un par valido se quedaria sin frase y saldria el texto generico.
    return {k: max(0.1, v) for k, v in rel.items()}


def pair_why(ctx: Context, item: Item, other: Item) -> str:
    """El par de stats con más peso entre los dos ítems, dicho en una frase.

    "Más peso" = oro de la stat x lo que esa stat le sirve a este campeón.
    """
    rel = relevance(ctx)
    mejor, peso_max = "", 0.0
    for a, b, label in _PAIRS:
        for sa, sb in ((a, b), (b, a)):
            va, vb = item.stats.get(sa, 0.0), other.stats.get(sb, 0.0)
            if va <= 0 or vb <= 0:
                continue
            peso = (GOLD_VALUE.get(sa, 0.0) * va * rel.get(sa, 0.1)
                    * GOLD_VALUE.get(sb, 0.0) * vb * rel.get(sb, 0.1))
            if peso > peso_max:
                mejor, peso_max = label, peso
    return mejor or "se refuerzan entre sí"


def _anti_why(item: Item, other: Item) -> str:
    """Por que estos dos se pisan, o "" si no hay nada que nombrar.

    Que dos items se multipliquen MENOS entre si es la forma normal de una build: el segundo
    punto de AP rinde menos que el primero. Eso no es un defecto y no se puede accionar. Antes
    salia igual, con el texto generico "no se multiplican", y el resultado era que el motor
    contradecia su propia recomendacion: en 60 partidas de prueba, 165 avisos de choque entre
    items que el mismo acababa de elegir, incluidas unas botas "un 82 % peor" por tenerlas.
    Ahora solo se nombra el choque con causa: el efecto repetido y la penetracion que se pisa.
    """
    if item.effects & other.effects:
        # No se dice como un error: contra un equipo magico los dos mejores items pueden traer
        # los dos un escudo magico, y entonces comprarlos es lo correcto. Lo que hay que decir es
        # que el segundo vale por lo que da en stats, no por repetir el efecto.
        return "los dos traen el mismo efecto: el segundo vale por sus stats, no por el efecto"
    if any(item.stats.get(k) and other.stats.get(k) for k in EXCLUSIVE_STATS):
        return "dos penetraciones porcentuales se pisan entre sí"
    return ""


def synergies(ctx: Context, item: Item, others: list[Item], top: int = 3) -> list[Synergy]:
    """Con qué ítems de los que ya tienes (o de la build) se multiplica este, de mayor a menor."""
    pares = [(*_pair(ctx, item, o, others), o) for o in others if o.id != item.id]
    buenos = [Synergy(item=o, gain=g, why=pair_why(ctx, item, o))
              for g, base, o in pares if g >= MIN_PAIR and abs(base) >= MIN_BASE]
    buenos.sort(key=lambda s: -s.gain)
    return buenos[:top]


def conflicts(ctx: Context, item: Item, others: list[Item], top: int = 2) -> list[Synergy]:
    """Ítems con los que este se pisa POR UN MOTIVO que se pueda nombrar.

    Sin motivo no hay frase (ver `_anti_why`): los rendimientos decrecientes son la forma normal
    de una build y decirlos convierte cada recomendación en una contradicción.
    """
    pares = [(*_pair(ctx, item, o, others), o) for o in others if o.id != item.id]
    malos = [Synergy(item=o, gain=g, why=por_que)
             for g, base, o in pares
             if g <= -MIN_PAIR and abs(base) >= MIN_BASE and (por_que := _anti_why(item, o))]
    malos.sort(key=lambda s: s.gain)
    return malos[:top]


def slots_of(ctx: Context, key: str) -> list[str]:
    """Las teclas de las habilidades que usan ese escalado, en orden P-Q-W-E-R."""
    return sorted({a.slot for a in ctx.kit.abilities if a.ratios.get(key, 0.0) > 0},
                  key=lambda s: "PQWER".index(s) if s in "PQWER" else 9)


def _slots_text(letras: list[str]) -> str:
    if not letras:
        return "Tus habilidades"
    nombres = ["la pasiva" if s == "P" else f"tu {s}" for s in letras]
    frase = nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} y {nombres[-1]}"
    return frase[0].upper() + frase[1:]


def kit_notes(ctx: Context, item: Item, top: int = 2) -> list[str]:
    """Sinergia con las HABILIDADES: qué stat del ítem usa el kit de este campeón, y cuánto.

    Solo las más fuertes: el escalado completo del campeón se enseña una vez en su panel
    (`kit_summary`), aquí se repetiría en cada ítem. Sin datos de habilidades (Meraki caído) no
    se dice nada: mejor callarse que inventar un ratio.
    """
    if not ctx.real_kit:
        return []
    ratios: list[tuple[float, str]] = []
    for key, stat, plantilla in _RATIO_NOTES:
        ratio = ctx.kit.ratio(key)
        if item.stats.get(stat, 0.0) <= 0 or ratio < MIN_NOTE * 100:
            continue
        letras = slots_of(ctx, key)
        ratios.append((ratio, plantilla.format(slots=_slots_text(letras),
                                               n="n" if len(letras) > 1 else "",
                                               pct=round(ratio))))
    ratios.sort(key=lambda r: -r[0])
    out = [why for _, why in ratios[:top]]
    if item.stats.get("ah", 0.0) > 0:
        n = sum(1 for a in ctx.kit.abilities if a.haste)
        if n:
            out.append(f"La aceleración le baja el cooldown a {n} de tus habilidades")
    if item.stats.get("hsp", 0.0) > 0 and (ctx.kit.heal_flat or ctx.kit.heal_ap):
        out.append("Sube lo que te curas y escudas con tus propias habilidades")
    return out


def kit_summary(ctx: Context) -> dict:
    """Con qué escala este campeón, para enseñarlo UNA vez y no en cada ítem.

    Es también la respuesta a "¿por qué me recomiendas AP si yo pego con la espada?": aquí se
    ve el ratio real de sus habilidades, sacado de los datos del parche.
    """
    if not ctx.real_kit:
        return {"known": False, "scalings": [], "autoShare": 0.0, "magicShare": 0.0,
                "abilities": 0, "heals": False}
    crudos = [(ratio, key) for key in SCALING_LABELS
              if (ratio := ctx.kit.ratio(key)) >= MIN_NOTE * 100]
    crudos.sort(key=lambda r: -r[0])
    escalados = [{"key": key, "label": SCALING_LABELS.get(key, key), "pct": round(ratio),
                  "slots": slots_of(ctx, key)} for ratio, key in crudos]
    base = output(ctx.kit, ctx.base, ctx.target, ctx.base.get("ad"), ctx.spec.window)
    return {"known": True, "scalings": escalados,
            "autoShare": round(base.autos / base.total, 2) if base.total else 0.0,
            "magicShare": ctx.kit.magic_share,
            "abilities": len(ctx.kit.abilities),
            "heals": bool(ctx.kit.heal_flat or ctx.kit.heal_ap)}


def enemy_notes(ctx: Context, item: Item) -> list[str]:
    """Qué significa este ítem CONTRA este equipo, con las resistencias que llevan ahora.

    Es la parte que cambia cuando el enemigo compra: si se llenan de armadura, la penetración
    pasa a valer el doble y un ítem de AD puro pierde la mitad del golpe.
    """
    out: list[str] = []
    t = ctx.target
    s = item.stats
    if s.get("armor_pen") or s.get("lethality"):
        sin = physical_mult(ctx.base, t)
        con = physical_mult(ctx.base.plus(
            {k: s.get(k, 0.0) for k in ("armor_pen", "lethality")}), t)
        if con > sin:
            out.append(f"Contra los {round(t.armor)} de armadura {de(t.name)}, le entra un "
                       f"{round((con / sin - 1) * 100)} % más de daño físico")
    if s.get("magic_pen") or s.get("magic_pen_pct"):
        sin = magic_mult(ctx.base, t)
        con = magic_mult(ctx.base.plus(
            {k: s.get(k, 0.0) for k in ("magic_pen", "magic_pen_pct")}), t)
        if con > sin:
            out.append(f"Contra los {round(t.mr)} de RM {de(t.name)}, le entra un "
                       f"{round((con / sin - 1) * 100)} % más de daño mágico")
    if s.get("armor") and ctx.enemy.ad_share >= 0.55:
        out.append(f"El {round(ctx.enemy.ad_share * 100)} % del daño que recibes es físico: "
                   f"la armadura es lo que te mantiene vivo")
    if s.get("mr") and ctx.enemy.ap_share >= 0.55:
        out.append(f"El {round(ctx.enemy.ap_share * 100)} % del daño que recibes es mágico: "
                   f"la resistencia mágica es lo que te mantiene vivo")
    if s.get("hp", 0.0) >= 300 and ctx.enemy.burst >= 0.5:
        out.append("Vida contra una composición que explota rápido: aguantas el primer golpe")
    # El caso al revés: el enemigo ya se blindó y este ítem no trae con qué atravesarlo.
    if s.get("ad") and not (s.get("armor_pen") or s.get("lethality")):
        pasa = physical_mult(ctx.base, t)
        if pasa < BLOCKED:
            out.append(f"Con los {round(t.armor)} de armadura {de(t.name)} solo entra el "
                       f"{round(pasa * 100)} % del daño físico: hace falta penetración")
    if s.get("ap") and not (s.get("magic_pen") or s.get("magic_pen_pct")):
        pasa = magic_mult(ctx.base, t)
        if pasa < BLOCKED:
            out.append(f"Con los {round(t.mr)} de RM {de(t.name)} solo entra el "
                       f"{round(pasa * 100)} % del daño mágico: hace falta penetración")
    return out


def explain(ctx: Context, item: Item, others: list[Item]) -> dict:
    """El bloque de "por qué" que consume la UI, para un ítem en el contexto de una build."""
    return {"synergies": [s.out() for s in synergies(ctx, item, others)],
            "conflicts": [s.out() for s in conflicts(ctx, item, others)],
            "kitNotes": kit_notes(ctx, item),
            "enemyNotes": enemy_notes(ctx, item)}
