"""Abre y cierra apuestas: compra, venta automática al +12% y stop.

En modo práctica se simula todo con los precios reales de Kalshi.
En modo demo/real se mandan órdenes de verdad a Kalshi con la llave del usuario.
"""
import json
import math
import os
from datetime import datetime, timedelta, timezone

from . import config
from .kalshi import precio

TEXAS = timezone(timedelta(hours=-6))


def ahora_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def comision(contratos, p):
    """Comisión de Kalshi al comprar/vender de inmediato (taker): 7% · C · P · (1-P), redondeada al centavo hacia arriba."""
    return math.ceil(0.07 * contratos * p * (1 - p) * 100 - 1e-9) / 100


def cargar(carpeta):
    ruta = os.path.join(carpeta, "estado.json")
    if os.path.exists(ruta):
        with open(ruta) as f:
            return json.load(f)
    return {"previas": {}, "abiertas": [], "cerradas": []}


def guardar(carpeta, estado):
    os.makedirs(carpeta, exist_ok=True)
    # no guardar previas de más de 3 días
    limite = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    estado["previas"] = {k: v for k, v in estado["previas"].items() if v.get("ts", "") >= limite}
    with open(os.path.join(carpeta, "estado.json"), "w") as f:
        json.dump(estado, f, indent=1, ensure_ascii=False)


def ganancia_hoy(estado):
    hoy = datetime.now(TEXAS).date().isoformat()
    total = 0.0
    for c in estado["cerradas"]:
        if datetime.fromisoformat(c["cierre_ts"]).astimezone(TEXAS).date().isoformat() == hoy:
            total += c["ganancia"]
    return total


def objetivos(entrada):
    objetivo = min(round(entrada * (1 + config.TAKE_PROFIT) + 0.004, 2), 0.99)
    if config.STOP_LOSS <= 0:
        return objetivo, 0.0  # sin stop
    stop = max(round(entrada * (1 - config.STOP_LOSS), 2), 0.01)
    return objetivo, stop


def abrir(estado, o, api, avisos):
    """Compra SÍ del lado `o` y deja puesta la venta al +12%."""
    if any(p["evento"] == o["evento"] for p in estado["abiertas"]):
        return None
    if config.UNA_POR_PARTIDO and any(c["evento"] == o["evento"] for c in estado["cerradas"]):
        return None  # ya se apostó en este partido: una sola apuesta por partido
    contratos = int(config.MONTO_POR_APUESTA // o["ask"])
    if contratos < 1:
        return None
    pos = {
        "modo": config.MODO, "deporte": o["deporte"], "evento": o["evento"], "ticker": o["ticker"],
        "nombre": o["nombre"], "rival": o["rival"], "marcador_entrada": o["marcador"],
        "prob_modelo": o["prob"], "ventaja": o["ventaja"], "abierta_ts": ahora_iso(),
    }
    if config.MODO == "practica":
        entrada, llenos = o["ask"], contratos
        pos["comision"] = comision(llenos, entrada)
    else:
        r = api.comprar_si(o["ticker"], contratos, o["ask"])
        llenos = int(float(r.get("fill_count") or 0))
        if llenos < 1:
            print(f"  No se llenó la compra de {o['nombre']} a {o['ask']:.2f}")
            return None
        entrada = float(r.get("average_fill_price") or o["ask"])
        pos["comision"] = float(r.get("average_fee_paid") or 0) * llenos if r.get("average_fee_paid") else comision(llenos, entrada)
        pos["orden_compra"] = r.get("order_id")
    objetivo, stop = objetivos(entrada)
    pos.update({"contratos": llenos, "entrada": entrada, "objetivo": objetivo, "stop": stop})
    if config.MODO != "practica":
        tp = api.poner_venta(o["ticker"], llenos, objetivo)
        pos["orden_venta"] = tp.get("order_id")
    estado["abiertas"].append(pos)
    deporte = "Tenis" if o["deporte"] == "tenis" else "NBA"
    avisos.append({
        "titulo": f"Se comenzo la apuesta: {o['nombre']} ({deporte})",
        "cuerpo": (f"{'PRÁCTICA' if config.MODO == 'practica' else config.MODO.upper()} · {deporte}\n\n"
                   f"Compré SÍ a **{o['nombre']}** contra {o['rival']}\n"
                   f"Marcador: {o['marcador']}\n"
                   f"Modelo {o['prob']:.0%} vs Kalshi {entrada * 100:.0f}¢ (ventaja {o['ventaja'] * 100:.1f} puntos)\n\n"
                   f"{llenos} contratos a {entrada * 100:.0f}¢ = ${llenos * entrada:.2f}\n"
                   f"Venta automática (+12%): {objetivo * 100:.0f}¢ · " + (f"Stop (-{config.STOP_LOSS:.0%}): {stop * 100:.0f}¢" if stop > 0 else "Sin stop: si no llega al +12%, espera al final del partido")),
    })
    return pos


def _cerrar(estado, pos, precio_salida, motivo, comision_salida, avisos):
    pos["cierre_precio"] = precio_salida
    pos["cierre_ts"] = ahora_iso()
    pos["motivo"] = motivo
    bruto = pos["contratos"] * (precio_salida - pos["entrada"])
    pos["ganancia"] = round(bruto - pos.get("comision", 0) - comision_salida, 2)
    estado["abiertas"].remove(pos)
    estado["cerradas"].append(pos)
    g = pos["ganancia"]
    palabra = "Gano" if g >= 0 else "Perdio"
    avisos.append({
        "titulo": f"{palabra} ${abs(g):.2f}: {pos['nombre']} ({motivo})",
        "cuerpo": (f"{'PRÁCTICA' if pos['modo'] == 'practica' else pos['modo'].upper()}\n\n"
                   f"{pos['nombre']} contra {pos['rival']}\n"
                   f"Entrada {pos['entrada'] * 100:.0f}¢ → salida {precio_salida * 100:.0f}¢ ({motivo})\n"
                   f"{pos['contratos']} contratos · resultado: **{'+' if g >= 0 else '-'}${abs(g):.2f}** (ya con comisiones)"),
    })


def _resultado(m):
    r = (m.get("result") or "").lower()
    if r in ("yes", "no"):
        return 1.0 if r == "yes" else 0.0
    if m.get("status") in ("determined", "finalized", "settled"):
        v = precio(m, "settlement_value")
        if v is not None:
            return v
    return None


def _registrar_precio(pos, bid):
    """Guarda el recorrido del precio de venta (bid) de cada apuesta, para simular otros stops después."""
    if bid is None:
        return
    rec = pos.setdefault("recorrido", [])
    if not rec or rec[-1][1] != bid:  # solo cuando el precio cambia
        rec.append([ahora_iso(), bid])
        if len(rec) > 600:
            del rec[1:len(rec) - 599]  # deja la primera lectura y las últimas
    pos["bid_minimo"] = min(bid, pos.get("bid_minimo", bid))
    pos["bid_maximo"] = max(bid, pos.get("bid_maximo", bid))


def revisar(estado, mercados, api, avisos):
    """Revisa cada apuesta abierta: venta al +12%, stop o partido terminado."""
    for pos in list(estado["abiertas"]):
        m = mercados.get(pos["ticker"])
        if m is None:
            try:
                m = api.mercado(pos["ticker"])
            except Exception as e:
                print(f"  No pude leer {pos['ticker']}: {e}")
                continue
        final = _resultado(m)
        bid = precio(m, "yes_bid")
        _registrar_precio(pos, bid)

        if pos["modo"] == "practica":
            if final is not None:
                _cerrar(estado, pos, final, "terminó el partido", 0, avisos)
            elif bid is not None and bid >= pos["objetivo"]:
                _cerrar(estado, pos, pos["objetivo"], "venta +12%", 0, avisos)
            elif pos.get("stop", 0) > 0 and bid is not None and bid <= pos["stop"]:
                _cerrar(estado, pos, bid, f"stop -{config.STOP_LOSS:.0%}", comision(pos["contratos"], bid), avisos)
            continue

        # ----- demo / real -----
        try:
            tp = api.orden(pos["orden_venta"]) if pos.get("orden_venta") else {}
        except Exception as e:
            print(f"  No pude leer la orden de venta: {e}")
            tp = {}
        restantes = float(tp.get("remaining_count_fp") or tp.get("remaining_count") or 0) if tp else pos["contratos"]
        if tp.get("status") == "executed" or (tp and restantes == 0):
            _cerrar(estado, pos, pos["objetivo"], "venta +12%", 0, avisos)
            continue
        if final is not None:
            _cerrar(estado, pos, final, "terminó el partido", 0, avisos)
            continue
        if pos.get("stop", 0) > 0 and bid is not None and bid <= pos["stop"]:
            try:
                if pos.get("orden_venta"):
                    api.cancelar(pos["orden_venta"])
                vendidos = pos["contratos"] - int(restantes) if tp else 0
                quedan = pos["contratos"] - vendidos
                r = api.vender_ya(pos["ticker"], quedan, bid)
                llenos = int(float(r.get("fill_count") or 0))
                if llenos < quedan:
                    # no se pudo vender todo: dejar otra venta al precio actual
                    nueva = api.poner_venta(pos["ticker"], quedan - llenos, bid)
                    pos["orden_venta"] = nueva.get("order_id")
                    print(f"  Stop parcial en {pos['nombre']}: vendí {llenos} de {quedan}")
                    continue
                precio_prom = (vendidos * pos["objetivo"] + llenos * float(r.get("average_fill_price") or bid)) / pos["contratos"]
                _cerrar(estado, pos, precio_prom, f"stop -{config.STOP_LOSS:.0%}", comision(llenos, bid), avisos)
            except Exception as e:
                print(f"  Error al ejecutar el stop de {pos['nombre']}: {e}")
