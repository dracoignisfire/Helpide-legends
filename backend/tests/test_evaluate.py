"""El veredicto de un ítem ANTES de comprarlo. Datos sintéticos, sin red."""
from app.engine.match import Player
from app.engine.recommender import evaluate, situation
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
    assert any("de su oro" in w for w in out["warnings"])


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
    assert out["pool"] == 3  # las tres botas del fixture, no el pool completo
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
