"""Backtest combinado: Barrida NY (5 min) + Zona de Ruido (15 min) en la MISMA cuenta, 1 contrato MNQ cada una.

Barrida: copia de "Backtest Barrida NY (MNQ 5m)" con sus valores por defecto (Londres o Tokio, objetivo mitad de
Londres, R fijo 2, margen 4 ticks, stop máximo 60 pts, ventana 9:30-11:00 NY, cierre 16:00).
Zona de Ruido: versión 5 (no entra mientras la barrida tenga operación abierta o todavía pueda entrar).
Costos por operación: comisión $0.62 x 2 + 1 tick de deslizamiento por lado = $2.24.
"""
import json

import numpy as np
import pandas as pd

PUNTO = 2.0
COSTO = 1.24 + 2 * 0.25 * PUNTO
TICK = 0.25


def bajar():
    import yfinance as yf
    d = yf.download("NQ=F", interval="5m", period="60d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna()
    d.index = d.index.tz_convert("America/New_York")
    return d


def en(t, a, b):
    """t = minutos desde medianoche; sesión [a, b) en minutos (b puede ser 1440)."""
    return (t >= a) & (t < b)


def barrida(df):
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    m = (df.index.hour * 60 + df.index.minute).to_numpy()
    inTok, inLon = en(m, 1200, 1440), en(m, 120, 300)
    inWin, inDay = en(m, 570, 660), en(m, 570, 960)
    n = len(df)
    tokH = tokL = lonH = lonL = np.nan
    upLvl = dnLvl = np.nan
    sweptUp = sweptDn = False
    sweepHi = sweepLo = np.nan
    traded = False
    pos, sl, tp, ent, t_ent = 0, np.nan, np.nan, np.nan, None
    estado = np.zeros(n, int)
    ops = []
    for i in range(n):
        # sesiones
        if inTok[i] and (i == 0 or not inTok[i - 1]):
            tokH, tokL = h[i], l[i]
        elif inTok[i]:
            tokH, tokL = max(tokH, h[i]), min(tokL, l[i])
        if inLon[i] and (i == 0 or not inLon[i - 1]):
            lonH, lonL = h[i], l[i]
        elif inLon[i]:
            lonH, lonL = max(lonH, h[i]), min(lonL, l[i])
        # salidas de la operación abierta (desde la vela siguiente a la entrada)
        if pos != 0 and i > t_ent:
            salida = None
            if pos > 0:
                if l[i] <= sl:
                    salida = sl
                elif h[i] >= tp:
                    salida = tp
            else:
                if h[i] >= sl:
                    salida = sl
                elif l[i] <= tp:
                    salida = tp
            if salida is None and not inDay[i]:
                salida = c[i]
            if salida is not None:
                ops.append({"estrategia": "barrida", "entrada_t": str(df.index[t_ent]), "salida_t": str(df.index[i]),
                            "usd": (salida - ent) * pos * PUNTO - COSTO})
                pos = 0
        # inicio de la ventana
        if inWin[i] and (i == 0 or not inWin[i - 1]):
            op = o[i]
            upLvl = dnLvl = np.nan
            if not np.isnan(lonH) and lonH > op:
                upLvl = lonH
            if not np.isnan(tokH) and tokH > op:
                upLvl = tokH if np.isnan(upLvl) else min(upLvl, tokH)
            if not np.isnan(lonL) and lonL < op:
                dnLvl = lonL
            if not np.isnan(tokL) and tokL < op:
                dnLvl = tokL if np.isnan(dnLvl) else max(dnLvl, tokL)
            sweptUp = sweptDn = False
            sweepHi = sweepLo = np.nan
            traded = False
        buf = 4 * TICK
        lonMid = (lonH + lonL) / 2
        if inWin[i] and not traded and pos == 0:
            if not np.isnan(upLvl) and h[i] > upLvl:
                sweptUp = True
                sweepHi = h[i] if np.isnan(sweepHi) else max(sweepHi, h[i])
            if not np.isnan(dnLvl) and l[i] < dnLvl:
                sweptDn = True
                sweepLo = l[i] if np.isnan(sweepLo) else min(sweepLo, l[i])
            if sweptUp and c[i] < upLvl:
                e = c[i]
                s = sweepHi + buf
                risk = s - e
                t = lonMid
                if np.isnan(t) or t >= e:
                    t = e - 2.0 * risk
                if 0 < risk <= 60:
                    pos, sl, tp, ent, t_ent, traded = -1, s, t, e, i, True
            elif sweptDn and c[i] > dnLvl:
                e = c[i]
                s = sweepLo - buf
                risk = e - s
                t = lonMid
                if np.isnan(t) or t <= e:
                    t = e + 2.0 * risk
                if 0 < risk <= 60:
                    pos, sl, tp, ent, t_ent, traded = 1, s, t, e, i, True
        estado[i] = 1 if pos != 0 else (2 if inWin[i] and not traded else 0)
    return ops, pd.Series(estado, index=df.index)


def zona(df5, estado_barrida, filtro=True, dias=14, cada=30):
    # velas de 15 minutos (etiqueta = inicio de la vela)
    d = df5.resample("15min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    # estado de la barrida al cierre de cada vela de 15 min = estado de la última vela de 5 min dentro
    eb = estado_barrida.resample("15min", label="left", closed="left").last().reindex(d.index).fillna(0).astype(int)
    m = (d.index.hour * 60 + d.index.minute).to_numpy()
    d["dia"] = d.index.date
    s = d[(m >= 570) & (m < 960)].copy()
    s["min"] = s.index.hour * 60 + s.index.minute - 570
    s["eb"] = eb.reindex(s.index).to_numpy()
    dias_l = [x for x, g in s.groupby("dia") if len(g) >= 20]
    s = s[s.dia.isin(dias_l)]
    abre = s.groupby("dia").open.first()
    cierra = s.groupby("dia").close.last()
    mov = {x: (g.set_index("min").close / abre[x] - 1).abs() for x, g in s.groupby("dia")}
    ops = []
    for k in range(dias + 1, len(dias_l)):
        x = dias_l[k]
        g = s[s.dia == x].set_index("min")
        ruido = pd.concat([mov[y] for y in dias_l[k - dias:k]], axis=1).mean(axis=1)
        op, pc = abre[x], cierra[dias_l[k - 1]]
        arriba = max(op, pc) * (1 + ruido)
        abajo = min(op, pc) * (1 - ruido)
        tp_ = (g.high + g.low + g.close) / 3
        vw = (tp_ * g.volume).cumsum() / g.volume.cumsum().replace(0, np.nan)
        pos, ent, t_ent = 0, None, None
        for mm in g.index:
            c = g.close[mm]
            mc = mm + 15                      # minutos desde 9:30 al cierre de la vela
            revisar = mc % cada == 0
            ultima = mc >= 390
            if pos and ultima:
                ops.append({"estrategia": "zona", "entrada_t": str(t_ent), "salida_t": str(x),
                            "usd": (c - ent) * pos * PUNTO - COSTO})
                pos = 0
                continue
            if pos and revisar and mm in arriba.index and not np.isnan(arriba[mm]):
                tope_c = max(arriba[mm], vw[mm] if not np.isnan(vw[mm]) else -np.inf)
                tope_v = min(abajo[mm], vw[mm] if not np.isnan(vw[mm]) else np.inf)
                if (pos > 0 and c < tope_c) or (pos < 0 and c > tope_v):
                    ops.append({"estrategia": "zona", "entrada_t": str(t_ent), "salida_t": str(x),
                                "usd": (c - ent) * pos * PUNTO - COSTO})
                    pos = 0
            if (not pos and revisar and 30 <= mc <= 360 and mm in arriba.index and not np.isnan(arriba[mm])
                    and (not filtro or g.eb[mm] == 0)):
                if c > arriba[mm]:
                    pos, ent, t_ent = 1, c, f"{x} {mc}"
                elif c < abajo[mm]:
                    pos, ent, t_ent = -1, c, f"{x} {mc}"
    return ops


def stats(ops):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    d["dia"] = d.entrada_t.str.slice(0, 10)
    g, p = d[d.usd > 0].usd.sum(), -d[d.usd <= 0].usd.sum()
    curva = d.usd.cumsum()
    diario = d.groupby("dia").usd.sum()
    return {"operaciones": len(d), "aciertos_%": round(100 * (d.usd > 0).mean(), 1),
            "factor_ganancia": round(float(g / p), 2) if p else None,
            "total_$": round(float(d.usd.sum()), 0),
            "peor_caida_$": round(float((curva - curva.cummax()).min()), 0),
            "peor_dia_$": round(float(diario.min()), 0), "mejor_dia_$": round(float(diario.max()), 0),
            "dias_operados": int(len(diario)),
            "dias_perdiendo_mas_de_300": int((diario < -300).sum()),
            "dias_perdiendo_mas_de_500": int((diario < -500).sum())}


if __name__ == "__main__":
    df = bajar()
    ob, est = barrida(df)
    oz_f = zona(df, est, filtro=True)
    oz_sin = zona(df, est, filtro=False)
    # combinado: ordenar por día de entrada
    comb = sorted(ob + oz_f, key=lambda r: r["entrada_t"][:10])
    out = {"_datos": {"desde": str(df.index[0]), "hasta": str(df.index[-1])},
           "barrida_sola": stats(ob),
           "zona_sola_con_filtro": stats(oz_f),
           "zona_sin_filtro": stats(oz_sin),
           "LAS_DOS_JUNTAS": stats(comb),
           "barrida_desde_11_oct_(para_comparar_con_TradingView)": stats([r for r in ob if r["entrada_t"][:10] >= "2026-10-11"])}
    print("===RESULTADO===")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    print("===FIN===")
