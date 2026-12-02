"""Web estática de Pulso PVPC (Netlify publica la carpeta site/ tal cual, sin build).

Uso: ``python -m pulso.site [--outputs data/outputs] [--site site] [--url https://…]``.
Lee los mismos ficheros que la app Streamlit (data/outputs) y escribe:

- ``site/index.html``: todas las secciones (hero, 01 próximos días, 02 calculadora, 03 mapa,
  04 precisión, 05 backtest, 06 metodología y fuentes). HTML y CSS propios
  (``site/assets/pulso.css``, escrito a mano) y Plotly.js por CDN con versión fijada.
- ``site/data/forecast.json``: contrato para la calculadora (ver _interno/fase8a-web-estatica.md).
- ``site/data/figs/*.json``: figuras Plotly (paleta oscura; el JS de la página las pasa a la
  paleta clara con ``prefers-color-scheme: light``).
- ``site/data/backtest/h{H}-{AAAA-MM}.json``: serie compacta por antelación x mes para el
  explorador 05 (``t0`` en ms UTC, ``dt`` desfases en horas solo si hay huecos, ``y``, ``yhat``,
  ``p10``, ``p90`` y ``ticks``). Se cargan bajo demanda.
- ``site/assets/og.png`` (copia de docs/img/escritorio.png si no existe) y ``favicon.svg``.

``site/assets/ahorro.js`` NO se genera aquí: es la calculadora en el navegador.

Marcado de la calculadora (ids estables que usa ahorro.js)
-----------------------------------------------------------
- ``#calc``            contenedor; ``data-forecast="data/forecast.json"``.
- ``#calc-preset``     <select>; cada <option> lleva ``value`` = id del preset de forecast.json,
                       ``data-kwh`` y ``data-hours`` (valores por defecto del aparato).
- ``#calc-kwh``        <input type=number> kWh (min 0.1, max 200, step 0.1).
- ``#calc-horas``      <input type=number> horas seguidas (min 1, max 12).
- ``#calc-dias``       grupo de <button class="p-seg" data-dia="todos"|"AAAA-MM-DD"
                       aria-pressed="true|false">; el JS mueve ``aria-pressed`` al pulsar.
- ``#calc-aviso``      aviso «Sin PVPC estimado» (div ``hidden`` si todos los días traen PVPC;
                       el JS puede mostrarlo/ocultarlo según el día elegido).
- ``#calc-resultado``  vacío (aria-live=polite): el JS escribe aquí. Clases disponibles en
                       pulso.css, iguales a las de la app: un día → ``.p-stats > .p-stat > b +
                       span``; todos → ``ul.p-dias > li.p-dia > .d (+ i) / .p-chips >
                       span.p-chip[.est] / .m (+ span)``; mensajes → ``p.p-nota``.
- ``#calc-nota``       nota de método (texto de impuestos según haya PVPC) con
  ``#calc-precision``  la frase de precisión del PVPC (pvpc_validation_summary.json).

Explorador del backtest: ``#bt`` (``data-h``), botones ``#bt-h [data-h]``, rango ``#bt-mes``
y cifras ``#bt-cov-h``, ``#bt-cov-m``, ``#bt-mae``; lo maneja el JS en línea de index.html.
"""
