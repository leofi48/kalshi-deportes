"""Backtest del "Modelo de entrada por liquidez" (SMC) en NQ (MNQ) de 5 minutos.

Reglas (venta; la compra es lo mismo al revés):
  1. Barrida: una vela sube por encima del último máximo de swing (fractal 2-2) -> se barre la liquidez.
  2. CHOCH: dentro de 24 velas, una vela CIERRA por debajo del último mínimo de swing que había antes de la barrida.
  3. Order Block: la última vela alcista entre la barrida y el CHOCH. Debe haber un FVG bajista en esa caída.
  4. Entrada: orden límite de venta en la parte de abajo del Order Block, si el precio regresa en las siguientes 36 velas.
  5. Stop: arriba del máximo de la barrida / Order Block (+0.5 pts). Objetivo: 1.5 R.
  6. Salida obligatoria a las 15:55 hora de Nueva York. Máximo 2 operaciones por día, una a la vez.
Filtros opcionales: SMT con ES (ES NO barre su máximo cuando NQ sí), tendencia de 1 hora (EMA 50).
Costos por operación (1 contrato MNQ, $2 por punto): comisión $1.24 ida y vuelta + 1 tick de deslizamiento por lado.
"""
import json
import sys

import numpy as np
import pandas as pd

PUNTO = 2.0          # MNQ: $2 por punto
TICK = 0.25
COMISION = 1.24      # ida y vuelta
RR = 1.5
VENTANA_CHOCH = 24
VENTANA_ENTRADA = 36
COLCHON_STOP = 0.5


def swings(h, l, k=2):
    """Máximos y mínimos de swing confirmados k velas después."""
    n = len(h)
    sh = np.zeros(n, bool)
    sl = np.zeros(n, bool)
    for i in range(k, n - k):
        if h[i] == h[i - k:i + k + 1].max() and (h[i] > h[i - k:i]).all():
            sh[i] = True
        if l[i] == l[i - k:i + k + 1].min() and (l[i] < l[i - k:i]).all():
            sl[i] = True
    return sh, sl


def preparar(nq, es):
    df = nq.copy()
    df["hora"] = df.index.hour + df.index.minute / 60
    df["dia"] = df.index.date
    h1 = df["close"].resample("1h").last().dropna()
    ema = h1.ewm(span=50, adjust=False).mean()
    # tendencia de la hora anterior ya cerrada (sin mirar el futuro)
    tend = (h1 > ema).astype(int) - (h1 < ema).astype(int)
    tend.index = tend.index + pd.Timedelta(hours=1)
    df["tend1h"] = tend.reindex(df.index, method="ffill").fillna(0)
    if es is not None:
        es = es.reindex(df.index)
        df["es_high"] = es["high"]
        df["es_low"] = es["low"]
    return df


def buscar_setups(df, sesion=(9.5, 11.5)):
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    hora = df["hora"].to_numpy()
    n = len(df)
    sh, sl = swings(h, l)
    k = 2
    setups = []
    ult_sh = ult_sl = None   # índice del último swing confirmado
    for i in range(n):
        j = i - k
        if j >= 0 and sh[j]:
            ult_sh = j
        if j >= 0 and sl[j]:
            ult_sl = j
        if not (sesion[0] <= hora[i] < sesion[1]):
            continue
        for lado in ("venta", "compra"):
            if lado == "venta":
                if ult_sh is None or ult_sl is None or h[i] <= h[ult_sh]:
                    continue
                nivel_choch = l[ult_sl]
                ref = ult_sh
            else:
                if ult_sh is None or ult_sl is None or l[i] >= l[ult_sl]:
                    continue
                nivel_choch = h[ult_sh]
                ref = ult_sl
            setups.append((i, lado, nivel_choch, ref))
    return setups


def simular(df, setups, usar_smt=False, usar_tend=False, max_dia=2):
    o, h, l, c = (df[x].to_numpy() for x in ("open", "high", "low", "close"))
    hora = df["hora"].to_numpy()
    dia = df["dia"].to_numpy()
    tend = df["tend1h"].to_numpy()
    tiene_es = "es_high" in df
    esh = df["es_high"].to_numpy() if tiene_es else None
    esl = df["es_low"].to_numpy() if tiene_es else None
    n = len(df)
    ops = []
    ocupado_hasta = -1
    por_dia = {}
    usados = set()
    for (i, lado, nivel_choch, ref) in setups:
        if i <= ocupado_hasta or (ref, lado) in usados:
            continue
        if por_dia.get(dia[i], 0) >= max_dia:
            continue
        if usar_tend and ((lado == "venta" and tend[i] != -1) or (lado == "compra" and tend[i] != 1)):
            continue
        if usar_smt:
            if not tiene_es or np.isnan(esh[i]) or np.isnan(esh[ref]):
                continue
            # divergencia: NQ barre, ES no
            if lado == "venta" and np.nanmax(esh[ref + 1:i + 1]) > esh[ref]:
                continue
            if lado == "compra" and np.nanmin(esl[ref + 1:i + 1]) < esl[ref]:
                continue
        # 2. CHOCH
        fin = min(n, i + 1 + VENTANA_CHOCH)
        extremo = h[i] if lado == "venta" else l[i]
        choch = None
        for t in range(i + 1, fin):
            if dia[t] != dia[i]:
                break
            if lado == "venta":
                extremo = max(extremo, h[t])
                if c[t] < nivel_choch:
                    choch = t
                    break
            else:
                extremo = min(extremo, l[t])
                if c[t] > nivel_choch:
                    choch = t
                    break
        if choch is None:
            continue
        # 3. Order Block: última vela contraria entre la barrida y el CHOCH
        ob = None
        for t in range(choch, i - 1, -1):
            if (lado == "venta" and c[t] > o[t]) or (lado == "compra" and c[t] < o[t]):
                ob = t
                break
        if ob is None:
            continue
        # FVG en la caída (o subida) entre el OB y el CHOCH
        fvg = False
        for t in range(ob + 2, choch + 1):
            if lado == "venta" and h[t] < l[t - 2]:
                fvg = True
            if lado == "compra" and l[t] > h[t - 2]:
                fvg = True
        if not fvg:
            continue
        if lado == "venta":
            entrada = l[ob]
            stop = max(extremo, h[ob]) + COLCHON_STOP
            riesgo = stop - entrada
            objetivo = entrada - RR * riesgo
        else:
            entrada = h[ob]
            stop = min(extremo, l[ob]) - COLCHON_STOP
            riesgo = entrada - stop
            objetivo = entrada + RR * riesgo
        if riesgo <= 1 or riesgo > 60:   # stops absurdos (menos de 1 punto o más de 60)
            continue
        # 4. Entrada por regreso al OB
        fin = min(n, choch + 1 + VENTANA_ENTRADA)
        t_ent = None
        for t in range(choch + 1, fin):
            if dia[t] != dia[i] or hora[t] >= 15.5:
                break
            if (lado == "venta" and h[t] >= entrada) or (lado == "compra" and l[t] <= entrada):
                t_ent = t
                break
            # si llega al objetivo antes de regresar, el setup se cancela
            if (lado == "venta" and l[t] <= objetivo) or (lado == "compra" and h[t] >= objetivo):
                break
        if t_ent is None:
            continue
        usados.add((ref, lado))
        # 5. Manejo: stop primero si la misma vela toca los dos (conservador)
        salida, motivo, t_sal = None, None, None
        for t in range(t_ent, n):
            if dia[t] != dia[i] or hora[t] >= 15 + 55 / 60:
                salida, motivo, t_sal = c[t - 1], "cierre 15:55", t - 1
                break
            toca_stop = h[t] >= stop if lado == "venta" else l[t] <= stop
            toca_obj = l[t] <= objetivo if lado == "venta" else h[t] >= objetivo
            if toca_stop:
                salida, motivo, t_sal = stop, "stop", t
                break
            if toca_obj and t > t_ent:
                salida, motivo, t_sal = objetivo, "objetivo", t
                break
            if toca_obj and t == t_ent:
                # entró y tocó objetivo en la misma vela: no se sabe el orden -> se cuenta como objetivo solo si
                # la vela abrió del lado de la entrada (el precio fue primero a la entrada)
                if (lado == "venta" and o[t] >= entrada) or (lado == "compra" and o[t] <= entrada):
                    salida, motivo, t_sal = objetivo, "objetivo", t
                    break
        if salida is None:
            salida, motivo, t_sal = c[n - 1], "fin de datos", n - 1
        puntos = (entrada - salida) if lado == "venta" else (salida - entrada)
        puntos -= 2 * TICK   # deslizamiento 1 tick por lado
        dolares = puntos * PUNTO - COMISION
        ops.append({
            "fecha": str(df.index[t_ent]), "lado": lado, "entrada": round(float(entrada), 2), "stop": round(float(stop), 2),
            "objetivo": round(float(objetivo), 2), "salida": round(float(salida), 2), "motivo": motivo,
            "riesgo_pts": round(float(riesgo), 2), "R": round(float(puntos / riesgo), 2), "dolares": round(float(dolares), 2),
        })
        ocupado_hasta = t_sal
        por_dia[dia[i]] = por_dia.get(dia[i], 0) + 1
    return ops


def resumen(ops, dias):
    if not ops:
        return {"operaciones": 0}
    d = pd.DataFrame(ops)
    g = d[d.dolares > 0].dolares.sum()
    p = -d[d.dolares <= 0].dolares.sum()
    curva = d.dolares.cumsum()
    return {
        "operaciones": len(d),
        "dias_con_datos": dias,
        "ganadas": int((d.dolares > 0).sum()),
        "aciertos_%": round(100 * (d.dolares > 0).mean(), 1),
        "factor_ganancia": round(g / p, 2) if p > 0 else None,
        "total_$": round(d.dolares.sum(), 2),
        "promedio_R": round(d.R.mean(), 2),
        "peor_caida_$": round((curva - curva.cummax()).min(), 2),
        "riesgo_medio_pts": round(d.riesgo_pts.mean(), 1),
        "ventas": int((d.lado == "venta").sum()),
        "compras": int((d.lado == "compra").sum()),
        "salidas": d.motivo.value_counts().to_dict(),
    }


def correr(nq, es):
    df = preparar(nq, es)
    dias = int(df["dia"].nunique())
    res = {}
    variantes = {
        "A_basico_NY": dict(sesion=(9.5, 11.5)),
        "B_NY_mas_SMT": dict(sesion=(9.5, 11.5), usar_smt=True),
        "C_NY_mas_tendencia_1h": dict(sesion=(9.5, 11.5), usar_tend=True),
        "D_NY_SMT_y_tendencia": dict(sesion=(9.5, 11.5), usar_smt=True, usar_tend=True),
        "E_todo_el_dia_9_30_a_15_00": dict(sesion=(9.5, 15.0)),
    }
    todas = {}
    for nombre, v in variantes.items():
        s = buscar_setups(df, v["sesion"])
        ops = simular(df, s, usar_smt=v.get("usar_smt", False), usar_tend=v.get("usar_tend", False))
        res[nombre] = resumen(ops, dias)
        todas[nombre] = ops
    return res, todas, df


if __name__ == "__main__":
    nq = pd.read_csv(sys.argv[1], index_col=0, parse_dates=True)
    es = pd.read_csv(sys.argv[2], index_col=0, parse_dates=True) if len(sys.argv) > 2 else None
    res, todas, df = correr(nq, es)
    print(json.dumps(res, indent=1, ensure_ascii=False))
