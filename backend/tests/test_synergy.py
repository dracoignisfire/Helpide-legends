"""Las explicaciones: que digan la verdad y que digan la que le sirve a ESTE campeón."""
from app.engine.match import Player
from app.engine.recommender import recommend, situation
from app.engine.review import review_purchases
from app.engine.scoring import candidates
from app.engine.synergy import (
    build_gaps,
    conflicts,
    enemy_notes,
    explain,
    kit_notes,
    kit_summary,
    pair_gain,
    pair_why,
    synergies,
)
from app.kit import ChampionKit
from app.static_data import Item


def ctx_de(static, champ, enemigos, modo="damage", llevo=()):
    return situation(static, Player(champ, llevo), [], [Player(e) for e in enemigos], modo).context()


def test_la_sinergia_sale_con_su_numero_y_su_motivo(static):
    ctx = ctx_de(static, "Jinx", ["Malphite"])
    espada, velocidad = static.items[2], static.items[11]
    out = synergies(ctx, velocidad, [espada])
    assert [s.item.name for s in out] == ["Infinity Edge"]
    assert out[0].gain > 0
    assert "velocidad de ataque" in out[0].why or "crítico" in out[0].why


def test_dos_penetraciones_porcentuales_se_pisan(static):
    """Lo que el jugador pidió poder leer: "no tiene sinergia con lo que ya tienes"."""
    ctx = ctx_de(static, "Jinx", ["Malphite", "Darius"])
    otra_pen = Item(id=901, name="Otra penetración", name_en="", gold=3000, tags=[],
                    stats={"ad": 35, "armor_pen": 35}, effects=set(), is_boots=False, image="")
    choques = conflicts(ctx, otra_pen, [static.items[3]])  # Mortal Reminder
    assert [c.item.name for c in choques] == ["Mortal Reminder"]
    assert choques[0].gain < 0
    assert "penetraciones porcentuales" in choques[0].why


def test_la_frase_elige_el_par_que_le_sirve_al_campeon(static):
    """Los mismos dos ítems mixtos: al mago se le habla del AP, al tirador del AD.

    Sin esto la explicación era correcta pero inútil: "el AD se multiplica por la velocidad de
    ataque" en las manos de Lux, porque el par se elegía solo por el oro de las stats.
    """
    mixto = Item(id=902, name="Mixto", name_en="", gold=3000, tags=[],
                 stats={"ad": 40, "as": 30, "ap": 60}, effects=set(), is_boots=False, image="")
    otro = Item(id=903, name="Otro mixto", name_en="", gold=3000, tags=[],
                stats={"ad": 50, "as": 40, "ap": 60, "magic_pen_pct": 40}, effects=set(),
                is_boots=False, image="")

    assert "mágica" in pair_why(ctx_de(static, "Lux", ["Malphite"]), mixto, otro)
    assert "AD" in pair_why(ctx_de(static, "Jinx", ["Malphite"]), mixto, otro)


def test_las_notas_del_kit_dicen_con_que_habilidad_escala(static):
    ctx = ctx_de(static, "Lux", ["Malphite"])
    notas = kit_notes(ctx, static.items[8])  # Luden's: AP + aceleración
    assert any("Tu Q" in n and "%" in n for n in notas)
    assert any("aceleración" in n for n in notas)


def test_sin_kit_no_se_inventan_notas(static):
    """Mejor callarse que decirle al jugador un ratio que no sabemos."""
    static.champions["Brand"].kit = ChampionKit()
    ctx = ctx_de(static, "Brand", ["Malphite"])
    assert kit_notes(ctx, static.items[8]) == []


def test_la_nota_del_enemigo_lleva_su_armadura_real(static):
    """"Contra los N de armadura del enemigo medio": N incluye lo que el enemigo ya se compró."""
    ctx = ctx_de(static, "Jinx", ["Malphite", "Darius"])
    notas = enemy_notes(ctx, static.items[3])  # Mortal Reminder: 35 % de penetración
    assert notas and f"{round(ctx.target.armor)} de armadura" in notas[0]
    assert "más de daño físico" in notas[0]


def test_la_vida_se_justifica_contra_los_que_explotan(static):
    ctx = ctx_de(static, "Sett", ["Zed", "Lux"], "tank")
    assert any("explota" in n for n in enemy_notes(ctx, static.items[5]))  # Randuin's: 350 de vida


def test_el_resumen_del_kit_dice_con_que_escala_el_campeon(static):
    resumen = kit_summary(ctx_de(static, "Lux", ["Malphite"]))
    assert resumen["known"] is True
    assert resumen["scalings"][0]["label"] == "AP"
    assert resumen["scalings"][0]["slots"] == ["Q", "E"]
    assert 0.0 < resumen["autoShare"] < 1.0


def test_el_aviso_de_un_item_comprado_nombra_con_que_se_pisa(static):
    """El veredicto de lo comprado tiene que decir el ítem concreto, no "no hay sinergia"."""
    otra_pen = Item(id=904, name="Otra penetración", name_en="", gold=3000, tags=[],
                    stats={"ad": 35, "armor_pen": 35}, effects=set(), is_boots=False, image="")
    static.items[904] = otra_pen
    ctx = ctx_de(static, "Jinx", ["Malphite", "Darius"])
    filas = review_purchases(ctx, [static.items[3], otra_pen], candidates(ctx))
    avisos = [w for f in filas for w in f["warnings"]]
    assert any("rinde un" in w and "%" in w for w in avisos)


def test_la_sinergia_viaja_hasta_el_estado(static):
    """Lo que calcula el motor tiene que llegar a la UI: build, próximo ítem y comprados."""
    rec = recommend(static, Player("Jinx", (2,)), [], [Player("Soraka"), Player("Aatrox")], "damage")
    assert rec["kit"]["known"] is True
    assert all("synergies" in it for it in rec["builds"][0]["items"])
    assert any(it["synergies"] for it in rec["builds"][0]["items"])
    assert rec["nextItem"] is not None and "kitNotes" in rec["nextItem"]
    assert all("synergies" in p for p in rec["purchases"])


def test_un_efecto_repetido_se_dice_sin_llamarlo_error(static):
    """Dos ítems con la misma anticuración: hay que decirlo, pero no como si fuera un fallo.

    Contra un equipo que se cura, los dos mejores ítems pueden traer los dos anticuración y
    comprarlos es lo correcto; lo que hay que explicar es que el segundo vale por sus stats.
    """
    ctx = ctx_de(static, "Jinx", ["Soraka", "Aatrox"])
    choques = conflicts(ctx, static.items[3], [static.items[6]])  # Mortal Reminder + Thornmail
    assert choques and choques[0].gain < 0
    assert "el mismo efecto" in choques[0].why and "por sus stats" in choques[0].why


def test_un_choque_sin_causa_que_nombrar_no_se_dice(static):
    """Que dos ítems se multipliquen menos entre sí es la forma normal de una build, no un
    defecto: decirlo convertía cada recomendación en una contradicción (165 casos en 60 partidas
    de prueba, incluidas unas botas "un 82 % peor" por llevar otro ítem)."""
    ctx = ctx_de(static, "Lux", ["Malphite"])
    # Dos ítems de AP sin efectos ni penetración compartida: rendimientos decrecientes y nada más
    ap1, ap2 = static.items[8], static.items[2]
    assert conflicts(ctx, ap1, [ap2]) == []


def test_el_signo_de_la_interaccion_no_depende_del_orden(static):
    """Si A multiplica a B, B multiplica a A: la magnitud es relativa, el signo no cambia."""
    ctx = ctx_de(static, "Jinx", ["Malphite"])
    a, b = static.items[2], static.items[11]
    assert pair_gain(ctx, a, b, []) > 0 and pair_gain(ctx, b, a, []) > 0


def test_explain_no_devuelve_ruido(static):
    """Con la build vacía no hay con qué sinergia, y eso no es un hueco que haya que rellenar."""
    ctx = ctx_de(static, "Jinx", ["Malphite"])
    out = explain(ctx, static.items[2], [])
    assert out["synergies"] == [] and out["conflicts"] == []
    assert out["kitNotes"]  # pero el kit sí tiene algo que decir


def test_el_aviso_del_arquetipo_no_contradice_al_modelo(static):
    """Thornmail no "encaja" con un tirador, pero le da aguante de verdad.

    La regla vieja (oro x peso del arquetipo) decia "solo el 0 % de su oro te sirve" justo
    debajo de "+40 % de aguante". Ahora ese aviso se calla cuando el modelo no le da la razon,
    y queda el motivo que si importa: es defensivo y pediste hacer dano.
    """
    ctx = ctx_de(static, "Jinx", ["Zed", "Darius"])
    filas = review_purchases(ctx, [static.items[6]], candidates(ctx))  # Thornmail
    avisos = " ".join(filas[0]["warnings"])
    assert "de su oro" not in avisos
    assert "defensivo" in avisos
    assert filas[0]["survival"] > 0.1  # el modelo si le ve valor defensivo


def test_avisa_cuando_el_enemigo_ya_esta_blindado(static):
    """"El enemigo compró X y con esto ya no vas a tener suficiente daño", con el número."""
    # Los dos enemigos con 75 de armadura encima: el dano fisico sin penetracion se cae.
    ctx = ctx_de(static, "Jinx", ["Zed", "Darius"])
    blindados = situation(static, Player("Jinx"), [],
                          [Player("Zed", (5,)), Player("Darius", (6,))], "damage").context()
    sin_pen = static.items[2]  # Infinity Edge: mucho AD, nada de penetracion
    assert not any("penetración" in n for n in enemy_notes(ctx, sin_pen))
    avisos = enemy_notes(blindados, sin_pen)
    assert any("hace falta penetración" in n and "armadura" in n for n in avisos)


def test_un_item_bueno_no_lleva_un_pero_que_lo_contradiga(static):
    """Una compra buena no puede salir con "no aporta nada" al lado de "+46 % de daño".

    El aviso viejo miraba solo si el item traia efectos de counter, y lo ponia donde van los
    problemas. Ese dato ahora vive a nivel de build (`build_gaps`), que es donde se puede hacer
    algo con el.
    """
    ctx = ctx_de(static, "Jinx", ["Soraka", "Aatrox"])
    filas = review_purchases(ctx, [static.items[2]], candidates(ctx))  # Infinity Edge
    assert filas[0]["verdict"] == "buena"
    assert filas[0]["warnings"] == []


def test_el_hueco_de_la_build_dice_que_falta_y_contra_quien(static):
    """Contra un equipo que se cura y sin anticuracion en la build, hay que decirlo."""
    ctx = ctx_de(static, "Jinx", ["Soraka", "Aatrox", "Darius"])
    sin_nada = build_gaps(ctx, [static.items[2], static.items[11]])  # IE + Phantom Dancer
    assert any(h.startswith("anticuración contra") for h in sin_nada)
    assert "Soraka" in " ".join(sin_nada)
    # Con el item que lo cubre, el hueco desaparece.
    con_grievous = build_gaps(ctx, [static.items[2], static.items[3]])  # + Mortal Reminder
    assert not any("anticuración" in h for h in con_grievous)


def test_la_tenacidad_cuenta_como_control_cubierto(static):
    """Es una stat, no un efecto, pero responde a lo mismo: no se puede pedir dos veces."""
    # Malphite y Soraka: los dos pesan en la dimension de control.
    ctx = ctx_de(static, "Jinx", ["Malphite", "Soraka"], "tank")
    assert ctx.enemy.cc >= 0.5
    assert any("control" in h for h in build_gaps(ctx, [static.items[2]]))
    # Las Botas de Mercurio dan tenacidad: el hueco se cierra.
    assert not any("control" in h for h in build_gaps(ctx, [static.items[2], static.items[22]]))


def test_los_huecos_viajan_al_estado(static):
    """La UI los pinta una vez, encima de los situacionales que los cubren."""
    rec = recommend(static, Player("Jinx"), [], [Player("Soraka"), Player("Aatrox")], "dps")
    assert isinstance(rec["gaps"], list)
    cubierto = {fx for it in rec["builds"][0]["items"] for fx in static.items[it["id"]].effects}
    if "grievous" not in cubierto:
        assert any("anticuración" in h for h in rec["gaps"])
