"""Modelos de probabilidad en vivo.

NBA: el margen final se trata como normal. Con f = fracción de partido que queda,
  P(gana) = Φ((ventaja_actual + margen_esperado_previo * f) / (σ * √f)).

Tenis: cadena de Markov (punto → juego → set → partido). Se calibra la
probabilidad de ganar el punto con el saque de cada jugador para que, desde 0-0,
dé la probabilidad de antes del partido, y luego se calcula desde el marcador actual.
"""
import math
from functools import lru_cache

from . import config


# ---------------- utilidades ----------------
def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def phi_inv(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    lo, hi = -10.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ---------------- NBA ----------------
def margen_previo_nba(prob_previa):
    """Margen esperado (puntos) a partir de la probabilidad de ganar antes del partido."""
    return config.SIGMA_NBA * phi_inv(prob_previa)


def prob_nba(ventaja, minutos_restantes, prob_previa):
    """Probabilidad de que gane el equipo que va `ventaja` puntos arriba (negativa si va abajo)."""
    f = max(minutos_restantes, 0) / 48.0
    if f < 1e-4:
        return 1.0 if ventaja > 0 else (0.0 if ventaja < 0 else 0.5)
    esperado = ventaja + margen_previo_nba(prob_previa) * f
    return phi(esperado / (config.SIGMA_NBA * math.sqrt(f)))


def minutos_restantes_nba(periodo, reloj):
    """periodo 1-4 (5+ = tiempo extra de 5 min), reloj 'MM:SS' o segundos."""
    if isinstance(reloj, str):
        partes = reloj.split(":")
        seg = float(partes[0]) * 60 + float(partes[1]) if len(partes) == 2 else float(partes[0])
    else:
        seg = float(reloj or 0)
    if periodo <= 4:
        return (4 - periodo) * 12 + seg / 60.0
    return seg / 60.0


# ---------------- Tenis ----------------
def prob_juego(p):
    """Probabilidad de que el que saca gane el juego, ganando cada punto con p."""
    q = 1 - p
    deuce = p * p / (p * p + q * q)
    return p**4 * (1 + 4 * q + 10 * q * q) + 20 * p**3 * q**3 * deuce


def prob_tiebreak(pa, pb, saca_a=True):
    """Tie-break a 7 (por 2). pa: A gana punto con su saque; pb: B gana punto con su saque."""

    @lru_cache(maxsize=None)
    def f(a, b):
        if a >= 7 and a - b >= 2:
            return 1.0
        if b >= 7 and b - a >= 2:
            return 0.0
        if a + b >= 24 and a == b:  # alargue: cada par de puntos saca uno cada uno
            w, l = pa * (1 - pb), (1 - pa) * pb
            return w / (w + l)
        n = a + b
        # el primer punto lo saca uno, luego se alterna cada 2
        saca_primero = ((n + 1) // 2) % 2 == 0
        a_saca = saca_primero if saca_a else not saca_primero
        pg = pa if a_saca else 1 - pb
        return pg * f(a + 1, b) + (1 - pg) * f(a, b + 1)

    return f(0, 0)


def prob_set(pa, pb, ga=0, gb=0, saca_a=True):
    """Probabilidad de que A gane el set desde ga-gb, sacando A el próximo juego si saca_a."""
    ja, jb = prob_juego(pa), prob_juego(pb)

    @lru_cache(maxsize=None)
    def f(a, b, sa):
        if (a >= 6 and a - b >= 2) or a == 7:
            return 1.0
        if (b >= 6 and b - a >= 2) or b == 7:
            return 0.0
        if a == 6 and b == 6:
            return prob_tiebreak(pa, pb, sa)
        g = ja if sa else 1 - jb
        return g * f(a + 1, b, not sa) + (1 - g) * f(a, b + 1, not sa)

    return f(ga, gb, saca_a)


def prob_partido(pa, pb, sets_a=0, sets_b=0, ga=0, gb=0, saca_a=None, al_mejor_de=3):
    """Probabilidad de que A gane el partido. saca_a=None → no se sabe, se promedian los dos casos."""
    if saca_a is None:
        return 0.5 * (prob_partido(pa, pb, sets_a, sets_b, ga, gb, True, al_mejor_de)
                      + prob_partido(pa, pb, sets_a, sets_b, ga, gb, False, al_mejor_de))
    meta = al_mejor_de // 2 + 1
    s_nuevo = 0.5 * (prob_set(pa, pb, 0, 0, True) + prob_set(pa, pb, 0, 0, False))

    @lru_cache(maxsize=None)
    def resto(a, b):
        if a >= meta:
            return 1.0
        if b >= meta:
            return 0.0
        return s_nuevo * resto(a + 1, b) + (1 - s_nuevo) * resto(a, b + 1)

    if sets_a >= meta:
        return 1.0
    if sets_b >= meta:
        return 0.0
    s = prob_set(pa, pb, ga, gb, saca_a)
    return s * resto(sets_a + 1, sets_b) + (1 - s) * resto(sets_a, sets_b + 1)


def calibrar_tenis(prob_previa, base=0.63, al_mejor_de=3):
    """Busca d tal que con pa = base+d y pb = base-d, P(A gana desde 0-0) = prob_previa."""
    lo, hi = -0.3, 0.3
    for _ in range(50):
        d = (lo + hi) / 2
        if prob_partido(base + d, base - d, al_mejor_de=al_mejor_de) < prob_previa:
            lo = d
        else:
            hi = d
    d = (lo + hi) / 2
    return min(max(base + d, 0.3), 0.95), min(max(base - d, 0.3), 0.95)


def set_terminado(a, b):
    return (a >= 6 and a - b >= 2) or (a == 7 and b in (5, 6)) or (b >= 6 and b - a >= 2) or (b == 7 and a in (5, 6))


def estado_tenis(juegos_a, juegos_b):
    """De las listas de juegos por set saca (sets_a, sets_b, ga, gb) del set actual."""
    sa = sb = 0
    ga = gb = 0
    for a, b in zip(juegos_a, juegos_b):
        if set_terminado(a, b):
            if a > b:
                sa += 1
            else:
                sb += 1
            ga = gb = 0
        else:
            ga, gb = a, b
    return sa, sb, ga, gb


def prob_tenis_vivo(prob_previa, juegos_a, juegos_b, al_mejor_de=3, base=0.63, saca_a=None):
    pa, pb = calibrar_tenis(prob_previa, base, al_mejor_de)
    sa, sb, ga, gb = estado_tenis(juegos_a, juegos_b)
    return prob_partido(pa, pb, sa, sb, ga, gb, saca_a, al_mejor_de)
