"""Backtest del reel de Supertrend (10, 3) en oro de 1 minuto.

Reglas del reel:
  1. Gráfico de 1 min, Supertrend 10 y 3.
  2. Cambia a verde y la vela siguiente cierra encima -> compra (rojo -> venta).
  3. Stop en la línea, objetivo 1:2.
  4. Si la línea está plana y el precio la cruza una y otra vez, no se opera.
Datos: oro (GC=F) de 1 minuto, últimos ~29 días (lo máximo que da Yahoo en 1 minuto).
Costos: 0.30 de dólar por onza entre spread y comisión (típico en XAUUSD), por operación.
"""
import json

import numpy as np
import pandas as pd


COSTO = 0.30


def bajar():
    import yfinance as yf
    partes = []
    fin = pd.Timestamp.utcnow().floor("min")
    for k in range(4):   # Yahoo da 1 minuto en pedazos de 7 días, hasta 30 días atrás
        hasta = fin - pd.Timedelta(days=7 * k)
        desde = hasta - pd.Timedelta(days=7)
        d = yf.download("GC=F", interval="1m", start=desde.tz_localize(None), end=hasta.tz_localize(None),
                        auto_adjust=False, progress=False)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        if len(d):
            partes.append(d.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna())
    d = pd.concat(partes).sort_index()
    d = d[~d.index.duplicated()]
    d.index = d.index.tz_convert("America/New_York")
    return d


def supertrend(df, periodo=10, mult=3.0):
    h, l, c = df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy()
    n = len(df)
    tr = np.maximum(h - l, np.maximum(abs(h - np.r_[c[0], c[:-1]]), abs(l - np.r_[c[0], c[:-1]])))
    atr = pd.Series(tr).ewm(alpha=1 / periodo, adjust=False).mean().to_numpy()
    hl2 = (h + l) / 2
    arriba, abajo = hl2 + mult * atr, hl2 - mult * atr
    fa, fb = arriba.copy(), abajo.copy()
    dirc = np.ones(n, int)
    st = np.zeros(n)
    for i in range(1, n):
        fb[i] = abajo[i] if (abajo[i] > fb[i - 1] or c[i - 1] < fb[i - 1]) else fb[i - 1]
        fa[i] = arriba[i] if (arriba[i] < fa[i - 1] or c[i - 1] > fa[i - 1]) else fa[i - 1]
        if dirc[i - 1] == -1 and c[i] > fa[i - 1]:
            dirc[i] = 1
        elif dirc[i - 1] == 1 and c[i] < fb[i - 1]:
            dirc[i] = -1
        else:
            dirc[i] = dirc[i - 1]
        st[i] = fb[i] if dirc[i] == 1 else fa[i]
    return st, dirc


def backtest(df, filtro_plano=True, rr=2.0, ventana_cambios=30, max_cambios=1):
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    st, d = supertrend(df)
    n = len(df)
    cambios = np.r_[0, (d[1:] != d[:-1]).astype(int)]
    ops = []
    i = 11
    while i < n - 2:
        if cambios[i]:
            lado = d[i]
            s = i + 1   # vela siguiente
            # regla 2: la vela siguiente cierra del lado correcto de la línea (y la tendencia no se volteó)
            if d[s] == lado and ((lado == 1 and c[s] > st[s]) or (lado == -1 and c[s] < st[s])):
                # regla 4: línea plana / cruces repetidos -> más de max_cambios cambios en las últimas 30 velas
                agitado = cambios[max(0, i - ventana_cambios):i].sum() > max_cambios
                # huecos de datos (fin de semana / cierre diario) -> no operar
                hueco = (df.index[s] - df.index[i - 10]) > pd.Timedelta(minutes=20)
                if not (filtro_plano and agitado) and not hueco:
                    entrada = c[s]
                    stop = st[s]
                    riesgo = abs(entrada - stop)
                    if riesgo > 0.2:
                        obj = entrada + lado * rr * riesgo
                        res, t_sal = None, None
                        for t in range(s + 1, n):
                            if (df.index[t] - df.index[t - 1]) > pd.Timedelta(minutes=20):
                                res, t_sal = (c[t - 1] - entrada) * lado, t - 1   # cierre antes del hueco
                                break
                            if (lado == 1 and l[t] <= stop) or (lado == -1 and h[t] >= stop):
                                res, t_sal = -riesgo, t
                                break
                            if (lado == 1 and h[t] >= obj) or (lado == -1 and l[t] <= obj):
                                res, t_sal = rr * riesgo, t
                                break
                        if res is not None:
                            neto = res - COSTO
                            ops.append({"fecha": str(df.index[s]), "lado": "compra" if lado == 1 else "venta",
                                        "riesgo": round(float(riesgo), 2), "R": round(float(neto / riesgo), 2),
                                        "dolares_por_onza": round(float(neto), 2)})
                            i = t_sal
        i += 1
    return ops


def resumen(ops):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    g, p = d[d.R > 0].R.sum(), -d[d.R <= 0].R.sum()
    curva = d.R.cumsum()
    return {"operaciones": len(d), "aciertos_%": round(100 * (d.R > 0).mean(), 1),
            "factor_ganancia": round(float(g / p), 2) if p else None,
            "total_R": round(float(d.R.sum()), 1), "peor_caida_R": round(float((curva - curva.cummax()).min()), 1),
            "riesgo_medio_dolares_onza": round(float(d.riesgo.mean()), 2),
            "costo_en_R_promedio": round(float((COSTO / d.riesgo).mean()), 2)}


if __name__ == "__main__":
    df = bajar()
    res = {"_datos": {"desde": str(df.index[0]), "hasta": str(df.index[-1]), "velas": len(df)}}
    res["con_filtro_regla_4"] = resumen(backtest(df, True))
    res["sin_filtro"] = resumen(backtest(df, False))
    res["con_filtro_sin_costos"] = None
    global_costo = COSTO
    COSTO = 0.0
    res["con_filtro_sin_costos"] = resumen(backtest(df, True))
    print("===RESULTADO===")
    print(json.dumps(res, indent=1, ensure_ascii=False))
