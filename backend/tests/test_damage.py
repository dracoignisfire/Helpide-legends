"""El modelo de daño: que la multiplicación de stats esté de verdad, no solo la suma.

Cada test afirma algo que el motor viejo (oro × peso del arquetipo) NO podía afirmar.
"""
from conftest import KIT_AP

from app.engine.damage import LEVEL, Target, base_sheet, ehp, growth, output
from app.engine.match import Player
from app.engine.recommender import situation
from app.kit import ChampionKit


def ctx_de(static, champ, enemigos, modo="damage"):
    return situation(static, Player(champ), [], [Player(e) for e in enemigos], modo).context()


def test_la_velocidad_de_ataque_vale_mas_cuando_ya_tienes_ad(static):
    """La sinergia de siempre: el daño es AD × velocidad, así que el orden de la suma importa."""
    ctx = ctx_de(static, "Jinx", ["Malphite"])
    espada = static.items[2]        # Infinity Edge: 65 de AD
    velocidad = static.items[11]    # Phantom Dancer: 60 % de velocidad de ataque

    solo = ctx.gain(velocidad).damage
    from app.engine.scoring import BuildState
    bs = BuildState()
    bs.add(espada)
    con_ad = ctx.gain(velocidad, bs).damage

    assert con_ad > solo * 1.1  # al menos un 10 % más por tener el AD puesto


def test_el_dano_critico_no_vale_nada_sin_critico(static):
    """Un ítem de daño crítico con 0 % de crítico es oro tirado, y el modelo lo sabe."""
    ctx = ctx_de(static, "Jinx", ["Malphite"])
    from app.engine.scoring import BuildState
    from app.static_data import Item

    solo_crit_dmg = Item(id=900, name="Daño crítico puro", name_en="", gold=3000, tags=[],
                         stats={"crit_dmg": 40}, effects=set(), is_boots=False, image="")
    sin_critico = ctx.gain(solo_crit_dmg).damage
    bs = BuildState()
    bs.add(static.items[11])  # Phantom Dancer: 25 % de crítico
    bs.add(static.items[2])   # Infinity Edge: otro 25 %
    con_critico = ctx.gain(solo_crit_dmg, bs).damage

    assert sin_critico == 0.0
    assert con_critico > 0.0


def test_la_armadura_multiplica_la_vida_que_ya_tienes(static):
    """Vida efectiva = vida × (1 + armadura/100): dos ítems defensivos se potencian."""
    ctx = ctx_de(static, "Malphite", ["Jinx", "Caitlyn"], "tank")
    from app.engine.scoring import BuildState

    armadura = static.items[5]   # Randuin's: 350 de vida y 75 de armadura
    vida = static.items[9]       # Sterak's: 400 de vida
    bs = BuildState()
    bs.add(vida)

    assert ctx.gain(armadura, bs).survival > ctx.gain(armadura).survival


def test_la_penetracion_vale_mas_cuando_el_enemigo_compra_armadura(static):
    """El caso que el jugador describió: el enemigo compra X y eso cambia qué te sirve."""
    blandos = situation(static, Player("Jinx"), [], [Player("Lux"), Player("Soraka")],
                        "damage").context()
    # Los mismos dos enemigos, ya con Randuin's y Thornmail encima (75 de armadura cada uno).
    duros = situation(static, Player("Jinx"), [], [Player("Lux", (5,)), Player("Soraka", (6,))],
                      "damage").context()
    penetracion = static.items[3]  # Mortal Reminder: 35 % de penetración de armadura

    assert duros.target.armor > blandos.target.armor + 60
    assert duros.gain(penetracion).damage > blandos.gain(penetracion).damage


def test_el_mismo_item_vale_distinto_segun_las_habilidades(static):
    """Un ítem de AP rinde en quien escala con AP, no en quien escala con AD."""
    mago = ctx_de(static, "Lux", ["Malphite"])          # KIT_AP
    tirador = ctx_de(static, "Jinx", ["Malphite"])      # KIT_AD
    ap = static.items[8]  # Luden's: 100 de AP

    assert mago.gain(ap).damage > 2 * tirador.gain(ap).damage


def test_la_vida_tambien_es_dano_si_el_kit_pega_con_ella(static):
    """Sett escala con su propia vida: un ítem de vida le sube el daño, no solo el aguante."""
    sett = ctx_de(static, "Sett", ["Jinx"], "tank")      # KIT_VIDA
    jinx = ctx_de(static, "Jinx", ["Jinx"])              # KIT_AD, sin escalado de vida
    vida = static.items[9]  # Sterak's Gage: 400 de vida y nada más

    assert sett.gain(vida).damage > 0
    assert jinx.gain(vida).damage == 0


def test_sin_datos_de_habilidades_el_modelo_sigue_sirviendo(static):
    """Si Meraki no responde se usa un kit de relleno: un mago no puede quedarse sin valorar AP."""
    static.champions["Brand"].kit = ChampionKit()  # sin habilidades
    ctx = ctx_de(static, "Brand", ["Malphite"])
    assert ctx.kit.known is False or ctx.kit.abilities  # se rellenó
    assert ctx.gain(static.items[8]).damage > 0  # Luden's (AP) vale algo


def test_el_objetivo_sale_de_los_enemigos_reales(static):
    """La vida y las resistencias del enemigo medio salen de sus campeones y de sus ítems."""
    sin_items = ctx_de(static, "Jinx", ["Malphite"])
    con_armadura = situation(static, Player("Jinx"), [],
                             [Player("Malphite", (5,))], "damage").context()  # Randuin's
    assert con_armadura.target.armor > sin_items.target.armor + 70


def test_la_curva_de_nivel_no_es_lineal(static):
    """Las stats por nivel de LoL crecen con la curva de Riot, no multiplicando por el nivel."""
    assert growth(600, 100, 1) == 600
    uno_a_trece = growth(600, 100, LEVEL) - 600
    assert 1000 < uno_a_trece < 1400  # 12 niveles, pero no 1200 justo


def test_el_aguante_depende_del_dano_que_hace_el_enemigo(static):
    """La misma hoja de stats aguanta distinto según si el enemigo pega físico o mágico."""
    champ = static.champions["Malphite"]
    sheet = base_sheet(champ).plus({"armor": 100})
    kit = ChampionKit()
    contra_fisico = ehp(sheet, 1.0, 0.0, kit)
    contra_magico = ehp(sheet, 0.0, 1.0, kit)
    assert contra_fisico > contra_magico


def test_la_aceleracion_de_habilidad_hace_mas_dano(static):
    """El cooldown decide cuántas veces entra la habilidad, así que la aceleración se nota."""
    champ = static.champions["Lux"]
    champ.kit = KIT_AP
    base = base_sheet(champ)
    objetivo = Target(hp=2000, armor=70, mr=60)
    sin = output(KIT_AP, base, objetivo, base.get("ad"))
    con = output(KIT_AP, base.plus({"ah": 40}), objetivo, base.get("ad"))
    assert con.abilities > sin.abilities
    assert con.autos == sin.autos  # no toca los autoataques
