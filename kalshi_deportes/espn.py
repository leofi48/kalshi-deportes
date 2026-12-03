"""Marcadores en vivo desde el scoreboard público de ESPN (sin llave)."""
from datetime import datetime, timedelta, timezone

import requests

URL = "https://site.api.espn.com/apis/site/v2/sports"


def _get(ruta, params=None):
    r = requests.get(f"{URL}/{ruta}", params=params or {}, timeout=20)
    r.raise_for_status()
    return r.json()


def _americana(v):
    """'-150', '+130', 'EVEN', 130 → número; None si no hay cuota."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if abs(v) >= 100 else None
    s = str(v).strip().upper()
    if s in ("EVEN", "EV", "PK"):
        return 100.0
    try:
        x = float(s.replace("+", ""))
    except ValueError:
        return None
    return x if abs(x) >= 100 else None


def moneyline(odds):
    """Cuota de ganador de las casas de apuestas (DraftKings vía ESPN): {"home": -150, "away": +130} o None."""
    for o in odds or []:
        if not isinstance(o, dict):
            continue
        ml = o.get("moneyline") or {}
        for nivel in ("current", "close", "open"):
            h = _americana(((ml.get("home") or {}).get(nivel) or {}).get("odds"))
            a = _americana(((ml.get("away") or {}).get(nivel) or {}).get("odds"))
            if h and a:
                return {"home": h, "away": a}
        h = _americana((o.get("homeTeamOdds") or {}).get("moneyLine"))
        a = _americana((o.get("awayTeamOdds") or {}).get("moneyLine"))
        if h and a:
            return {"home": h, "away": a}
    return None


def partidos_nba(datos=None, fecha=None):
    """Lista de partidos: {id, estado(pre/in/post), periodo, reloj, equipos:[{nombres, puntos, favorito_por}]}."""
    datos = datos if datos is not None else _get("basketball/nba/scoreboard", {"dates": fecha} if fecha else None)
    salida = []
    for ev in datos.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        st = comp.get("status") or ev.get("status") or {}
        equipos = []
        for c in comp.get("competitors", []):
            t = c.get("team", {})
            nombres = {t.get(k, "") for k in ("abbreviation", "displayName", "shortDisplayName", "name", "location")}
            equipos.append({
                "abrev": t.get("abbreviation", ""),
                "nombres": {n.lower() for n in nombres if n},
                "puntos": float(c.get("score") or 0),
                "local": c.get("homeAway") == "home",
            })
        # cuota previa tipo "BOS -5.5" → quién es favorito y por cuántos
        detalle = ""
        for o in comp.get("odds") or []:
            detalle = o.get("details") or detalle
        favorito = None
        if detalle and " " in detalle:
            abrev, num = detalle.rsplit(" ", 1)
            try:
                favorito = (abrev.strip().upper(), abs(float(num)))
            except ValueError:
                favorito = None
        # cuota de ganador de las casas (segunda opinión)
        ml = moneyline(comp.get("odds"))
        for eq in equipos:
            eq["ml"] = (ml or {}).get("home" if eq["local"] else "away")
        salida.append({
            "id": ev.get("id"),
            "fecha": fecha_este(comp.get("date") or ev.get("date")),
            "estado": (st.get("type") or {}).get("state", "pre"),
            "periodo": int(st.get("period") or 0),
            "reloj": st.get("displayClock") or "12:00",
            "equipos": equipos,
            "favorito": favorito,
        })
    return salida


def fecha_este(iso):
    """Fecha del partido en hora del Este de EE.UU. (la que usa Kalshi en sus tickers)."""
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (dt.astimezone(timezone.utc) - timedelta(hours=5)).date()


def _apellido(nombre):
    return nombre.strip().lower().split()[-1] if nombre and nombre.strip() else ""


def partidos_tenis(datos_por_tour=None):
    """Partidos de individuales ATP/WTA: {id, estado, torneo, mejor_de, jugadores:[{nombre, apellido, juegos:[..], saca}]}."""
    if datos_por_tour is None:
        datos_por_tour = {}
        for tour in ("atp", "wta"):
            try:
                datos_por_tour[tour] = _get(f"tennis/{tour}/scoreboard")
            except Exception:
                datos_por_tour[tour] = {}
    salida = []
    for tour, datos in datos_por_tour.items():
        for ev in datos.get("events", []):
            torneo = ev.get("name") or ev.get("shortName") or ""
            grupos = ev.get("groupings") or [{"competitions": ev.get("competitions", [])}]
            for g in grupos:
                slug = ((g.get("grouping") or {}).get("slug") or "").lower()
                if "doubles" in slug:
                    continue
                for comp in g.get("competitions", []):
                    st = comp.get("status") or {}
                    jugadores = []
                    for c in comp.get("competitors", []):
                        nombre = (c.get("athlete") or {}).get("displayName") or (c.get("team") or {}).get("displayName") or ""
                        if "/" in nombre:  # dobles
                            jugadores = []
                            break
                        juegos = [int(float(ls.get("value") or 0)) for ls in c.get("linescores", [])]
                        jugadores.append({
                            "nombre": nombre,
                            "apellido": _apellido(nombre),
                            "juegos": juegos,
                            "saca": c.get("possession"),
                        })
                    if len(jugadores) != 2:
                        continue
                    periodos = ((comp.get("format") or {}).get("regulation") or {}).get("periods")
                    if not periodos:
                        periodos = 5 if (tour == "atp" and any(s in torneo.lower() for s in
                                         ("australian open", "roland garros", "french open", "wimbledon", "us open"))) else 3
                    salida.append({
                        "id": comp.get("id"),
                        "fecha": fecha_este(comp.get("date") or ev.get("date")),
                        "estado": (st.get("type") or {}).get("state", "pre"),
                        "torneo": torneo,
                        "mejor_de": int(periodos),
                        "jugadores": jugadores,
                    })
    return salida
