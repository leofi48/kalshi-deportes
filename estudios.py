"""Backtest en NQ (MNQ) 5 min de dos estrategias publicadas en estudios académicos.

1. "Beat the Market" (Zarattini, Aziz, Barbon 2024) - zona de ruido.
   - Zona de ruido a cada hora del día = promedio, en los últimos 14 días, de cuánto se alejó el precio de la apertura
     hasta esa hora. Límite de arriba = máx(apertura, cierre de ayer) x (1 + ruido); de abajo = mín(...) x (1 - ruido).
   - Solo se revisa cada 30 minutos (10:00, 10:30, ... 15:30 NY). Precio arriba del límite -> compra; abajo -> venta.
   - Stop que se mueve: si está comprado y el precio cierra debajo del límite de arriba o del VWAP (el más alto), sale.
   - Todo se cierra a las 15:55. 1 contrato fijo (el estudio ajusta el tamaño por volatilidad; aquí no).
2. Momentum intradía (Gao, Han, Li, Zhou 2018, Journal of Financial Economics).
   - Si de cierre de ayer a las 10:00 NY el mercado subió -> compra a las 15:30 y vende al cierre (15:55). Si bajó, venta.
Costos: 2 ticks de deslizamiento + $1.24 de comisión = 1.12 puntos por operación (MNQ $2/punto).
"""
import json

import numpy as np
import pandas as pd

COSTO = 0.5 + 0.62
PUNTO = 2.0


def bajar():
    import yfinance as yf
    d = yf.download("NQ=F", interval="5m", period="60d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    d.index = d.index.tz_convert("America/New_York")
    return d


def sesiones(df):
    df = df.copy()
    df["min"] = df.index.hour * 60 + df.index.minute
    df["dia"] = df.index.date
    s = df[(df["min"] >= 570) & (df["min"] < 960)].copy()   # 9:30 a 15:55
    dias = [d for d, g in s.groupby("dia") if len(g) >= 70]
    return s[s.dia.isin(dias)]


def beat_the_market(s):
    dias = sorted(s.dia.unique())
    abre = s.groupby("dia").open.first()
    cierra = s.groupby("dia").close.last()
    mov = {}
    for d, g in s.groupby("dia"):
        mov[d] = (g.set_index("min").close / abre[d] - 1).abs()
    ops = []
    for k in range(15, len(dias)):
        d = dias[k]
        g = s[s.dia == d].set_index("min")
        ruido = pd.concat([mov[x] for x in dias[k - 14:k]], axis=1).mean(axis=1)
        o, pc = abre[d], cierra[dias[k - 1]]
        arriba = max(o, pc) * (1 + ruido)
        abajo = min(o, pc) * (1 - ruido)
        tp = (g.high + g.low + g.close) / 3
        vwap = (tp * g.volume).cumsum() / g.volume.cumsum().replace(0, np.nan)
        pos, entrada = 0, None
        for m in g.index:
            c = g.close[m]
            ultimo = m == g.index[-1]
            if pos and (ultimo or m % 30 == 0):
                salir = ultimo
                if pos == 1 and c < max(arriba.get(m, np.inf), vwap[m]):
                    salir = True
                if pos == -1 and c > min(abajo.get(m, -np.inf), vwap[m]):
                    salir = True
                if salir:
                    ops.append({"dia": str(d), "lado": pos, "pts": (c - entrada) * pos - COSTO})
                    pos = 0
            if not pos and not ultimo and m % 30 == 0 and m >= 600 and m <= 930 and m in arriba.index:
                if c > arriba[m]:
                    pos, entrada = 1, c
                elif c < abajo[m]:
                    pos, entrada = -1, c
    return ops


def gao(s):
    dias = sorted(s.dia.unique())
    cierra = s.groupby("dia").close.last()
    ops = []
    for k in range(1, len(dias)):
        d = dias[k]
        g = s[s.dia == d].set_index("min")
        if 595 not in g.index or 925 not in g.index:
            continue
        r1 = g.close[595] / cierra[dias[k - 1]] - 1   # cierre de la vela 9:55 = 10:00
        lado = 1 if r1 > 0 else -1
        ops.append({"dia": str(d), "lado": lado, "pts": (g.close.iloc[-1] - g.close[925]) * lado - COSTO})
    return ops


def resumen(ops):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    d["usd"] = d.pts * PUNTO
    g, p = d[d.usd > 0].usd.sum(), -d[d.usd <= 0].usd.sum()
    curva = d.usd.cumsum()
    mitad = len(d) // 2
    return {"operaciones": len(d), "dias": int(d.dia.nunique()), "aciertos_%": round(100 * (d.usd > 0).mean(), 1),
            "factor_ganancia": round(float(g / p), 2) if p else None,
            "total_$_1_contrato": round(float(d.usd.sum()), 0),
            "peor_caida_$": round(float((curva - curva.cummax()).min()), 0),
            "ganancia_media_$": round(float(d[d.usd > 0].usd.mean()), 0),
            "perdida_media_$": round(float(d[d.usd <= 0].usd.mean()), 0),
            "primera_mitad_$": round(float(d.usd.iloc[:mitad].sum()), 0),
            "segunda_mitad_$": round(float(d.usd.iloc[mitad:].sum()), 0)}


if __name__ == "__main__":
    s = sesiones(bajar())
    out = {"_datos": {"desde": str(s.index[0]), "hasta": str(s.index[-1]), "dias": int(s.dia.nunique())},
           "1_beat_the_market_zona_de_ruido": resumen(beat_the_market(s)),
           "2_momentum_intradia_Gao_2018": resumen(gao(s))}
    print("===RESULTADO===")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    print("===FIN===")
