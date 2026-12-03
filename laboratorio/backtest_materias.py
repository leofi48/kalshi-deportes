"""Prueba con datos pasados (backtest) de reglas simples en las materias primas de Kalshi.

Para cada mercado ya resuelto toma el precio de Kalshi un rato antes del cierre y simula:
  - comprar SÍ o NO a ese precio,
  - dejar la venta al +12% y el stop al -20% (con las velas siguientes),
  - o aguantar hasta el final.
Resta comisiones (7% · P · (1-P) al comprar y al salir con stop; la venta +12% es orden puesta, sin comisión).

Uso:  python laboratorio/backtest_materias.py --dias-hora 30 --dias-dia 60
Salida: laboratorio/resultados_materias.md y laboratorio/operaciones_materias.csv.gz
"""
import argparse
import csv
import gzip
import math
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

API = "https://api.elections.kalshi.com/trade-api/v2"
SERIES_HORA = ["KXGOLDH", "KXSILVERH", "KXWTIH"]
SERIES_DIA = ["KXGOLDD", "KXSILVERD", "KXCOPPERD", "KXWTI", "KXBRENTD", "KXNATGASD"]
NOMBRE = {"KXGOLDH": "Oro (hora)", "KXSILVERH": "Plata (hora)", "KXWTIH": "Petróleo WTI (hora)",
          "KXGOLDD": "Oro (día)", "KXSILVERD": "Plata (día)", "KXCOPPERD": "Cobre (día)",
          "KXWTI": "Petróleo WTI (día)", "KXBRENTD": "Petróleo Brent (día)", "KXNATGASD": "Gas natural (día)"}
# minutos antes del cierre en que se "entra"
OFFSETS_HORA = [60, 30, 15, 10, 5]
OFFSETS_DIA = [24 * 60, 12 * 60, 6 * 60, 3 * 60, 60]
TP, SL = 0.12, 0.20

s = requests.Session()
llamadas = 0


def get(ruta, params=None):
    global llamadas
    for intento in range(6):
        llamadas += 1
        try:
            r = s.get(API + ruta, params=params or {}, timeout=30)
        except requests.RequestException:
            time.sleep(2 + intento * 2)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(1 + intento * 2)
            continue
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        time.sleep(0.06)
        return r.json()
    return {}


def ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


def eventos_resueltos(serie, dias):
    limite = time.time() - dias * 86400
    salida, cursor = [], None
    while True:
        p = {"series_ticker": serie, "status": "settled", "limit": 200}
        if cursor:
            p["cursor"] = cursor
        d = get("/events", p)
        evs = d.get("events", [])
        for e in evs:
            if e.get("strike_date") and ts(e["strike_date"]) >= limite:
                salida.append(e)
        cursor = d.get("cursor")
        viejos = [e for e in evs if e.get("strike_date") and ts(e["strike_date"]) < limite]
        if not cursor or not evs or len(viejos) == len(evs):
            return salida


def mercados(evento):
    d = get("/markets", {"event_ticker": evento, "limit": 200})
    ms = d.get("markets", [])
    if not ms:
        d = get("/historical/markets", {"event_ticker": evento, "limit": 200})
        ms = d.get("markets", [])
    return ms


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def ohlc(c, campo, k):
    o = c.get(campo) or {}
    v = o.get(k + "_dollars")
    if v is None and o.get(k) is not None:
        v = float(o[k]) / 100
    return f(v)


def resultado(m):
    r = (m.get("result") or "").lower()
    if r == "yes":
        return 1.0
    if r == "no":
        return 0.0
    v = f(m.get("settlement_value_dollars"))
    return v


def comision(p):
    return 0.07 * p * (1 - p)


def sin_stop(entrada, camino, final):
    """Venta al +12% puesta; si nunca llega, se aguanta hasta el final."""
    tp = min(round(entrada * (1 + TP) + 0.004, 2), 0.99)
    fee_in = comision(entrada)
    for alto, _ in camino:
        if alto is not None and alto >= tp:
            return tp - entrada - fee_in, "tp"
    return final - entrada - fee_in, "final"


def simular(entrada, camino, final):
    """camino: lista de (bid_alto, bid_bajo) de las velas después de entrar. Devuelve (pnl_regla, pnl_aguantar, salida)."""
    tp = min(round(entrada * (1 + TP) + 0.004, 2), 0.99)
    sl = round(entrada * (1 - SL), 2)
    fee_in = comision(entrada)
    aguantar = final - entrada - fee_in
    for alto, bajo in camino:
        if bajo is not None and bajo <= sl:
            salida = max(sl - 0.01, 0.0)  # 1¢ de deslizamiento
            return salida - entrada - fee_in - comision(salida), aguantar, "stop"
        if alto is not None and alto >= tp:
            return tp - entrada - fee_in, aguantar, "tp"
    return aguantar, aguantar, "final"


def procesar(serie, ev, offsets, intervalo, filas):
    cierre = ts(ev["strike_date"])
    ms = {m["ticker"]: m for m in mercados(ev["event_ticker"])}
    if not ms:
        return
    ventana = max(offsets) + (10 if intervalo == 1 else 120)
    d = get(f"/series/{serie}/events/{ev['event_ticker']}/candlesticks",
            {"start_ts": cierre - ventana * 60, "end_ts": cierre, "period_interval": intervalo})
    for ticker, velas in zip(d.get("market_tickers", []), d.get("market_candlesticks", [])):
        m = ms.get(ticker)
        if not m or not velas:
            continue
        final = resultado(m)
        if final is None:
            continue
        velas = sorted(velas, key=lambda c: c.get("end_period_ts", 0))
        for off in offsets:
            t = cierre - off * 60
            antes = [c for c in velas if c.get("end_period_ts", 0) <= t]
            despues = [c for c in velas if c.get("end_period_ts", 0) > t]
            if not antes:
                continue
            c = antes[-1]
            bid, ask = ohlc(c, "yes_bid", "close"), ohlc(c, "yes_ask", "close")
            if not bid or not ask or ask <= bid or ask - bid > 0.10:
                continue  # sin libro o spread muy ancho
            camino_si = [(ohlc(v, "yes_bid", "high"), ohlc(v, "yes_bid", "low")) for v in despues]
            camino_no = []
            for v in despues:
                al, ah = ohlc(v, "yes_ask", "low"), ohlc(v, "yes_ask", "high")
                camino_no.append((None if al is None else 1 - al, None if ah is None else 1 - ah))
            for lado, entrada, camino, fin in (("SI", ask, camino_si, final), ("NO", 1 - bid, camino_no, 1 - final)):
                if not (0.01 <= entrada <= 0.99):
                    continue
                regla, aguantar, salida = simular(entrada, camino, fin)
                ss, salida_ss = sin_stop(entrada, camino, fin)
                filas.append({
                    "serie": serie, "evento": ev["event_ticker"], "ticker": ticker,
                    "min_antes": off, "lado": lado, "entrada": round(entrada, 4),
                    "gano": int(fin >= 0.5), "pnl_regla": round(regla, 4),
                    "pnl_aguantar": round(aguantar, 4), "salida": salida,
                    "pnl_sin_stop": round(ss, 4), "salida_sin_stop": salida_ss,
                })


TRAMOS = [(0.01, 0.05), (0.05, 0.15), (0.15, 0.30), (0.30, 0.50), (0.50, 0.70), (0.70, 0.80), (0.80, 0.90), (0.90, 0.95), (0.95, 1.00)]


def tramo(p):
    for lo, hi in TRAMOS:
        if lo <= p < hi:
            return f"{round(lo * 100)}-{round(hi * 100) - 1}¢"
    return None


def resumen(filas, eventos_por_serie):
    g = defaultdict(list)
    for r in filas:
        t = tramo(r["entrada"])
        if t:
            g[(r["serie"], r["min_antes"], r["lado"], t)].append(r)
    lin = ["# Prueba con datos pasados: materias primas en Kalshi", "",
           f"Generado {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Reglas: venta +{TP:.0%}, stop -{SL:.0%}, comisiones incluidas.",
           "Cada fila = comprar ese lado a ese precio, a esa distancia del cierre. Ganancia en centavos por contrato.",
           "Ojo: los ~40 mercados de un mismo evento se mueven juntos, así que cuentan menos de lo que parece.", ""]
    mejores = []
    for serie in SERIES_HORA + SERIES_DIA:
        claves = sorted([k for k in g if k[0] == serie], key=lambda k: (-k[1], k[2], k[3]))
        if not claves:
            continue
        lin += [f"## {NOMBRE[serie]} — {eventos_por_serie.get(serie, 0)} eventos", "",
                "| Antes del cierre | Lado | Precio | Casos | Ganó (real) | +12% con stop −20% | +12% sin stop | Aguantar al final | Llegó al +12% |",
                "|---|---|---|---|---|---|---|---|---|"]
        for k in claves:
            rs = g[k]
            n = len(rs)
            if n < 30:
                continue
            ev_n = len({r["evento"] for r in rs})
            pr = sum(r["pnl_regla"] for r in rs) / n
            ps = sum(r["pnl_sin_stop"] for r in rs) / n
            sds = math.sqrt(sum((r["pnl_sin_stop"] - ps) ** 2 for r in rs) / max(n - 1, 1))
            ag = sum(r["pnl_aguantar"] for r in rs) / n
            sd = math.sqrt(sum((r["pnl_regla"] - pr) ** 2 for r in rs) / max(n - 1, 1))
            err = sd / math.sqrt(max(ev_n, 1))  # error usando eventos, no mercados
            gano = sum(r["gano"] for r in rs) / n
            imp = sum(r["entrada"] for r in rs) / n
            tp = sum(r["salida_sin_stop"] == "tp" for r in rs) / n
            antes = f"{k[1] // 60} h" if k[1] >= 60 and serie in SERIES_DIA else f"{k[1]} min"
            lin.append(f"| {antes} | {k[2]} | {k[3]} | {n} ({ev_n} ev.) | {gano:.0%} vs {imp:.0%} | "
                       f"{pr * 100:+.2f}¢ | {ps * 100:+.2f}¢ | {ag * 100:+.2f}¢ | {tp:.0%} |")
            if ev_n >= 20 and 0.15 <= float(k[3].split("-")[0]) / 100 <= 0.89:
                mejores.append((ps / max(sds / math.sqrt(ev_n), 1e-9), ps, NOMBRE[serie], antes, k[2], k[3], ev_n))
        lin.append("")
    mejores.sort(reverse=True)
    lin[6:6] = ["## Las 10 combinaciones más prometedoras (venta +12% SIN stop, precios 15-89¢)", "",
                "| Mercado | Antes | Lado | Precio | Ganancia/contrato | Confianza (t) | Eventos |", "|---|---|---|---|---|---|---|"] + \
               [f"| {m[2]} | {m[3]} | {m[4]} | {m[5]} | {m[1] * 100:+.2f}¢ | {m[0]:.1f} | {m[6]} |" for m in mejores[:10]] + [""]
    return "\n".join(lin) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias-hora", type=int, default=30)
    ap.add_argument("--dias-dia", type=int, default=60)
    ap.add_argument("--salida", default="laboratorio")
    a = ap.parse_args()
    filas, eventos_por_serie = [], {}
    inicio = time.time()
    for serie, dias, offs, intervalo in ([(x, a.dias_hora, OFFSETS_HORA, 1) for x in SERIES_HORA]
                                         + [(x, a.dias_dia, OFFSETS_DIA, 60) for x in SERIES_DIA]):
        evs = eventos_resueltos(serie, dias)
        eventos_por_serie[serie] = len(evs)
        print(f"{serie}: {len(evs)} eventos", flush=True)
        for i, ev in enumerate(evs):
            try:
                procesar(serie, ev, offs, intervalo, filas)
            except Exception as e:
                print(f"  error en {ev.get('event_ticker')}: {e}", flush=True)
            if i % 100 == 0:
                print(f"  {i}/{len(evs)} · filas {len(filas)} · llamadas {llamadas} · {time.time() - inicio:.0f}s", flush=True)
    os.makedirs(a.salida, exist_ok=True)
    with gzip.open(os.path.join(a.salida, "operaciones_materias.csv.gz"), "wt", newline="") as fh:
        if filas:
            w = csv.DictWriter(fh, fieldnames=list(filas[0]))
            w.writeheader()
            w.writerows(filas)
    texto = resumen(filas, eventos_por_serie)
    with open(os.path.join(a.salida, "resultados_materias.md"), "w") as fh:
        fh.write(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(texto)
    print(f"Listo: {len(filas)} filas, {llamadas} llamadas, {time.time() - inicio:.0f}s")
    if not filas:
        sys.exit("No se obtuvo ningún dato.")


if __name__ == "__main__":
    main()
