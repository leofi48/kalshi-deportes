# Bot de deportes en vivo para Kalshi (NBA y tenis)

Cada 5 minutos el bot (cada corrida de GitHub se queda trabajando ~5 h 40 min y da una vuelta cada 5 minutos):

1. Lee los partidos de la **NBA** y del **tenis (ATP/WTA)** que tienen mercado abierto en Kalshi.
2. Lee el marcador en vivo (ESPN).
3. Calcula la probabilidad de ganar de cada lado:
   - **Antes del partido** guarda el precio de Kalshi sin comisión (es la mejor estimación previa).
   - **Tenis:** modelo de Markov (punto → juego → set → partido) actualizado con el marcador.
   - **NBA:** ventaja en puntos + tiempo que queda + margen esperado antes del partido.
   - **Segunda opinión (NBA):** la probabilidad de antes del partido es el promedio de Kalshi y de la cuota de ganador de las casas de apuestas (DraftKings vía ESPN), las dos sin comisión.
4. **Movimiento de la línea:** si antes del partido el precio de un lado bajó **8 puntos o más** desde que el bot lo vio por primera vez, para ese lado se piden **8 puntos** de ventaja en vez de 5.
5. Si el modelo ve **entre 5 y 10 puntos** de ventaja sobre el precio (más de 10 no compra: un desacuerdo tan grande suele ser información que el modelo no ve), y el precio está entre **15¢ y 85¢**, **compra SÍ** por **$10**. Solo **una apuesta por partido**: si ya apostó en ese partido, no vuelve a entrar.
6. En el mismo momento deja puesta la **venta automática al +12%**.
7. **Stop de -12%** (vuelve a ponerse el 6 dic, porque sin stop cada pérdida costaba ~$10 y cada ganancia ~$1): si el precio cae 12%, vende. Se puede quitar con la variable `STOP_LOSS` = 0.
7b. **Recorrido del precio** (desde el 6 dic): de cada apuesta guarda en `ledger/estado.json` el precio de venta cada vez que cambia (`recorrido`, `bid_minimo`, `bid_maximo`), para poder simular otros stops con datos completos.
8. Te avisa con un **issue de GitHub** (te llega por correo): "Se comenzo la apuesta…", "Gano $…", "Perdio $…".

Límites: máximo 5 apuestas abiertas, una por partido, y si en el día se pierden $30 no compra más hasta mañana.

## Modos

| MODO | Qué hace | Llaves |
|---|---|---|
| `practica` (por defecto) | Simula todo con los precios reales de Kalshi. Sin dinero. | No necesita |
| `demo` | Manda órdenes al entorno **demo** de Kalshi (dinero de mentira). | Llaves de demo |
| `real` | Manda órdenes con **dinero real**. | Llaves reales |

Para cambiar el modo: **Settings → Secrets and variables → Actions → Variables → New variable**, nombre `MODO`, valor `demo` o `real`.

## Llaves de Kalshi (solo para demo o real)

1. En Kalshi: **Account → API Keys → Create key**. Descarga el archivo de la llave privada.
2. En GitHub: **Settings → Secrets and variables → Actions → Secrets → New repository secret**:
   - `KALSHI_KEY_ID` = el ID de la llave
   - `KALSHI_PRIVATE_KEY` = todo el texto del archivo de la llave privada (desde `-----BEGIN` hasta `-----END ...-----`)
3. Para probar: **Actions → bot-deportes → Run workflow**.

Nunca subas la llave privada como archivo al repositorio.

## Otras variables (opcionales)

`MONTO_POR_APUESTA` (10) · `DEPORTES` (`nba,tenis`) · `TAKE_PROFIT` (0.12) · `STOP_LOSS` (0.12; 0 = sin stop) ·
`VENTAJA_MINIMA` (0.05) · `VENTAJA_MAXIMA` (0.10) · `PRECIO_MAXIMO` (0.85) · `UNA_POR_PARTIDO` (si) · `MAX_POSICIONES` (5) · `PERDIDA_MAXIMA_DIA` (30) · `PESO_CASAS` (0.5) · `MOVIMIENTO_FUERTE` (0.08) · `VENTAJA_EXTRA` (0.03)

## Resultados

- `ledger/resumen.md`: apuestas abiertas, cerradas y total.
- `ledger/estado.json`: registro completo.

## Advertencias

- Es un modelo simple: en tenis no sabe el punto exacto ni quién saca (usa el marcador por juegos).
- GitHub a veces atrasa las corridas varios minutos; en vivo el precio cambia rápido.
- La venta al +12% queda puesta en Kalshi y se ejecuta sola.
- Las comisiones de Kalshi ya se restan en los resultados.
- Pruébalo varias semanas en práctica antes de usar dinero real.

## En tu computadora (opcional)

```bash
pip install -r requirements.txt
python -m pytest -q
python -m kalshi_deportes correr
```
