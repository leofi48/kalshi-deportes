"""Cliente mínimo de la API de Kalshi (trade-api v2).

Lectura de mercados: pública, sin llaves.
Órdenes: firmadas con la llave del usuario (KALSHI_KEY_ID + KALSHI_PRIVATE_KEY).
Todas las órdenes se dan desde el lado SÍ (YES) del mercado: el bot siempre
compra SÍ del equipo/jugador que le gusta, y vende ese mismo SÍ.
"""
import base64
import os
import time
import uuid
from urllib.parse import urlparse

import requests

from . import config


class Kalshi:
    def __init__(self, modo=None):
        self.modo = modo or config.MODO
        self.base = config.URL_DEMO if self.modo == "demo" else config.URL_REAL
        self.ruta_base = urlparse(self.base).path  # /trade-api/v2
        self.s = requests.Session()
        self.key_id = os.environ.get("KALSHI_KEY_ID", "").strip()
        self._llave = None
        pem = os.environ.get("KALSHI_PRIVATE_KEY", "").strip()
        if pem:
            from cryptography.hazmat.primitives import serialization
            self._llave = serialization.load_pem_private_key(pem.encode(), password=None)

    # ---------- firma ----------
    def _firmar(self, metodo, ruta):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        ts = str(int(time.time() * 1000))
        msg = (ts + metodo + self.ruta_base + ruta.split("?")[0]).encode()
        if isinstance(self._llave, Ed25519PrivateKey):
            firma = self._llave.sign(msg)
        else:
            firma = self._llave.sign(
                msg,
                padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                hashes.SHA256(),
            )
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(firma).decode(),
            "KALSHI-ACCESS-TIMESTAMP": ts,
        }

    def tiene_llaves(self):
        return bool(self.key_id and self._llave)

    def _req(self, metodo, ruta, firmado=False, **kw):
        headers = kw.pop("headers", {})
        if firmado:
            if not self.tiene_llaves():
                raise RuntimeError("Faltan las llaves de Kalshi (KALSHI_KEY_ID y KALSHI_PRIVATE_KEY).")
            headers.update(self._firmar(metodo, ruta))
        for intento in range(3):
            r = self.s.request(metodo, self.base + ruta, headers=headers, timeout=20, **kw)
            if r.status_code == 429 and intento < 2:
                time.sleep(2 * (intento + 1))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Kalshi {metodo} {ruta} -> {r.status_code}: {r.text[:300]}")
            return r.json() if r.text else {}

    # ---------- mercados (público) ----------
    def eventos_abiertos(self, serie):
        eventos, cursor = [], None
        while True:
            params = {"series_ticker": serie, "status": "open", "with_nested_markets": "true", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            d = self._req("GET", "/events", params=params)
            eventos += d.get("events", [])
            cursor = d.get("cursor")
            if not cursor:
                return eventos

    def mercado(self, ticker):
        return self._req("GET", f"/markets/{ticker}").get("market", {})

    # ---------- cuenta (firmado) ----------
    def saldo(self):
        return self._req("GET", "/portfolio/balance", firmado=True)

    def orden(self, order_id):
        return self._req("GET", f"/portfolio/orders/{order_id}", firmado=True).get("order", {})

    def cancelar(self, order_id):
        return self._req("DELETE", f"/portfolio/orders/{order_id}", firmado=True)

    def _orden_v2(self, ticker, lado, contratos, precio, tif):
        cuerpo = {
            "ticker": ticker,
            "side": lado,  # "bid" = comprar SÍ, "ask" = vender SÍ
            "count": f"{contratos:.2f}",
            "price": f"{precio:.4f}",
            "time_in_force": tif,
            "self_trade_prevention_type": "taker_at_cross",
            "client_order_id": str(uuid.uuid4()),
        }
        return self._req("POST", "/portfolio/events/orders", firmado=True, json=cuerpo)

    def comprar_si(self, ticker, contratos, precio_max):
        """Compra inmediata (lo que se llene ya, el resto se cancela)."""
        return self._orden_v2(ticker, "bid", contratos, precio_max, "immediate_or_cancel")

    def poner_venta(self, ticker, contratos, precio):
        """Deja una orden de venta esperando en el libro (take profit)."""
        return self._orden_v2(ticker, "ask", contratos, precio, "good_till_canceled")

    def vender_ya(self, ticker, contratos, precio_min):
        return self._orden_v2(ticker, "ask", contratos, precio_min, "immediate_or_cancel")


def precio(m, campo):
    """Lee un precio del mercado en dólares (acepta *_dollars o centavos viejos)."""
    v = m.get(campo + "_dollars")
    if v not in (None, ""):
        return float(v)
    v = m.get(campo)
    if v not in (None, ""):
        return float(v) / 100.0
    return None
