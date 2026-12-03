"""Configuración del bot. Todo se puede cambiar con variables de entorno
(en GitHub: Settings → Secrets and variables → Actions → Variables)."""
import os


def _f(nombre, defecto):
    return float(os.environ.get(nombre, defecto))


# práctica = dinero ficticio, sin llaves (por defecto)
# demo     = órdenes reales en el entorno DEMO de Kalshi (dinero de mentira, necesita llaves de demo)
# real     = órdenes con DINERO REAL en Kalshi (necesita llaves reales)
MODO = os.environ.get("MODO", "practica").strip().lower()

MONTO_POR_APUESTA = _f("MONTO_POR_APUESTA", 10)      # dólares
TAKE_PROFIT = _f("TAKE_PROFIT", 0.12)                # vender al +12%
STOP_LOSS = _f("STOP_LOSS", 0.20)                    # vender al -20%
VENTAJA_MINIMA = _f("VENTAJA_MINIMA", 0.05)          # modelo - precio >= 5 puntos
PRECIO_MAXIMO = _f("PRECIO_MAXIMO", 0.89)            # más caro no deja llegar al +12%
PRECIO_MINIMO = _f("PRECIO_MINIMO", 0.15)            # no comprar longshots
MAX_POSICIONES = int(_f("MAX_POSICIONES", 5))        # apuestas abiertas a la vez
PERDIDA_MAXIMA_DIA = _f("PERDIDA_MAXIMA_DIA", 30)    # si se pierde esto en el día, no compra más

DEPORTES = [d.strip() for d in os.environ.get("DEPORTES", "nba,tenis").split(",") if d.strip()]

SERIES = {
    "nba": ["KXNBAGAME"],
    "tenis": [s.strip() for s in os.environ.get("SERIES_TENIS", "KXATPMATCH,KXWTAMATCH").split(",") if s.strip()],
}

URL_REAL = "https://api.elections.kalshi.com/trade-api/v2"
URL_DEMO = "https://demo-api.kalshi.co/trade-api/v2"

SIGMA_NBA = 13.5   # desviación típica del margen final de un partido de la NBA (puntos)
