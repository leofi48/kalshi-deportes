"""Empareja los mercados de Kalshi con los partidos de ESPN y busca apuestas con ventaja."""
import re
from datetime import date

from . import config, modelos

MESES = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}


def fecha_ticker(ticker):
    """KXNBAGAME-26DEC02MINLAC → date(2026, 12, 2)."""
    m = re.search(r"-(\d{2})([A-Z]{3})(\d{2})", ticker or "")
    if not m or m.group(2) not in MESES:
        return None
    return date(2000 + int(m.group(1)), MESES[m.group(2)], int(m.group(3)))
from .kalshi import precio

# abreviaturas de Kalshi que ESPN escribe distinto
ABREV_NBA = {"NYK": "NY", "GSW": "GS", "SAS": "SA", "NOP": "NO", "UTA": "UTAH", "WAS": "WSH", "BRK": "BKN", "PHO": "PHX"}


def _sub(m):
    return (m.get("yes_sub_title") or m.get("subtitle") or "").strip().lower()


def _abrev_ticker(m):
    t = m.get("ticker", "")
    return t.rsplit("-", 1)[-1].upper() if "-" in t else ""


def _coincide_equipo(m, eq):
    sub = _sub(m)
    if sub and any(sub == n or sub in n for n in eq["nombres"]):
        return True
    ab = _abrev_ticker(m)
    return bool(ab) and eq["abrev"].upper() in (ab, ABREV_NBA.get(ab, ab))


def _coincide_jugador(m, j):
    sub = _sub(m)
    return bool(j["apellido"]) and j["apellido"] in sub.split() or (j["nombre"].lower() == sub)


def emparejar(eventos, partidos, deporte):
    """Devuelve [(evento, partido, [(mercado, índice_en_partido), ...])] con los 2 lados emparejados."""
    salida = []
    for ev in eventos:
        mercados = [m for m in ev.get("markets", []) if m.get("status") in (None, "active", "open")]
        if len(mercados) != 2:
            continue
        f_ev = fecha_ticker(ev.get("event_ticker"))
        for p in partidos:
            if f_ev and p.get("fecha") and abs((p["fecha"] - f_ev).days) > (0 if deporte == "nba" else 1):
                continue
            lados = p["equipos"] if deporte == "nba" else p["jugadores"]
            if len(lados) != 2:
                continue
            f = _coincide_equipo if deporte == "nba" else _coincide_jugador
            a0, a1 = f(mercados[0], lados[0]), f(mercados[0], lados[1])
            b0, b1 = f(mercados[1], lados[0]), f(mercados[1], lados[1])
            if a0 and b1 and not a1:
                salida.append((ev, p, [(mercados[0], 0), (mercados[1], 1)]))
                break
            if a1 and b0 and not a0:
                salida.append((ev, p, [(mercados[0], 1), (mercados[1], 0)]))
                break
    return salida


def medio(m):
    b, a = precio(m, "yes_bid"), precio(m, "yes_ask")
    if b and a:
        return (a + b) / 2
    return precio(m, "last_price") or a or b


def prob_americana(c):
    """Cuota americana → probabilidad implícita (con comisión): -150 → 0.60, +130 → 0.435."""
    return -c / (-c + 100) if c < 0 else 100 / (c + 100)


def casas_sin_comision(p, idx0, idx1):
    """Probabilidad de las casas de apuestas para los dos lados, sin comisión. None si no hay cuota."""
    eqs = p.get("equipos") or []
    if len(eqs) != 2:
        return None
    c0, c1 = eqs[idx0].get("ml"), eqs[idx1].get("ml")
    if not c0 or not c1:
        return None
    a, b = prob_americana(c0), prob_americana(c1)
    return a / (a + b), b / (a + b)


def guardar_previas(emparejados, previas, ahora):
    """Antes de empezar el partido, guarda la probabilidad de cada lado (sin comisión).

    - kalshi: precio de Kalshi sin comisión.
    - casas: cuota de ganador de las casas de apuestas (ESPN/DraftKings) sin comisión, si la hay.
    - p: la que usa el modelo = promedio de las dos (o solo Kalshi si no hay cuota de casas).
    - apertura: el primer precio de Kalshi que vio el bot, para medir cuánto se movió la línea.
    """
    for ev, p, lados in emparejados:
        if p["estado"] != "pre":
            continue
        (m0, i0), (m1, i1) = lados
        x0, x1 = medio(m0), medio(m1)
        if not x0 or not x1:
            continue
        s = x0 + x1
        k = (x0 / s, x1 / s)
        casas = casas_sin_comision(p, i0, i1)
        for m, kp, cp in zip((m0, m1), k, casas or (None, None)):
            antes = previas.get(m["ticker"]) or {}
            apertura = antes.get("apertura", antes.get("kalshi", antes.get("p", kp)))
            final = kp if cp is None else (1 - config.PESO_CASAS) * kp + config.PESO_CASAS * cp
            d = {"p": round(final, 4), "kalshi": round(kp, 4), "apertura": round(apertura, 4), "ts": ahora}
            if cp is not None:
                d["casas"] = round(cp, 4)
            previas[m["ticker"]] = d


def movimiento(previa):
    """Cuánto se movió el precio de Kalshi antes del partido (último − primero). 0 si no se sabe."""
    if not previa or "apertura" not in previa or "kalshi" not in previa:
        return 0.0
    return round(previa["kalshi"] - previa["apertura"], 4)


def previa_24h(lados):
    """Si el bot no vio el partido antes de empezar, usa el precio de Kalshi de hace 24 h (sin comisión)."""
    x = [precio(m, "previous_price") for m, _ in lados]
    if not all(x) or sum(x) <= 0:
        return {}
    s = sum(x)
    return {m["ticker"]: {"p": round(v / s, 4), "ts": "24h"} for (m, _), v in zip(lados, x)}


def _previa_nba(m, p, idx, previas):
    if m["ticker"] in previas:
        return previas[m["ticker"]]["p"]
    casas = casas_sin_comision(p, idx, 1 - idx)
    if casas:
        return casas[0]
    if p.get("favorito"):
        abrev, pts = p["favorito"]
        eq = p["equipos"][idx]
        margen = pts if eq["abrev"].upper() == abrev else -pts
        return modelos.phi(margen / config.SIGMA_NBA)
    return None


def evaluar(emparejados, deporte, previas):
    """Para cada partido en vivo calcula la probabilidad del modelo y la ventaja de cada lado."""
    salida = []
    for ev, p, lados in emparejados:
        if p["estado"] != "in":
            continue
        if not all(m["ticker"] in previas for m, _ in lados):
            previas = {**previa_24h(lados), **previas}
        for m, idx in lados:
            ask = precio(m, "yes_ask")
            if not ask:
                continue
            confianza = "media"
            if deporte == "nba":
                eq, otro = p["equipos"][idx], p["equipos"][1 - idx]
                ventaja_pts = eq["puntos"] - otro["puntos"]
                mins = modelos.minutos_restantes_nba(p["periodo"], p["reloj"])
                previa = _previa_nba(m, p, idx, previas)
                if previa is None:
                    continue
                if m["ticker"] not in previas:
                    confianza = "baja"
                if mins < 2 and abs(ventaja_pts) <= 3:
                    confianza = "baja"
                prob = modelos.prob_nba(ventaja_pts, mins, previa)
                nombre, rival = eq["abrev"], otro["abrev"]
                marcador = f"{int(eq['puntos'])}-{int(otro['puntos'])}, cuarto {p['periodo']}, quedan {p['reloj']}"
            else:
                j, otro = p["jugadores"][idx], p["jugadores"][1 - idx]
                if not j["juegos"]:
                    continue
                if m["ticker"] not in previas:
                    continue  # sin precio de antes del partido no hay base confiable
                previa = previas[m["ticker"]]["p"]
                saca = j["saca"] if isinstance(j.get("saca"), bool) else None
                prob = modelos.prob_tenis_vivo(previa, j["juegos"], otro["juegos"], p["mejor_de"], saca_a=saca)
                nombre, rival = j["nombre"], otro["nombre"]
                marcador = " ".join(f"{a}-{b}" for a, b in zip(j["juegos"], otro["juegos"]))
            mov = movimiento(previas.get(m["ticker"]))
            requerida = config.VENTAJA_MINIMA
            if mov <= -config.MOVIMIENTO_FUERTE:
                requerida += config.VENTAJA_EXTRA  # el mercado se fue en contra de este lado antes del partido
            salida.append({
                "deporte": deporte,
                "movimiento": mov,
                "ventaja_requerida": round(requerida, 4),
                "evento": ev.get("event_ticker"),
                "ticker": m["ticker"],
                "nombre": nombre,
                "rival": rival,
                "marcador": marcador,
                "prob": round(prob, 4),
                "ask": ask,
                "ventaja": round(prob - ask, 4),
                "confianza": confianza,
            })
    return salida


def es_apuesta(o):
    return (o["ventaja"] >= o.get("ventaja_requerida", config.VENTAJA_MINIMA)
            and (config.VENTAJA_MAXIMA <= 0 or o["ventaja"] <= config.VENTAJA_MAXIMA)
            and config.PRECIO_MINIMO <= o["ask"] <= config.PRECIO_MAXIMO
            and o["confianza"] != "baja")
