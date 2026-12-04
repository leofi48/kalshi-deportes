"""Backtest del reel de @asimetricos_traders: rebote en nivel fuerte con confirmación del 50%.

Reglas (compra; la venta es lo mismo al revés):
  1. Nivel fuerte = mínimo de la semana pasada (máximo para ventas), todavía sin tocar esta semana.
  2. El precio llega al nivel. Variante "vela enorme": la vela que toca debe medir 1.5 veces el ATR(14) o más.
  3. Mitad = 50% del cuerpo de esa vela. Si en las siguientes 6 velas una CIERRA encima de la mitad -> compra al cierre.
     Si antes de eso una vela cierra por debajo del nivel menos 0.5 ATR, el nivel se rompió -> no se opera.
  4. Stop: debajo del mínimo más bajo desde que tocó el nivel, menos 0.1 ATR.
  5. Take profit: el máximo de las 20 velas antes de la caída ("los dos máximos de arriba").
  6. Si no llega a nada en 5 días (120 velas), se cierra.
Datos: 1 hora, ~2 años (Yahoo). Costos: oro 0.30 por onza; MNQ 2 ticks de deslizamiento + $1.24 de comisión ($2/punto).
"""
import json

import numpy as np
import pandas as pd


def bajar(sim):
    import yfinance as yf
    d = yf.download(sim, interval="1h", period="730d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    d.index = d.index.tz_convert("America/New_York")
    return d


def atr(df, n=14):
    h, l, c = df.high, df.low, df.close
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def backtest(df, costo_pts, vela_enorme=True, ventana=6, max_barras=120, rr_min=0.0):
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    a = atr(df)
    n = len(df)
    # semana de trading empieza el domingo 18:00 NY -> correr 6 horas para agrupar
    semana = (df.index + pd.Timedelta(hours=6)).to_period("W-SAT")
    sem = semana.astype(str).to_numpy()
    tabla = pd.DataFrame({"s": sem, "h": h, "l": l}).groupby("s", sort=False).agg(h=("h", "max"), l=("l", "min"))
    claves = list(tabla.index)
    previa = {claves[k]: (tabla.h.iloc[k - 1], tabla.l.iloc[k - 1]) for k in range(1, len(claves))}
    ops = []
    usado = set()
    i = 25
    while i < n - 2:
        s = sem[i]
        if s not in previa:
            i += 1
            continue
        max_prev, min_prev = previa[s]
        hecho = False
        for lado, nivel in ((1, min_prev), (-1, max_prev)):
            if (s, lado) in usado:
                continue
            toca = l[i] <= nivel if lado == 1 else h[i] >= nivel
            if not toca:
                continue
            usado.add((s, lado))   # el primer toque de la semana es el que cuenta
            cuerpo_ok = (c[i] < o[i]) if lado == 1 else (c[i] > o[i])
            if vela_enorme and (not cuerpo_ok or (h[i] - l[i]) < 1.5 * a[i - 1]):
                continue
            mitad = (o[i] + c[i]) / 2
            extremo = l[i] if lado == 1 else h[i]
            ent = None
            for t in range(i + 1, min(n, i + 1 + ventana)):
                extremo = min(extremo, l[t]) if lado == 1 else max(extremo, h[t])
                if (lado == 1 and c[t] < nivel - 0.5 * a[i]) or (lado == -1 and c[t] > nivel + 0.5 * a[i]):
                    break   # rompió el nivel
                if (lado == 1 and c[t] > mitad) or (lado == -1 and c[t] < mitad):
                    ent = t
                    break
            if ent is None:
                continue
            entrada = c[ent]
            stop = extremo - lado * 0.1 * a[i]
            riesgo = abs(entrada - stop)
            objetivo = h[i - 20:i].max() if lado == 1 else l[i - 20:i].min()
            premio = (objetivo - entrada) * lado
            if riesgo <= 0 or premio <= rr_min * riesgo:
                continue
            res, t_sal = None, None
            for t in range(ent + 1, min(n, ent + 1 + max_barras)):
                if (lado == 1 and l[t] <= stop) or (lado == -1 and h[t] >= stop):
                    res, t_sal = -riesgo, t
                    break
                if (lado == 1 and h[t] >= objetivo) or (lado == -1 and l[t] <= objetivo):
                    res, t_sal = premio, t
                    break
            if res is None:
                t_sal = min(n - 1, ent + max_barras)
                res = (c[t_sal] - entrada) * lado
            neto = res - costo_pts
            ops.append({"fecha": str(df.index[ent]), "lado": "compra" if lado == 1 else "venta",
                        "riesgo": round(float(riesgo), 2), "premio_R": round(float(premio / riesgo), 2),
                        "R": round(float(neto / riesgo), 2)})
            i = t_sal
            hecho = True
            break
        i += 1 if not hecho else 1
    return ops


def resumen(ops, por_punto=None):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    g, p = d[d.R > 0].R.sum(), -d[d.R <= 0].R.sum()
    curva = d.R.cumsum()
    r = {"operaciones": len(d), "aciertos_%": round(100 * (d.R > 0).mean(), 1),
         "factor_ganancia": round(float(g / p), 2) if p else None,
         "total_R": round(float(d.R.sum()), 1), "promedio_R": round(float(d.R.mean()), 2),
         "peor_caida_R": round(float((curva - curva.cummax()).min()), 1),
         "premio_medio_R": round(float(d.premio_R.median()), 2),
         "compras": int((d.lado == "compra").sum()), "ventas": int((d.lado == "venta").sum())}
    if por_punto:
        r["riesgo_medio_$_1_contrato"] = round(float(d.riesgo.mean() * por_punto), 0)
    return r


if __name__ == "__main__":
    salida = {}
    for nombre, sim, costo, por_punto in (("ORO", "GC=F", 0.30, None), ("MNQ", "NQ=F", 0.5 + 1.24 / 2, 2.0)):
        df = bajar(sim)
        r = {"_datos": {"desde": str(df.index[0]), "hasta": str(df.index[-1]), "velas": len(df)}}
        r["reglas_del_video_vela_enorme"] = resumen(backtest(df, costo, True), por_punto)
        r["cualquier_vela_que_toque"] = resumen(backtest(df, costo, False), por_punto)
        r["vela_enorme_y_premio_minimo_1R"] = resumen(backtest(df, costo, True, rr_min=1.0), por_punto)
        # mitad de los datos (para ver si es estable)
        mitad = len(df) // 2
        r["vela_enorme_primer_anio"] = resumen(backtest(df.iloc[:mitad], costo, True), por_punto)
        r["vela_enorme_segundo_anio"] = resumen(backtest(df.iloc[mitad:], costo, True), por_punto)
        salida[nombre] = r
    print("===RESULTADO===")
    print(json.dumps(salida, indent=1, ensure_ascii=False))
    print("===FIN===")
