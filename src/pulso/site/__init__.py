"""Datos de la web de Pulso PVPC (la app React de ``web/`` los pinta; Netlify la compila).

Uso: ``python -m pulso.site [--outputs data/outputs] [--site site] [--url https://…]``.
Lee los mismos ficheros que la app Streamlit (data/outputs) y escribe, sin Node ni Plotly:

- ``site/data/web.json``: todo lo que pintan las vistas (Resumen, Próximos días, Ahorro,
  Precisión, Backtest y Método); el contrato está en ``pulso.site.web`` y en
  ``web/src/lib/datos.ts``.
- ``site/data/forecast.json``: contrato de la calculadora (ver _interno/fase8a-web-estatica.md).
- ``site/data/backtest/h{H}-{AAAA-MM}.json``: serie compacta por antelación x mes para el
  explorador (``t0`` en ms UTC, ``dt`` desfases en horas solo si hay huecos, ``y``, ``yhat``,
  ``p10``, ``p90``). Se cargan bajo demanda.
- ``site/assets/og.png`` (copia de docs/img/escritorio.png si no existe).

``site/assets/ahorro.js`` (calculadora) y ``site/assets/hoy.js`` (panel «Hoy en la luz») NO se
generan aquí: son la lógica compartida que usa la app y que comprueban los tests (Python y
``node --test tests/site_js/``). ``site/index.html`` y ``site/app/`` los compila Vite.
"""
