"""Baja NQ=F y ES=F de 5 minutos (últimos ~60 días, lo máximo que da Yahoo) y corre el backtest."""
import json
import pandas as pd
import yfinance as yf
import backtest_smc as b


def bajar(sim):
    d = yf.download(sim, interval="5m", period="60d", auto_adjust=False, progress=False)
    if isinstance(d.columns, pd.MultiIndex):
        d.columns = d.columns.get_level_values(0)
    d = d.rename(columns=str.lower)[["open", "high", "low", "close"]].dropna()
    d.index = d.index.tz_convert("America/New_York")
    return d


nq, es = bajar("NQ=F"), bajar("ES=F")
nq.to_csv("resultados/nq_5m.csv")
es.to_csv("resultados/es_5m.csv")
res, todas, df = b.correr(nq, es)
res["_datos"] = {"desde": str(nq.index[0]), "hasta": str(nq.index[-1]), "velas": len(nq)}
json.dump(res, open("resultados/resumen.json", "w"), indent=1, ensure_ascii=False)
for k, ops in todas.items():
    pd.DataFrame(ops).to_csv(f"resultados/operaciones_{k}.csv", index=False)
print(json.dumps(res, indent=1, ensure_ascii=False))

# copia de los datos en el registro (para analizarlos fuera de GitHub)
import base64, gzip
for nombre in ("nq_5m", "es_5m"):
    crudo = gzip.compress(open(f"resultados/{nombre}.csv", "rb").read())
    print(f"===DATOS {nombre}===")
    print(base64.b64encode(crudo).decode())
    print(f"===FIN {nombre}===")
