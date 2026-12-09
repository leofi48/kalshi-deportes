import os

import pytest

os.environ["MODO"] = "practica"

from kalshi_deportes import cartera, config, espn, estrategia, modelos  # noqa: E402


# ---------- modelos ----------
def test_phi_inversa():
    for p in (0.1, 0.5, 0.73, 0.95):
        assert abs(modelos.phi(modelos.phi_inv(p)) - p) < 1e-6


def test_nba_inicio_igual_previa():
    assert abs(modelos.prob_nba(0, 48, 0.65) - 0.65) < 1e-6


def test_nba_ventaja_al_final():
    assert modelos.prob_nba(10, 1, 0.5) > 0.99
    assert modelos.prob_nba(-10, 1, 0.5) < 0.01
    assert modelos.prob_nba(5, 0, 0.3) == 1.0


def test_minutos_nba():
    assert modelos.minutos_restantes_nba(1, "12:00") == 48
    assert modelos.minutos_restantes_nba(3, "4:30") == 16.5
    assert modelos.minutos_restantes_nba(5, "2:00") == 2


def test_juego_tenis():
    assert abs(modelos.prob_juego(0.5) - 0.5) < 1e-9
    assert 0.78 < modelos.prob_juego(0.63) < 0.81


def test_tenis_parejo():
    assert abs(modelos.prob_partido(0.63, 0.63) - 0.5) < 1e-9
    assert abs(modelos.prob_partido(0.63, 0.63, al_mejor_de=5) - 0.5) < 1e-9


def test_calibrar_reproduce_previa():
    for p in (0.3, 0.6, 0.85):
        pa, pb = modelos.calibrar_tenis(p)
        assert abs(modelos.prob_partido(pa, pb) - p) < 1e-3


def test_estado_tenis():
    assert modelos.estado_tenis([7, 4], [5, 3]) == (1, 0, 4, 3)
    assert modelos.estado_tenis([6, 6], [4, 7]) == (1, 1, 0, 0)
    assert modelos.estado_tenis([6, 3, 2], [7, 6, 1]) == (0, 2, 2, 1)


def test_tenis_ejemplo_instagram():
    # van der Merwe: favorito leve, ganó el 1er set 7-5 y va 4-3 → ~90%+
    p = modelos.prob_tenis_vivo(0.6, [7, 4], [5, 3])
    assert 0.85 < p < 0.99
    # ganó un set y va perdiendo el segundo 0-4 → baja bastante
    assert modelos.prob_tenis_vivo(0.6, [6, 0], [3, 4]) < p


def test_tiebreak_parejo():
    assert abs(modelos.prob_tiebreak(0.63, 0.63, True) - 0.5) < 1e-9


# ---------- ESPN + emparejar ----------
NBA_ESPN = {"events": [{"id": "1", "competitions": [{
    "status": {"period": 3, "displayClock": "4:10", "type": {"state": "in"}},
    "odds": [{"details": "LAL -4.5"}],
    "competitors": [
        {"homeAway": "home", "score": "80", "team": {"abbreviation": "LAL", "displayName": "Los Angeles Lakers",
                                                   "shortDisplayName": "Lakers", "location": "Los Angeles"}},
        {"homeAway": "away", "score": "88", "team": {"abbreviation": "DAL", "displayName": "Dallas Mavericks",
                                                   "shortDisplayName": "Mavericks", "location": "Dallas"}},
    ]}]}]}

NBA_KALSHI = [{"event_ticker": "KXNBAGAME-26DEC02DALLAL", "markets": [
    {"ticker": "KXNBAGAME-26DEC02DALLAL-DAL", "yes_sub_title": "Dallas", "status": "active",
     "yes_bid_dollars": "0.6200", "yes_ask_dollars": "0.6400"},
    {"ticker": "KXNBAGAME-26DEC02DALLAL-LAL", "yes_sub_title": "Los Angeles L", "status": "active",
     "yes_bid_dollars": "0.3600", "yes_ask_dollars": "0.3800"},
]}]


def test_emparejar_nba_y_evaluar():
    partidos = espn.partidos_nba(NBA_ESPN)
    assert partidos[0]["favorito"] == ("LAL", 4.5)
    emp = estrategia.emparejar(NBA_KALSHI, partidos, "nba")
    assert len(emp) == 1
    lados = {m["ticker"][-3:]: idx for m, idx in emp[0][2]}
    assert partidos[0]["equipos"][lados["DAL"]]["abrev"] == "DAL"
    ops = estrategia.evaluar(emp, "nba", {})
    dal = next(o for o in ops if o["nombre"] == "DAL")
    assert dal["confianza"] == "baja"  # sin precio previo guardado
    previas = {"KXNBAGAME-26DEC02DALLAL-DAL": {"p": 0.40, "ts": "x"}, "KXNBAGAME-26DEC02DALLAL-LAL": {"p": 0.60, "ts": "x"}}
    ops = estrategia.evaluar(emp, "nba", previas)
    dal = next(o for o in ops if o["nombre"] == "DAL")
    assert dal["confianza"] == "media" and 0.6 < dal["prob"] < 0.9


TENIS_ESPN = {"atp": {"events": [{"name": "UTR Pro Series", "groupings": [{"grouping": {"slug": "mens-singles"}, "competitions": [{
    "id": "9", "status": {"type": {"state": "in"}},
    "competitors": [
        {"athlete": {"displayName": "Wihan van der Merwe"}, "linescores": [{"value": 7}, {"value": 4}]},
        {"athlete": {"displayName": "Frederick McRae"}, "linescores": [{"value": 5}, {"value": 3}]},
    ]}]}]}]}}

TENIS_KALSHI = [{"event_ticker": "KXATPMATCH-X", "markets": [
    {"ticker": "KXATPMATCH-X-MCR", "yes_sub_title": "Frederick McRae", "status": "active",
     "yes_bid_dollars": "0.0800", "yes_ask_dollars": "0.1000"},
    {"ticker": "KXATPMATCH-X-VDM", "yes_sub_title": "Wihan van der Merwe", "status": "active",
     "yes_bid_dollars": "0.7800", "yes_ask_dollars": "0.8000"},
]}]


def test_emparejar_tenis_y_apuesta():
    partidos = espn.partidos_tenis(TENIS_ESPN)
    emp = estrategia.emparejar(TENIS_KALSHI, partidos, "tenis")
    assert len(emp) == 1
    previas = {"KXATPMATCH-X-VDM": {"p": 0.6, "ts": "x"}, "KXATPMATCH-X-MCR": {"p": 0.4, "ts": "x"}}
    ops = estrategia.evaluar(emp, "tenis", previas)
    vdm = next(o for o in ops if "Merwe" in o["nombre"])
    assert vdm["prob"] > 0.85 and estrategia.es_apuesta(vdm)


# ---------- cartera en práctica ----------
def test_ciclo_practica_take_profit_y_stop(monkeypatch):
    monkeypatch.setattr(config, "STOP_LOSS", 0.12)
    estado = {"previas": {}, "abiertas": [], "cerradas": []}
    avisos = []
    o = {"deporte": "nba", "evento": "E1", "ticker": "T1", "nombre": "DAL", "rival": "LAL",
         "marcador": "88-80", "prob": 0.75, "ask": 0.64, "ventaja": 0.11, "confianza": "media"}
    pos = cartera.abrir(estado, o, None, avisos)
    assert pos["contratos"] == 15 and pos["objetivo"] == 0.72 and pos["stop"] == 0.56
    assert cartera.abrir(estado, o, None, avisos) is None  # no dos veces el mismo partido
    cartera.revisar(estado, {"T1": {"status": "active", "yes_bid_dollars": "0.6800"}}, None, avisos)
    assert len(estado["abiertas"]) == 1
    cartera.revisar(estado, {"T1": {"status": "active", "yes_bid_dollars": "0.7300"}}, None, avisos)
    c = estado["cerradas"][0]
    assert c["motivo"] == "venta +12%" and c["ganancia"] == pytest.approx(15 * 0.08 - c["comision"], abs=0.01)
    assert avisos[0]["titulo"].startswith("Se comenzo") and avisos[-1]["titulo"].startswith("Gano")
    assert cartera.abrir(estado, o, None, avisos) is None  # ya cerrada: una sola apuesta por partido

    o2 = dict(o, evento="E2", ticker="T2")
    cartera.abrir(estado, o2, None, avisos)
    cartera.revisar(estado, {"T2": {"status": "active", "yes_bid_dollars": "0.5000"}}, None, avisos)
    assert estado["cerradas"][-1]["motivo"] .startswith("stop -") and estado["cerradas"][-1]["ganancia"] < 0
    assert avisos[-1]["titulo"].startswith("Perdio")


def test_objetivo_nunca_pasa_de_99():
    assert cartera.objetivos(0.85)[0] == 0.96


def test_fecha_ticker_y_no_emparejar_otra_fecha():
    from datetime import date
    assert estrategia.fecha_ticker("KXNBAGAME-26DEC02MINLAC") == date(2026, 12, 2)
    assert espn.fecha_este("2026-12-03T03:30Z") == date(2026, 12, 2)
    datos = {"events": [dict(NBA_ESPN["events"][0], date="2026-12-03T03:30Z")]}
    partidos = espn.partidos_nba(datos)
    otro_dia = [dict(NBA_KALSHI[0], event_ticker="KXNBAGAME-26DEC06DALLAL")]
    assert estrategia.emparejar(otro_dia, partidos, "nba") == []
    assert len(estrategia.emparejar(NBA_KALSHI, partidos, "nba")) == 1


def test_previa_24h_si_no_hay_guardada():
    mercados = [dict(m, previous_price_dollars=v) for m, v in zip(NBA_KALSHI[0]["markets"], ("0.4000", "0.6200"))]
    emp = estrategia.emparejar([dict(NBA_KALSHI[0], markets=mercados)], espn.partidos_nba(NBA_ESPN), "nba")
    dal = next(o for o in estrategia.evaluar(emp, "nba", {}) if o["nombre"] == "DAL")
    assert dal["confianza"] == "media"


# ---------- segunda opinión de las casas + movimiento de la línea ----------
import copy  # noqa: E402


def _nba_pre(odds):
    d = copy.deepcopy(NBA_ESPN)
    comp = d["events"][0]["competitions"][0]
    comp["status"] = {"period": 0, "displayClock": "12:00", "type": {"state": "pre"}}
    comp["odds"] = odds
    return d


def test_moneyline_formatos():
    assert espn.moneyline([{"moneyline": {"home": {"close": {"odds": "-150"}}, "away": {"close": {"odds": "+130"}}}}]) == \
        {"home": -150, "away": 130}
    assert espn.moneyline([{"homeTeamOdds": {"moneyLine": -200}, "awayTeamOdds": {"moneyLine": 170}}]) == \
        {"home": -200, "away": 170}
    assert espn.moneyline([{"details": "LAL -4.5"}]) is None
    assert espn.moneyline([{"moneyline": {"home": {"close": {"odds": "OFF"}}, "away": {"close": {"odds": "EVEN"}}}}]) is None


def test_previa_promedia_kalshi_y_casas():
    # LAL local -150 / DAL +130 → casas sin comisión LAL ~58%, DAL ~42%; Kalshi: DAL 63%, LAL 37%
    partidos = espn.partidos_nba(_nba_pre([{"details": "LAL -3.5",
        "moneyline": {"home": {"close": {"odds": "-150"}}, "away": {"close": {"odds": "+130"}}}}]))
    emp = estrategia.emparejar(NBA_KALSHI, partidos, "nba")
    previas = {}
    estrategia.guardar_previas(emp, previas, "t1")
    dal = previas["KXNBAGAME-26DEC02DALLAL-DAL"]
    assert dal["kalshi"] == 0.63 and abs(dal["casas"] - 0.4202) < 0.001
    assert abs(dal["p"] - (0.63 + dal["casas"]) / 2) < 0.001
    assert abs(previas["KXNBAGAME-26DEC02DALLAL-LAL"]["p"] + dal["p"] - 1) < 0.001


def test_previa_sin_casas_es_solo_kalshi():
    partidos = espn.partidos_nba(_nba_pre([{"details": "LAL -3.5"}]))
    emp = estrategia.emparejar(NBA_KALSHI, partidos, "nba")
    previas = {}
    estrategia.guardar_previas(emp, previas, "t1")
    assert previas["KXNBAGAME-26DEC02DALLAL-DAL"]["p"] == 0.63
    assert "casas" not in previas["KXNBAGAME-26DEC02DALLAL-DAL"]


def test_movimiento_de_linea_pide_mas_ventaja():
    partidos = espn.partidos_nba(_nba_pre([]))
    emp = estrategia.emparejar(NBA_KALSHI, partidos, "nba")
    # el bot vio a DAL en 75% al abrir; ahora está en 63% → bajó 12 puntos
    previas = {"KXNBAGAME-26DEC02DALLAL-DAL": {"p": 0.75, "ts": "t0"},
               "KXNBAGAME-26DEC02DALLAL-LAL": {"p": 0.25, "ts": "t0"}}
    estrategia.guardar_previas(emp, previas, "t1")
    assert previas["KXNBAGAME-26DEC02DALLAL-DAL"]["apertura"] == 0.75
    assert estrategia.movimiento(previas["KXNBAGAME-26DEC02DALLAL-DAL"]) == -0.12
    assert estrategia.movimiento(previas["KXNBAGAME-26DEC02DALLAL-LAL"]) == 0.12
    # la apertura no cambia en vueltas siguientes
    estrategia.guardar_previas(emp, previas, "t2")
    assert previas["KXNBAGAME-26DEC02DALLAL-DAL"]["apertura"] == 0.75
    # ya en vivo: DAL pide 5+3 = 8 puntos, LAL solo 5
    vivo = estrategia.emparejar(NBA_KALSHI, espn.partidos_nba(NBA_ESPN), "nba")
    ops = {o["nombre"]: o for o in estrategia.evaluar(vivo, "nba", previas)}
    assert ops["DAL"]["ventaja_requerida"] == 0.08 and ops["LAL"]["ventaja_requerida"] == 0.05
    o = dict(ops["DAL"], ventaja=0.06, ask=0.5, confianza="media")
    assert not estrategia.es_apuesta(o)
    assert estrategia.es_apuesta(dict(o, ventaja=0.09))


def test_sin_previa_usa_casas_antes_que_spread():
    d = copy.deepcopy(NBA_ESPN)
    d["events"][0]["competitions"][0]["odds"] = [{"details": "LAL -4.5",
        "homeTeamOdds": {"moneyLine": -150}, "awayTeamOdds": {"moneyLine": 130}}]
    p = espn.partidos_nba(d)[0]
    idx_dal = next(i for i, e in enumerate(p["equipos"]) if e["abrev"] == "DAL")
    assert abs(estrategia._previa_nba({"ticker": "x"}, p, idx_dal, {}) - 0.4202) < 0.001


def test_sin_stop_espera_al_final(monkeypatch):
    monkeypatch.setattr(config, "STOP_LOSS", 0)
    estado = {"previas": {}, "abiertas": [], "cerradas": []}
    avisos = []
    o = {"deporte": "nba", "evento": "E9", "ticker": "T9", "nombre": "DAL", "rival": "LAL",
         "marcador": "88-80", "prob": 0.75, "ask": 0.64, "ventaja": 0.11, "confianza": "media"}
    pos = cartera.abrir(estado, o, None, avisos)
    assert pos["stop"] == 0 and "Sin stop" in avisos[0]["cuerpo"]
    cartera.revisar(estado, {"T9": {"status": "active", "yes_bid_dollars": "0.3000"}}, None, avisos)
    assert len(estado["abiertas"]) == 1  # cae mucho pero no vende
    cartera.revisar(estado, {"T9": {"status": "finalized", "result": "yes"}}, None, avisos)
    assert estado["cerradas"][-1]["motivo"] == "terminó el partido" and estado["cerradas"][-1]["ganancia"] > 0


def test_registra_recorrido_del_precio():
    pos = {}
    cartera._registrar_precio(pos, 0.55)
    cartera._registrar_precio(pos, 0.55)  # mismo precio: no se repite
    cartera._registrar_precio(pos, 0.48)
    cartera._registrar_precio(pos, None)  # sin precio: no hace nada
    assert [r[1] for r in pos["recorrido"]] == [0.55, 0.48]
    assert pos["bid_minimo"] == 0.48 and pos["bid_maximo"] == 0.55


def test_tope_de_ventaja():
    o = {"ventaja": 0.08, "ask": 0.5, "confianza": "media"}
    assert estrategia.es_apuesta(o)
    assert estrategia.es_apuesta(dict(o, ventaja=0.10))
    assert not estrategia.es_apuesta(dict(o, ventaja=0.15))      # desacuerdo demasiado grande
    assert not estrategia.es_apuesta(dict(o, ventaja=0.04))
