"""El veredicto de un ítem ANTES de comprarlo. Datos sintéticos, sin red."""
from app.engine.match import Player
from app.engine.recommender import evaluate, evaluate_parts, situation
from app.engine.review import evaluate_item, review_purchases
from app.engine.scoring import candidates


def _sit(static, me=None, mode="damage"):
    return situation(static, me or Player("Jinx"), [Player("Lux")],
                     [Player("Soraka"), Player("Aatrox"), Player("Darius")], mode)


def test_un_item_que_encaja_se_aprueba(static):
    s = _sit(static)
    out = evaluate(s, static.items[2])  # Infinity Edge en una tiradora
    assert out["verdict"] == "buena"
    assert "Cómpralo" in out["label"] and out["rank"] <= 5
    assert out["owned"] is False


def test_un_item_de_tanque_para_una_tiradora_se_desaconseja(static):
    s = _sit(static)
    out = evaluate(s, static.items[6])  # Thornmail: ni entra al pool elegible
    assert out["verdict"] == "mejorable"
    assert "No lo compres" in out["label"]
    assert "aprovecha un Tirador" in out["label"]  # el motivo, no solo el "no"
    assert out["alternative"] is not None  # siempre dice qué comprar en su lugar
    # El aviso dice el motivo de fondo, no "no encaja": el ítem aguanta, pero no es lo que pediste.
    assert any("defensivo" in w for w in out["warnings"])


def test_avisa_si_en_el_otro_modo_seria_mejor(static):
    """Un ítem defensivo en un bruiser: malo para hacer daño, bueno si elige aguantar."""
    s = _sit(static, me=Player("Sett"), mode="damage")
    out = evaluate(s, static.items[5])  # Randuin's Omen: vida + armadura contra críticos
    otro = out["otherMode"]
    assert out["verdict"] == "mejorable"
    assert otro is not None and otro["mode"] == "tank" and otro["verdict"] == "buena"


def test_no_repite_el_otro_modo_cuando_no_aporta(static):
    s = _sit(static)
    out = evaluate(s, static.items[2])  # ya es buena acá: no hay nada que sugerir
    assert out["otherMode"] is None


def test_el_veredicto_no_cambia_al_comprarlo(static):
    """Si evaluar y revisar dieran distinto, el consejo de antes de comprar no serviría."""
    antes = evaluate(_sit(static), static.items[1])
    s = _sit(static, me=Player("Jinx", (1,)))
    ctx = s.context()
    despues = {c["id"]: c for c in review_purchases(ctx, s.owned_main, candidates(ctx))}[1]
    assert antes["verdict"] == despues["verdict"]
    assert (antes["rank"], antes["pool"]) == (despues["rank"], despues["pool"])


def test_un_item_que_ya_tienes_se_marca_como_tuyo(static):
    s = _sit(static, me=Player("Jinx", (2,)))
    out = evaluate(s, static.items[2])
    assert out["owned"] is True


def test_las_botas_se_comparan_contra_botas(static):
    """Sin esto una bota de 1100 se mediría contra ítems de 3000 y saldría última siempre."""
    s = _sit(static)
    ctx = s.context()
    out = evaluate_item(ctx, static.items[20], [], candidates(ctx))  # Berserker's Greaves
    botas = sum(1 for i in static.items.values() if i.is_boots)
    assert out["pool"] == botas  # las botas del fixture, no el pool completo
    assert "entre las botas" in out["label"] or out["verdict"] == "ok"


def test_un_componente_se_resuelve_a_lo_que_arma(static):
    assert static.ref_id("Pico") == 1037
    assert static.ref_id("pico") == 1037  # sin distinguir mayúsculas
    arma = static.builds_into(1037)
    assert 1 in arma and 2 in arma  # Kraken Slayer e Infinity Edge
    assert 5 not in arma  # Randuin's se arma con un Cristal de Rubí


def test_busca_por_pedazo_del_nombre(static):
    """El jugador escribe "espinas", no "Armadura de Espinas"."""
    assert static.search_items("thorn") == [6]  # Thornmail
    assert static.search_items("edge") == [2]   # Infinity Edge
    assert len(static.search_items("s")) == 0   # muy corto: no se adivina
    assert set(static.search_items("omen")) == {5}


def test_el_buscador_ignora_tildes(static):
    """Data Dragon trae "Poción de Vida" y nadie escribe la tilde."""
    assert static.ref_id("Poción de Vida") == 2003
    assert static.ref_id("pocion de vida") == 2003
    assert static.ref_id("cristal de rubi") == 1028


def test_un_nombre_desconocido_no_resuelve(static):
    assert static.ref_id("Espada de la Nada") is None


def test_un_componente_se_juzga_por_lo_que_arma(static):
    """"No quiero el Morellonomicón entero, solo el Orbe": la pieza vale lo que su destino."""
    out = evaluate_parts(_sit(static), static.refs[1037])  # Pico: arma Kraken e Infinity Edge
    assert out["verdict"] == "buena"
    assert "Cómpralo" in out["label"]
    nombres = [b["name"] for b in out["buildsInto"]]
    assert "Infinity Edge" in nombres and "Kraken Slayer" in nombres
    assert out["verdict"] == out["buildsInto"][0]["verdict"]  # el veredicto es el del mejor destino


def test_la_pieza_no_contradice_al_item_final(static):
    """Si la pieza dijera una cosa y el ítem final otra, el consejo no serviría para nada."""
    s = _sit(static)
    mejor = evaluate_parts(s, static.refs[1037])["buildsInto"][0]
    final = evaluate(s, static.items[int(mejor["id"])])
    assert (mejor["verdict"], mejor["rank"], mejor["pool"]) == (final["verdict"], final["rank"],
                                                                final["pool"])


def test_avisa_que_la_pieza_ya_trae_el_efecto(static):
    """El Ejecutor ya reduce curación: ese es el motivo para no esperar al ítem final."""
    out = evaluate_parts(_sit(static), static.refs[3123])  # enemigos: Soraka + Aatrox se curan
    assert any("Ya desde esta pieza" in r and "nticuración" in r for r in out["reasons"])
    assert any("800 de los 3000" in r for r in out["reasons"])  # cuánto falta para el final


def test_una_pieza_que_no_lleva_a_nada_recomendado(static):
    """El Cristal de Rubí solo arma un ítem de tanque: en una tiradora no es el camino."""
    out = evaluate_parts(_sit(static), static.refs[1028])
    assert out["verdict"] == "mejorable"
    assert "Mejor no" in out["label"] and "Randuin" in out["label"]


def test_una_pieza_de_botas_se_juzga_contra_botas(static):
    out = evaluate_parts(_sit(static), static.refs[1001])
    botas = sum(1 for i in static.items.values() if i.is_boots)
    assert [b["pool"] for b in out["buildsInto"]] == [botas]  # las botas, no el pool entero


def test_busca_piezas_por_pedazo_del_nombre(static):
    assert static.search_refs("espada") == [1036]
    assert static.search_refs("ejecutor") == [3123]
    assert static.search_refs("pickaxe") == [1037]  # también por el nombre en inglés
    assert static.search_refs("kraken") == []       # los del pool los busca search_items
    # Los más caros primero: es lo que el jugador está pensando comprar.
    assert static.search_refs("o")[:1] == []        # muy corto: no se adivina


def test_el_componente_tambien_se_encuentra_por_nombre_exacto(static):
    assert static.ref_id("Llamado del Ejecutor") == 3123
    assert static.ref_id("executioners calling") == 3123


def test_una_pieza_con_el_efecto_que_hace_falta_vale_igual(static):
    """La Cota de Espinas arma un ítem de tanque, pero su anticuración ya sirve a una tiradora.

    Es la compra real contra un equipo que se cura: se compra la pieza y ahí se queda.
    """
    out = evaluate_parts(_sit(static), static.refs[3076])
    assert out["verdict"] == "ok"
    assert "esta pieza ya te da" in out["label"]
    assert "Thornmail" in out["label"]  # sin esconder que el ítem final no es el que armaría
    assert out["buildsInto"][0]["verdict"] == "mejorable"  # el final sigue diciendo la verdad
