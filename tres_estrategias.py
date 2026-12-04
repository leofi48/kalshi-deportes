"""Backtest de 3 estrategias clásicas de libros en NQ (MNQ) de 5 minutos, últimos ~60 días.

1. Ruptura del rango de apertura (ORB 15 min) - Andrew Aziz.
   Rango = máximo/mínimo de 9:30-9:45 NY. Primera vela de 5 min que CIERRA fuera del rango antes de las 11:30 -> entra.
   Stop: mitad del rango. Objetivo 2R. Salida obligatoria 15:55.
2. Rebote en el VWAP a favor de la tendencia - Andrew Aziz.
   10:00-14:00. Las 6 velas anteriores cerraron del mismo lado del VWAP; una vela toca el VWAP y cierra del lado de la
   tendencia -> entra al cierre. Stop: extremo de esa vela +/- 1 pt. Objetivo 2R. Máx. 2 por día.
3. Triple pantalla - Alexander Elder.
   Marea: EMA 13 de 1 hora subiendo (bajando). Ola: Force Index EMA(2) de 5 min negativo (positivo) = retroceso.
   Entrada: orden stop 1 tick arriba del máximo (abajo del mínimo) de la vela de la señal, válida 1 vela.
   Stop: extremo de las últimas 2 velas. Objetivo 2R. 9:45-15:00. Máx. 3 por día.
Costos por operación: 2 ticks de deslizamiento + comisión $1.24 = 1.12 puntos (MNQ $2 por punto).
"""
import json

import numpy as np
import pandas as pd

COSTO = 0.5 + 0.62
PUNTO = 2.0
RR = 2.0


def bajar():
    import yfinance as yf
    d = yf.download("NQ=F", interval="5m", period="60d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    d.index = d.index.tz_convert("America/New_York")
    return d


def manejar(df, t0, lado, entrada, stop, hora_fin=15 + 55 / 60):
    """Sigue la operación desde la vela t0+1. Stop primero si una vela toca los dos (conservador)."""
    h, l, c = df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy()
    hora = df.hora.to_numpy()
    dia = df.dia.to_numpy()
    riesgo = abs(entrada - stop)
    obj = entrada + lado * RR * riesgo
    for t in range(t0 + 1, len(df)):
        if dia[t] != dia[t0] or hora[t] >= hora_fin:
            return (c[t - 1] - entrada) * lado, t - 1
        if (lado == 1 and l[t] <= stop) or (lado == -1 and h[t] >= stop):
            return -riesgo, t
        if (lado == 1 and h[t] >= obj) or (lado == -1 and l[t] <= obj):
            return RR * riesgo, t
    return (c[-1] - entrada) * lado, len(df) - 1


def registrar(ops, df, t, lado, riesgo, res):
    neto = res - COSTO
    ops.append({"fecha": str(df.index[t]), "lado": "compra" if lado == 1 else "venta",
                "riesgo_pts": round(float(riesgo), 2), "R": round(float(neto / riesgo), 2),
                "dolares": round(float(neto * PUNTO), 2)})


def orb(df):
    ops = []
    for dia, g in df.groupby("dia"):
        r = g[(g.hora >= 9.5) & (g.hora < 9.75)]
        if len(r) < 3:
            continue
        alto, bajo = r.high.max(), r.low.min()
        mitad = (alto + bajo) / 2
        for ts, fila in g[(g.hora >= 9.75) & (g.hora < 11.5)].iterrows():
            lado = 1 if fila.close > alto else (-1 if fila.close < bajo else 0)
            if lado:
                t = df.index.get_loc(ts)
                riesgo = abs(fila.close - mitad)
                if riesgo >= 2:
                    res, _ = manejar(df, t, lado, fila.close, mitad)
                    registrar(ops, df, t, lado, riesgo, res)
                break
    return ops


def vwap_rebote(df):
    ops = []
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    hora, dia = df.hora.to_numpy(), df.dia.to_numpy()
    tp = (df.high + df.low + df.close) / 3
    sesion = (df.hora >= 9.5) & (df.hora < 16)
    pv = (tp * df.volume).where(sesion, 0).groupby(df.dia).cumsum()
    vv = df.volume.where(sesion, 0).groupby(df.dia).cumsum()
    vwap = (pv / vv.replace(0, np.nan)).to_numpy()
    libre, por_dia = -1, {}
    for t in range(7, len(df)):
        if t <= libre or not (10 <= hora[t] < 14) or por_dia.get(dia[t], 0) >= 2 or np.isnan(vwap[t]):
            continue
        prev = slice(t - 6, t)
        if (dia[t - 6] != dia[t]) or np.isnan(vwap[prev]).any():
            continue
        if (c[prev] > vwap[prev]).all() and l[t] <= vwap[t] < c[t]:
            lado, stop = 1, l[t] - 1
        elif (c[prev] < vwap[prev]).all() and h[t] >= vwap[t] > c[t]:
            lado, stop = -1, h[t] + 1
        else:
            continue
        riesgo = abs(c[t] - stop)
        if riesgo < 2:
            continue
        res, libre = manejar(df, t, lado, c[t], stop)
        registrar(ops, df, t, lado, riesgo, res)
        por_dia[dia[t]] = por_dia.get(dia[t], 0) + 1
    return ops


def triple_pantalla(df):
    ops = []
    o, h, l, c, v = (df[x].to_numpy() for x in ("open", "high", "low", "close", "volume"))
    hora, dia = df.hora.to_numpy(), df.dia.to_numpy()
    h1 = df.close.resample("1h").last().dropna()
    ema = h1.ewm(span=13, adjust=False).mean()
    marea = np.sign(ema.diff())
    marea.index = marea.index + pd.Timedelta(hours=1)   # solo horas ya cerradas
    marea = marea.reindex(df.index, method="ffill").fillna(0).to_numpy()
    fi = pd.Series((c - np.r_[c[0], c[:-1]]) * v).ewm(span=2, adjust=False).mean().to_numpy()
    libre, por_dia = -1, {}
    for t in range(3, len(df) - 1):
        if t <= libre or not (9.75 <= hora[t] < 15) or por_dia.get(dia[t], 0) >= 3:
            continue
        if marea[t] > 0 and fi[t] < 0:
            lado, gatillo, stop = 1, h[t] + 0.25, min(l[t], l[t - 1]) - 0.25
        elif marea[t] < 0 and fi[t] > 0:
            lado, gatillo, stop = -1, l[t] - 0.25, max(h[t], h[t - 1]) + 0.25
        else:
            continue
        s = t + 1
        if dia[s] != dia[t]:
            continue
        toca = h[s] >= gatillo if lado == 1 else l[s] <= gatillo
        if not toca:
            continue
        entrada = max(gatillo, o[s]) if lado == 1 else min(gatillo, o[s])
        riesgo = abs(entrada - stop)
        if riesgo < 2:
            continue
        # si en la misma vela de entrada toca el stop -> pérdida
        if (lado == 1 and l[s] <= stop) or (lado == -1 and h[s] >= stop):
            res, libre = -riesgo, s
        else:
            res, libre = manejar(df, s, lado, entrada, stop)
        registrar(ops, df, s, lado, riesgo, res)
        por_dia[dia[t]] = por_dia.get(dia[t], 0) + 1
    return ops


def resumen(ops):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    g, p = d[d.dolares > 0].dolares.sum(), -d[d.dolares <= 0].dolares.sum()
    curva = d.dolares.cumsum()
    mitad = len(d) // 2
    return {"operaciones": len(d), "aciertos_%": round(100 * (d.dolares > 0).mean(), 1),
            "factor_ganancia": round(float(g / p), 2) if p else None,
            "total_$_1_contrato": round(float(d.dolares.sum()), 0),
            "total_R": round(float(d.R.sum()), 1),
            "peor_caida_$": round(float((curva - curva.cummax()).min()), 0),
            "riesgo_medio_$": round(float(d.riesgo_pts.mean() * PUNTO), 0),
            "primera_mitad_R": round(float(d.R.iloc[:mitad].sum()), 1),
            "segunda_mitad_R": round(float(d.R.iloc[mitad:].sum()), 1)}


def preparar(df):
    df = df.copy()
    df["hora"] = df.index.hour + df.index.minute / 60
    df["dia"] = df.index.date
    return df


if __name__ == "__main__":
    df = preparar(bajar())
    out = {"_datos": {"desde": str(df.index[0]), "hasta": str(df.index[-1]), "dias": int(df.dia.nunique())},
           "1_ORB_15min_Aziz": resumen(orb(df)),
           "2_rebote_VWAP_Aziz": resumen(vwap_rebote(df)),
           "3_triple_pantalla_Elder": resumen(triple_pantalla(df))}
    print("===RESULTADO===")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    print("===FIN===")
