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
STOP_LOSS = _f("STOP_LOSS", 0.12)                    # vende si pierde 12% (0 = sin stop: espera al final del partido)
VENTAJA_MINIMA = _f("VENTAJA_MINIMA", 0.05)          # modelo - precio >= 5 puntos
# Tope (9 dic 2026): con 28 apuestas, las de 10+ puntos de "ventaja" perdieron más (2-6, -$20):
# un desacuerdo tan grande suele ser información que el modelo no ve (lesión, racha). 0 = sin tope.
VENTAJA_MAXIMA = _f("VENTAJA_MAXIMA", 0.10)          # no comprar si modelo - precio > 10 puntos
PRECIO_MAXIMO = _f("PRECIO_MAXIMO", 0.85)            # más caro: comisión alta y poco espacio para ganar
PRECIO_MINIMO = _f("PRECIO_MINIMO", 0.15)            # no comprar longshots
MAX_POSICIONES = int(_f("MAX_POSICIONES", 5))        # apuestas abiertas a la vez
UNA_POR_PARTIDO = os.environ.get("UNA_POR_PARTIDO", "si").strip().lower() != "no"  # no volver a entrar al mismo partido
PERDIDA_MAXIMA_DIA = _f("PERDIDA_MAXIMA_DIA", 30)    # si se pierde esto en el día, no compra más

# Segunda opinión: cuánto pesa la cuota de las casas de apuestas (ESPN/DraftKings) frente a Kalshi
PESO_CASAS = _f("PESO_CASAS", 0.5)                   # 0.5 = promedio mitad y mitad; 0 = solo Kalshi
# Movimiento de la línea antes del partido
MOVIMIENTO_FUERTE = _f("MOVIMIENTO_FUERTE", 0.08)    # si el precio bajó 8+ puntos en contra de ese lado...
VENTAJA_EXTRA = _f("VENTAJA_EXTRA", 0.03)            # ...se pide 3 puntos más de ventaja para comprarlo

DEPORTES = [d.strip() for d in os.environ.get("DEPORTES", "nba,tenis").split(",") if d.strip()]

SERIES = {
    "nba": ["KXNBAGAME"],
    "tenis": [s.strip() for s in os.environ.get("SERIES_TENIS", "KXATPMATCH,KXWTAMATCH").split(",") if s.strip()],
}

URL_REAL = "https://api.elections.kalshi.com/trade-api/v2"
URL_DEMO = "https://demo-api.kalshi.co/trade-api/v2"

SIGMA_NBA = 13.5   # desviación típica del margen final de un partido de la NBA (puntos)
