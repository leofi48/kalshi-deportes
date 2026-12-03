"""Uso:
  python -m kalshi_deportes correr        # una vuelta: revisar apuestas abiertas y buscar nuevas
  python -m kalshi_deportes reporte       # escribir ledger/resumen.md
  python -m kalshi_deportes probar-llaves # comprobar que las llaves de Kalshi funcionan (muestra el saldo)
"""
import argparse
import json
import os
import sys

from . import cartera, config, espn, estrategia
from .kalshi import Kalshi


def correr(carpeta):
    estado = cartera.cargar(carpeta)
    api = Kalshi()
    if config.MODO != "practica" and not api.tiene_llaves():
        sys.exit(f"MODO={config.MODO} necesita las llaves KALSHI_KEY_ID y KALSHI_PRIVATE_KEY.")
    print(f"Modo: {config.MODO} · deportes: {', '.join(config.DEPORTES)}")
    avisos, mercados, oportunidades = [], {}, []
    ahora = cartera.ahora_iso()

    for deporte in config.DEPORTES:
        eventos = []
        for serie in config.SERIES.get(deporte, []):
            try:
                eventos += Kalshi("real").eventos_abiertos(serie)  # los precios se leen siempre del mercado real
            except Exception as e:
                print(f"  No pude leer la serie {serie}: {e}")
        for ev in eventos:
            for m in ev.get("markets", []):
                mercados[m["ticker"]] = m
        try:
            partidos = espn.partidos_nba() if deporte == "nba" else espn.partidos_tenis()
        except Exception as e:
            print(f"  No pude leer los marcadores de {deporte}: {e}")
            continue
        emp = estrategia.emparejar(eventos, partidos, deporte)
        en_vivo = sum(1 for _, p, _ in emp if p["estado"] == "in")
        print(f"{deporte}: {len(eventos)} mercados en Kalshi, {len(partidos)} partidos en ESPN, {len(emp)} emparejados, {en_vivo} en vivo")
        estrategia.guardar_previas(emp, estado["previas"], ahora)
        oportunidades += estrategia.evaluar(emp, deporte, estado["previas"])

    cartera.revisar(estado, mercados, api, avisos)

    oportunidades.sort(key=lambda o: -o["ventaja"])
    for o in oportunidades:
        marca = "APUESTA" if estrategia.es_apuesta(o) else "-"
        print(f"  {marca:8} {o['nombre']} vs {o['rival']} [{o['marcador']}] modelo {o['prob']:.0%} "
              f"Kalshi {o['ask'] * 100:.0f}¢ ventaja {o['ventaja'] * 100:+.1f} ({o['confianza']})"
              + (f" · línea {o['movimiento'] * 100:+.0f} → pide {o['ventaja_requerida'] * 100:.0f}"
                 if o.get("movimiento", 0) <= -config.MOVIMIENTO_FUERTE else ""))

    perdida = cartera.ganancia_hoy(estado)
    if perdida <= -config.PERDIDA_MAXIMA_DIA:
        print(f"Hoy ya se perdieron ${-perdida:.2f}: no compro más hasta mañana.")
    else:
        for o in oportunidades:
            if len(estado["abiertas"]) >= config.MAX_POSICIONES:
                break
            if estrategia.es_apuesta(o):
                try:
                    if cartera.abrir(estado, o, api, avisos):
                        print(f"  ✅ Compré {o['nombre']} a {o['ask'] * 100:.0f}¢")
                except Exception as e:
                    print(f"  Error al comprar {o['nombre']}: {e}")

    cartera.guardar(carpeta, estado)
    reporte(carpeta, estado)
    with open(os.path.join(carpeta, "..", "avisos.json"), "w") as f:
        json.dump(avisos, f, ensure_ascii=False, indent=1)
    print(f"Avisos: {len(avisos)}")


def reporte(carpeta, estado=None):
    estado = estado or cartera.cargar(carpeta)
    cerradas = estado["cerradas"]
    total = sum(c["ganancia"] for c in cerradas)
    ganadas = sum(1 for c in cerradas if c["ganancia"] > 0)
    lineas = [
        f"# Bot de deportes en Kalshi — modo {config.MODO}",
        "",
        f"**Total: {'+' if total >= 0 else '-'}${abs(total):.2f}** · {len(cerradas)} apuestas cerradas · "
        f"{ganadas} ganadas · {len(cerradas) - ganadas} perdidas",
        "",
        "## Abiertas",
        "",
    ]
    if estado["abiertas"]:
        lineas += ["| Deporte | Apuesta | Entrada | Venta +12% | Stop | Contratos |", "|---|---|---|---|---|---|"]
        for p in estado["abiertas"]:
            lineas.append(f"| {p['deporte']} | {p['nombre']} vs {p['rival']} | {p['entrada'] * 100:.0f}¢ | "
                          f"{p['objetivo'] * 100:.0f}¢ | {p['stop'] * 100:.0f}¢ | {p['contratos']} |")
    else:
        lineas.append("Ninguna.")
    lineas += ["", "## Últimas cerradas", ""]
    if cerradas:
        lineas += ["| Fecha | Apuesta | Entrada → salida | Motivo | Resultado |", "|---|---|---|---|---|"]
        for c in reversed(cerradas[-30:]):
            fecha = c["cierre_ts"][:16].replace("T", " ")
            lineas.append(f"| {fecha} UTC | {c['nombre']} vs {c['rival']} | {c['entrada'] * 100:.0f}¢ → "
                          f"{c['cierre_precio'] * 100:.0f}¢ | {c['motivo']} | {'+' if c['ganancia'] >= 0 else '-'}${abs(c['ganancia']):.2f} |")
    else:
        lineas.append("Todavía ninguna.")
    texto = "\n".join(lineas) + "\n"
    with open(os.path.join(carpeta, "resumen.md"), "w") as f:
        f.write(texto)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(texto)


def main():
    ap = argparse.ArgumentParser(prog="kalshi_deportes")
    ap.add_argument("--datos", default="ledger")
    ap.add_argument("comando", choices=["correr", "reporte", "probar-llaves"])
    a = ap.parse_args()
    if a.comando == "correr":
        correr(a.datos)
    elif a.comando == "reporte":
        reporte(a.datos)
    else:
        api = Kalshi()
        s = api.saldo()
        print(f"Llaves OK ({config.MODO}). Saldo: ${float(s.get('balance', 0)) / 100:.2f}")


if __name__ == "__main__":
    main()
