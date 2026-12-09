# ruff: noqa: E501, RUF001  (plantilla HTML/JS: líneas de marcado y tipografía española)
"""HTML de la web estática: mismas secciones, textos y cifras que app/streamlit_app.py."""

from __future__ import annotations

import json
from html import escape

import numpy as np
import pandas as pd

from pulso.site.datos import (
    MODELOS,
    PRESETS,
    REFERENCIA,
    Entradas,
    fecha_corta,
    fecha_larga,
    mae_horizonte,
    mes_legible,
    modelo_principal,
    num,
)

AUTOR = "Marco Padilla Gómez"
LINKEDIN = "https://www.linkedin.com/in/marco-padilla-gomez/"
TITULO = "Pulso PVPC · pronóstico del precio de la electricidad"
DESCRIPCION = (
    "Pronóstico del precio mayorista de la luz en España (OMIE) de 2 a 7 días vista, con las "
    "horas más baratas de cada día y una calculadora de ahorro, validado con un backtest de un "
    "año sin información futura."
)
PLOTLY_JS = "https://cdn.jsdelivr.net/npm/plotly.js-cartesian-dist-min@4.1.1/plotly-cartesian.min.js"
PLOTLY_SRI = "sha384-zc4SwKObGL/W0M3RUI09UPWjlgIZHfbwMgcZO6713mRh78tfUmIQKhzCyE2LIiUg"
FUENTES = (
    "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500"
    "&family=IBM+Plex+Sans:wght@400;500;600&family=Instrument+Serif:ital@0;1&display=swap"
)
FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="14" fill="#111317"/>'
    '<path d="M8 38h12l6-16 8 26 6-18 4 8h12" fill="none" stroke="#3987e5" stroke-width="5" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '<circle cx="50" cy="16" r="6" fill="#e0625e"/></svg>'
)


# --- Cálculo de textos y cifras ------------------------------------------------


def _svg_pulso(valores) -> str:
    v = np.asarray(valores, dtype=float)
    v = v[~np.isnan(v)]
    if len(v) < 2:
        return ""
    w, h = 600.0, 56.0
    lo, hi = v.min(), v.max()
    ys = h - 4 - (v - lo) / (hi - lo or 1) * (h - 8)
    xs = np.linspace(0, w, len(v))
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys, strict=True))
    return (f'<svg class="p-pulso" viewBox="0 0 {w:.0f} {h:.0f}" preserveAspectRatio="none" '
            f'aria-hidden="true" focusable="false"><path pathLength="1" d="{d}"/></svg>')  # fmt: skip


def _fila_dia(d, df: pd.DataFrame, etiqueta: str, estimado: bool) -> str:
    df = df.dropna(subset=["yhat"])
    if df.empty:
        return ""
    baratas = df.nsmallest(3, "yhat").sort_values("start_utc")
    clase = "p-chip est" if estimado else "p-chip"
    chips = "".join(f'<span class="{clase}">{t.hour:02d}h</span>' for t in baratas["start_local"])
    sub = "€/MWh media"
    if estimado and baratas[["yhat_p10", "yhat_p90"]].notna().all(axis=None):
        sub = (f"media · esas horas {num(baratas['yhat_p10'].mean(), 0)}–"
               f"{num(baratas['yhat_p90'].mean(), 0)}")  # fmt: skip
    return (f'<li class="p-dia p-cristal p-revela"><div class="d">{fecha_corta(d)}<i>{etiqueta}</i></div>'
            f'<div class="p-chips">{chips}</div>'
            f'<div class="m">{num(df["yhat"].mean(), 0)}<span>{sub}</span></div></li>')  # fmt: skip


def _texto_cobertura(resumen: pd.DataFrame | None, principal: str, nominal: int) -> str:
    if resumen is None:
        return ""
    r = resumen[resumen["model"] == principal]
    cov_hz = pd.to_numeric(r.loc[r["dimension"] == "horizon", "coverage_p10_p90"], errors="coerce")
    cov_hz = cov_hz.dropna()
    if cov_hz.empty:
        return ""
    lo, hi = cov_hz.min() * 100, cov_hz.max() * 100
    rango = f"un {num(lo)} %" if abs(hi - lo) < 0.05 else f"entre un {num(lo)} % y un {num(hi)} %"
    texto = f"La franja aspira al {nominal} %. En el periodo de test cubre {rango} según la antelación"
    meses = r[r["dimension"] == "month"].copy()
    meses["n"] = pd.to_numeric(meses["n"], errors="coerce")
    meses["cov"] = pd.to_numeric(meses["coverage_p10_p90"], errors="coerce")
    meses = meses[(meses["n"] >= 24 * 20) & meses["cov"].notna()]
    if hi < nominal - 1:
        texto += ": el precio se movió más de lo que el modelo esperaba"
        if not meses.empty:
            peor = meses.loc[meses["cov"].idxmin()]
            texto += (f", y en {mes_legible(str(peor['value']))} se quedó en un "
                      f"{num(peor['cov'] * 100, 0)} %")  # fmt: skip
        texto += ". Se documenta como limitación conocida; recalibrar la banda es el siguiente paso."
    elif lo > nominal + 1:
        texto += ": es algo más ancha de lo necesario (conservadora)."
    else:
        texto += ": está bien calibrada."
    return f'<p class="p-nota">{texto}</p>'


def contexto(ent: Entradas, pub: pd.DataFrame, fc: pd.DataFrame, contrato: dict) -> dict:
    meta, resumen, meta_bt = ent.meta, ent.resumen, ent.meta_bt
    c: dict = {"avisos": list(ent.avisos)}
    q = meta.get("quantiles") or [0.1, 0.9]
    try:
        nominal = round((float(max(q)) - float(min(q))) * 100)
    except (TypeError, ValueError):
        nominal = 80
    c["nominal"] = nominal
    veces = f"{nominal // 10} de cada 10 veces" if nominal % 10 == 0 else f"el {nominal} % de las veces"
    corte = str(meta.get("run_time_local") or "14:00")
    c["corte"] = corte

    principal_bt = modelo_principal(resumen["model"].unique()) if resumen is not None else "lgbm_meteo"
    glob = None
    if resumen is not None:
        g = resumen[resumen["dimension"] == "global"].set_index("model")
        if principal_bt in g.index and REFERENCIA in g.index:
            glob = g

    try:
        run_date = pd.to_datetime(meta.get("run_date") or ent.forecast["run_date"].max()).date()
    except (TypeError, ValueError):
        run_date = ent.forecast["run_date"].max()
    intervalo = meta_bt.get("interval") or {}
    ini, fin = intervalo.get("start_date"), intervalo.get("end_date")
    try:
        dias_test = (pd.Timestamp(fin) - pd.Timestamp(ini)).days + 1 if ini and fin else None
    except (TypeError, ValueError):
        ini = fin = dias_test = None

    if glob is not None:
        skill = float(glob.loc[principal_bt, "skill"])
        mae_m = float(glob.loc[principal_bt, "mae"])
        mae_r = float(glob.loc[REFERENCIA, "mae"])
        n = int(glob.loc[principal_bt, "n"])
        c["cifra"] = (f'<span data-cuenta="{skill * 100:.1f}" data-dec="1">{num(skill * 100)}</span>'
                      "<small>%</small>")  # fmt: skip
        c["cifra_txt"] = f"{num(skill * 100)} %"
        c["titular"] = ("menos error que la <em>referencia de persistencia</em>: repetir el último "
                        "día de precios publicado, el benchmark más difícil de batir a corto plazo.")  # fmt: skip
        periodo_t = f"{num(dias_test, 0)} días" if dias_test else "el periodo"
        c["stats"] = (
            f'<div class="p-stat p-cristal p-revela"><b data-cuenta="{mae_m:.1f}" data-dec="1">'
            f"{num(mae_m)}</b><span>€/MWh de error medio (D+2…D+7)</span></div>"
            f'<div class="p-stat p-cristal p-revela"><b data-cuenta="{mae_r:.1f}" data-dec="1">'
            f"{num(mae_r)}</b><span>€/MWh la referencia de persistencia</span></div>"
            f'<div class="p-stat p-cristal p-revela"><b data-cuenta="{n}" data-dec="0">{num(n, 0)}</b>'
            f"<span>horas pronosticadas en {periodo_t} de test</span></div>"
        )  # fmt: skip
    else:
        c["cifra"], c["cifra_txt"], c["titular"], c["stats"] = "—", "", "Backtest aún no disponible.", ""
    c["pulso"] = _svg_pulso(pd.concat([pub["yhat"], fc["yhat"]]).to_numpy())
    c["actualizado"] = f"Actualizado {fecha_larga(run_date)} · corte {escape(corte)} (hora peninsular)"

    # 01 · Próximos días
    d1 = meta.get("omie_d1_published")
    d1_publicado = (not pub.empty) if d1 is None else (bool(d1) and not pub.empty)
    manana = fecha_corta(run_date + pd.Timedelta(days=1))
    if not d1_publicado:
        c["titulo_2"] = "Pronóstico a 2–7 días, con su incertidumbre."
        c["lead_2"] = (f"Pronóstico del precio para los próximos días, con la franja donde debería "
                       f"caer {veces}. A las {escape(corte)} del {fecha_corta(run_date)} OMIE aún no "
                       f"había publicado completo el precio de mañana ({manana}), así que hoy no se "
                       "muestra.")  # fmt: skip
    else:
        c["titulo_2"] = "Precio publicado de mañana y pronóstico a 2–7 días."
        c["lead_2"] = (f"La línea oscura es el precio de mañana ({manana}), ya publicado por OMIE. La "
                       f"azul es el pronóstico para los días siguientes, con la franja donde debería "
                       f"caer el precio {veces}.")  # fmt: skip
    filas = [_fila_dia(d, df, "publicado", estimado=False) for d, df in pub.groupby("target_date")]
    filas += [_fila_dia(d, df, f"estimado D+{int(df['horizon'].iloc[0])}", estimado=True)
              for d, df in fc.groupby("target_date")]  # fmt: skip
    c["filas"] = "".join(filas)
    ancho = (fc["yhat_p90"] - fc["yhat_p10"]).median() if not fc.empty else float("nan")
    c["nota_rank"] = (
        f'<p class="p-nota">En los días pronosticados (borde discontinuo) el orden es una '
        f"estimación: la franja del {nominal} % mide de mediana {num(ancho, 0)} €/MWh de ancho, así "
        "que horas con precios parecidos pueden cambiar de puesto. A la derecha, la media del día y "
        "la franja media de esas 3 horas.</p>"
        if pd.notna(ancho) else ""
    )  # fmt: skip

    # 02 · Calculadora (los resultados los pinta assets/ahorro.js)
    dias = contrato["days"]
    c["calc_dias"] = [(d["date"], d["label"]) for d in dias]
    con_pvpc = [any(h["pvpc"] is not None for h in d["hours"]) for d in dias]
    c["calc_sin_pvpc"] = not all(con_pvpc)
    c["calc_impuestos"] = (
        "Coste = kWh &times; precio medio del bloque (€/MWh) / 1000, con impuesto eléctrico "
        "(5,11 %) e IVA (21 %). Es solo el término de energía: no incluye potencia ni alquiler del "
        "contador."
        if any(con_pvpc)
        else "Coste = kWh &times; precio medio del bloque (€/MWh) / 1000, sin impuestos."
    )
    val = ent.val_pvpc or {}
    mae2, mae7 = mae_horizonte(val, 2), mae_horizonte(val, 7)
    if pd.notna(mae2):
        extra = f" y {num(mae7, 0)} €/MWh a 7 días" if pd.notna(mae7) else ""
        periodo_val = ""
        try:
            v_ini, v_fin = pd.Timestamp(val["test_start"]).date(), pd.Timestamp(val["test_end"]).date()
            periodo_val = f" (validación del {fecha_larga(v_ini)} al {fecha_larga(v_fin)})"
        except (KeyError, TypeError, ValueError):
            pass
        c["calc_precision"] = (
            f"Precisión: la estimación del PVPC se equivoca de media {num(mae2, 0)} €/MWh a 2 días "
            f"vista ({num(mae2 / 10, 1)} céntimos por kWh){extra}{periodo_val}."
        )
    else:
        c["calc_precision"] = "Aún no hay una validación publicada de la estimación del PVPC."

    # 03 · Mapa: ¿hay horas sin precio?
    c["mapa_gris"] = bool(pd.concat([pub["yhat"], fc["yhat"]]).isna().any())

    # 04 · Skill por horizonte
    c["skill"] = ""
    if resumen is not None:
        hz = resumen[(resumen["dimension"] == "horizon") & (resumen["model"] == principal_bt)].copy()
        hz["h"] = hz["value"].astype(int)
        tope = max(float(hz["skill"].abs().max() or 0), 1e-9)
        c["skill"] = "".join(
            f'<div class="p-barra" style="--v:{max(abs(r.skill) / tope, 0.04):.3f}">'
            f'<b>{"+" if r.skill > 0 else ""}{num(r.skill * 100, 0)}%</b><i{" class=neg" if r.skill < 0 else ""}></i>'
            f"<span>D+{r.h}</span></div>"
            for r in hz.sort_values("h").itertuples()
        )

    # 05 · Cobertura
    c["nota_cobertura"] = _texto_cobertura(resumen, principal_bt, nominal)

    # 06 · Metodología
    c["periodo"] = (f"del {fecha_larga(pd.Timestamp(ini).date())} al "
                    f"{fecha_larga(pd.Timestamp(fin).date())}" if ini and fin
                    else "durante un año completo")  # fmt: skip
    return c


# --- HTML -----------------------------------------------------------------------


def _seccion(id_: str, kicker: str, titulo: str, lead: str | None = None) -> str:
    lead_html = f'<p class="p-lead">{lead}</p>' if lead else ""
    return (f'<header class="p-sec-cab"><p class="p-kicker">{escape(kicker)}</p>'
            f'<h2 id="{id_}-t">{escape(titulo)}</h2>{lead_html}</header>')  # fmt: skip


def _grafico(c: dict, clave: str, etiqueta: str, alto: int) -> str:
    ruta = c["figs"].get(clave)
    if not ruta:
        return ""
    return (f'<div class="p-graf" data-fig="{ruta}" role="img" aria-label="{escape(etiqueta)}" '
            f'style="min-height:{alto}px"></div>')  # fmt: skip


def _calculadora(c: dict) -> str:
    opciones = "".join(
        f'<option value="{i}" data-kwh="{k:g}" data-hours="{h}"{" selected" if n == 0 else ""}>'
        f"{escape(nom)}</option>"
        for n, (i, nom, k, h) in enumerate(PRESETS)
    )
    _, _, kwh0, h0 = PRESETS[0]
    dias = '<button type="button" class="p-seg" data-dia="todos" aria-pressed="true">Todos</button>'
    dias += "".join(
        f'<button type="button" class="p-seg" data-dia="{d}" aria-pressed="false">{escape(lab)}</button>'
        for d, lab in c["calc_dias"]
    )
    oculto = "" if c["calc_sin_pvpc"] else " hidden"
    return f"""
<div id="calc" class="p-calc" data-forecast="data/forecast.json">
  <div class="p-campos">
    <label class="p-campo p-campo-ancho"><span>Consumo</span>
      <select id="calc-preset" name="preset">{opciones}</select></label>
    <label class="p-campo"><span>Energía (kWh)</span>
      <input id="calc-kwh" name="kwh" type="number" inputmode="decimal" min="0.1" max="200"
        step="0.1" value="{kwh0:g}"></label>
    <label class="p-campo"><span>Horas seguidas</span>
      <input id="calc-horas" name="horas" type="number" inputmode="numeric" min="1" max="12"
        step="1" value="{h0}"></label>
  </div>
  <div class="p-campo"><span id="calc-dias-l">Día</span>
    <div id="calc-dias" class="p-segs" role="group" aria-labelledby="calc-dias-l">{dias}</div>
  </div>
  <div id="calc-aviso" class="p-aviso"{oculto}><b>Sin PVPC estimado.</b> En los días marcados
    como «mayorista» los bloques se ordenan por el precio de OMIE, sin peajes, cargos ni impuestos.
    Los peajes del PVPC cambian según el periodo (punta, llano y valle), así que para el
    consumidor el bloque más barato puede ser otro, y el coste real en la factura será mayor.</div>
  <div id="calc-resultado" class="p-calc-res" aria-live="polite">
    <noscript><p class="p-nota">La calculadora necesita JavaScript.</p></noscript>
  </div>
  <p id="calc-nota" class="p-nota">{c["calc_impuestos"]} El consumo se reparte por igual entre las
  horas del bloque. El bloque se busca dentro del día elegido, de 00:00 a 24:00, sin pasar a la
  madrugada siguiente; los días de cambio de hora cuentan sus 23 o 25 horas reales. La franja sale
  de los percentiles 10 y 90 de cada hora y es orientativa.
  <span id="calc-precision">{escape(c["calc_precision"])}</span></p>
</div>"""


def _backtest(c: dict) -> str:
    bt = c["backtest"]
    if not bt:
        return ('<p class="p-nota">Aún no hay predicciones de backtest '
                "(<code>data/outputs/backtest_predictions.parquet</code>).</p>")  # fmt: skip
    hs = "".join(
        f'<button type="button" class="p-seg" data-h="{h}" '
        f'aria-pressed="{"true" if h == bt["h0"] else "false"}">D+{h}</button>'
        for h in bt["horizontes"]
    )
    i0 = len(bt["meses"]) - 1
    st0 = bt["stats"][str(bt["h0"])]
    m0 = st0.get(bt["m0"], {"cov": "—", "mae": "—"})
    indice = {"meses": bt["meses"], "stats": bt["stats"]}
    datos = json.dumps(indice, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f"""
<div id="bt" class="p-bt" data-h="{bt["h0"]}">
  <div class="p-campo"><span id="bt-h-l">Antelación</span>
    <div id="bt-h" class="p-segs" role="group" aria-labelledby="bt-h-l">{hs}</div></div>
  <label class="p-campo"><span>Mes · <output id="bt-mes-txt">{escape(bt["meses"][-1]["label"])}</output></span>
    <input id="bt-mes" type="range" min="0" max="{i0}" step="1" value="{i0}"
      aria-valuetext="{escape(bt["meses"][-1]["label"])}"></label>
  {_grafico(c, "backtest", "Pronóstico frente a precio real, hora a hora, en el mes elegido", 320)}
  <div class="p-stats">
    <div class="p-stat"><b id="bt-cov-h">{st0["cov_h"]}%</b><span>dentro de la franja,
      <span id="bt-cov-h-l">D+{bt["h0"]}</span> todo el año</span></div>
    <div class="p-stat"><b id="bt-cov-m">{m0["cov"]}%</b><span>dentro de la franja en
      <span id="bt-cov-m-l">{escape(mes_legible(bt["m0"]))}</span></span></div>
    <div class="p-stat"><b id="bt-mae">{m0["mae"]}</b><span>€/MWh de error medio ese mes</span></div>
  </div>
  <script type="application/json" id="bt-index">{datos}</script>
</div>"""


def _hoy(c: dict) -> str:
    """Panel «Hoy en la luz»: lo pinta assets/hoy.js con la hora de Madrid del visitante."""
    hoy = c.get("hoy")
    if not hoy:
        return ""
    datos = json.dumps(hoy, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f"""
<section class="p-sec p-hoy" id="hoy" aria-labelledby="hoy-t">
  <header class="p-sec-cab"><p class="p-kicker"><span class="dot" aria-hidden="true"></span>En directo</p>
  <h2 id="hoy-t">Hoy en la luz</h2>
  <p class="p-lead" id="hoy-lead">Precio de cada hora de hoy, con la hora actual y las horas más
  baratas del día.</p></header>
  <div class="p-hoy-rejilla" data-listo="0">
    <div class="p-cristal p-hoy-ahora" style="--i:0">
      <svg class="p-anillo" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
        <circle class="pista" cx="60" cy="60" r="52" pathLength="100"/>
        <circle class="valor" cx="60" cy="60" r="52" pathLength="100"/>
      </svg>
      <div class="p-anillo-txt" aria-live="polite">
        <span class="k" id="hoy-ahora-k">Ahora</span>
        <b id="hoy-precio">—</b>
        <span class="u" id="hoy-unidad"></span>
        <span class="p-nivel" id="hoy-nivel"></span>
      </div>
    </div>
    <div class="p-hoy-cifras">
      <div class="p-cristal p-hoy-cifra" style="--i:1"><span>Media del día</span><b id="hoy-media">—</b>
        <small id="hoy-media-h"></small></div>
      <div class="p-cristal p-hoy-cifra" style="--i:2"><span>Más barata</span><b id="hoy-min">—</b>
        <small id="hoy-min-h"></small></div>
      <div class="p-cristal p-hoy-cifra" style="--i:3"><span>Más cara</span><b id="hoy-max">—</b>
        <small id="hoy-max-h"></small></div>
    </div>
    <div class="p-cristal p-hoy-curva" style="--i:4">
      <div class="p-hoy-curva-cab"><span id="hoy-dia">—</span><output id="hoy-lectura" aria-live="polite"></output></div>
      <div class="p-curva-caja">
        <svg id="hoy-svg" class="p-curva" viewBox="0 0 480 150" preserveAspectRatio="none" role="slider"
          tabindex="0" aria-label="Precio por hora del día; flechas para recorrer las horas"
          aria-describedby="hoy-lectura"></svg>
        <span class="p-hoy-punto" id="hoy-punto" hidden></span>
      </div>
      <div class="p-curva-ejes" id="hoy-ejes" aria-hidden="true"></div>
      <p class="p-kicker p-sub">Horas baratas</p>
      <div id="hoy-baratas" class="p-chips"></div>
      <p class="p-nota" id="hoy-fuente"></p>
    </div>
  </div>
  <noscript><p class="p-nota">El panel de hoy necesita JavaScript.</p></noscript>
  <script type="application/json" id="hoy-datos">{datos}</script>
</section>"""


def _pct(x) -> str:
    return "—" if x is None else f"{num(x * 100, 1)} %"


def _oraculo(c: dict) -> str:
    """03 · Ahorro frente al oráculo (datos de data/outputs/ahorro_oraculo.json)."""
    o = c.get("oraculo")
    if not o or not o.get("titular", {}).get("3"):
        return ""
    if not all(isinstance(o["titular"]["3"].get(c), (int, float))
               for c in ("captura", "ahorro", "ahorro_oraculo", "arrepentimiento")):
        return ""  # sin ahorro posible (p. ej. precios planos): no hay captura que mostrar
    t = o["titular"]["3"]
    modelos = {m: {"nombre": MODELOS.get(m, (m,))[0], "k": v} for m, v in o["modelos_d2"].items()}
    datos = {"titular": o["titular"], "por_horizonte": o["por_horizonte"], "modelos": modelos}
    js = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    coche = o.get("coche") or {}
    ks = "".join(
        f'<button type="button" class="p-seg" data-k="{k}" aria-pressed="{"true" if k == "3" else "false"}">'
        f"{k} h</button>" for k in ("1", "2", "3", "6") if o["titular"].get(k)
    )
    try:
        ini = fecha_larga(pd.Timestamp(o["periodo"]["inicio"]).date())
        fin = fecha_larga(pd.Timestamp(o["periodo"]["fin"]).date())
        periodo = f"del {ini} al {fin}"
    except (KeyError, TypeError, ValueError):
        periodo = "en el año de test"
    euros = coche.get("ahorro_anual_eur")
    coche_html = (
        f'<div class="p-cristal p-revela p-or-coche"><span>Coche eléctrico · {num(coche.get("kwh"), 0)} kWh '
        f'en {coche.get("horas")} h cada día</span><b><span data-cuenta="{euros:.0f}" data-dec="0">'
        f'{num(euros, 0)}</span> €<small>/año</small></b><span>de ahorro frente a cargar sin mirar el precio, '
        f'de {num(coche.get("ahorro_oraculo_anual_eur"), 0)} € posibles. Solo precio mayorista, sin peajes '
        "ni impuestos.</span></div>"
        if euros is not None else ""
    )  # fmt: skip
    return f"""
<section class="p-sec" id="ahorro" aria-labelledby="ahorro-t">
  {_seccion("ahorro", "03 · Ahorro frente al oráculo",
            "¿Cuánto del ahorro posible se queda quien sigue el pronóstico?",
            "Cada día del año de test se elige el bloque de horas más barato según el pronóstico "
            "a 2 días y se paga su precio real. Se compara con un oráculo que conoce de antemano el "
            "precio real y con consumir sin planificar (precio medio del día).")}
  <div class="p-or" id="oraculo">
    <div class="p-campo"><span id="or-k-l">Horas seguidas de consumo</span>
      <div class="p-segs" role="group" aria-labelledby="or-k-l">{ks}</div></div>
    <div class="p-or-rejilla">
      <div class="p-cristal p-revela p-or-anillo">
        <svg class="p-anillo" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
          <circle class="pista" cx="60" cy="60" r="52" pathLength="100"/>
          <circle class="valor" cx="60" cy="60" r="52" pathLength="100"
            style="stroke-dashoffset:{100 - t["captura"] * 100:.1f}"/>
        </svg>
        <div class="p-anillo-txt"><span class="k">Pulso captura</span>
          <b id="or-captura">{num(t["captura"] * 100, 1)}<small>%</small></b>
          <span class="u">del ahorro del oráculo</span></div>
      </div>
      <div class="p-or-cifras">
        <div class="p-cristal p-revela p-hoy-cifra"><span>Ahorro medio</span>
          <b id="or-ahorro">{num(t["ahorro"], 1)}</b><small id="or-ahorro-h">€/MWh de {num(t["ahorro_oraculo"], 1)} posibles</small></div>
        <div class="p-cristal p-revela p-hoy-cifra"><span>Días con el bloque exacto</span>
          <b id="or-acierto">{_pct(t["acierto"])}</b><small id="or-solape">solapado ≥ 50 %: {_pct(t["solape_50"])}</small></div>
        <div class="p-cristal p-revela p-hoy-cifra"><span>Se deja sin aprovechar</span>
          <b id="or-arrep">{num(t["arrepentimiento"], 1)}</b><small>€/MWh al día frente al oráculo</small></div>
      </div>
      <div class="p-cristal p-revela p-or-modelos">
        <p class="p-kicker">Dinero sin aprovechar frente al oráculo (€/MWh, menos es mejor)</p>
        <ul id="or-barras" class="p-hbarras"></ul>
      </div>
      <div class="p-cristal p-revela p-or-horiz">
        <p class="p-kicker">Captura según la antelación</p>
        <div id="or-horiz" class="p-skill"></div>
      </div>
      {coche_html}
    </div>
    <p class="p-nota">Captura = (media del día − bloque elegido) / (media del día − bloque del
    oráculo), sumando todos los días del test ({periodo}). Las horas baratas siguen un patrón diario
    muy marcado, así que hasta repetir el día anterior captura más del 90 %: lo que distingue a un
    modelo es cuánto deja sin aprovechar. Precio mayorista de OMIE, sin peajes ni impuestos.</p>
    <script type="application/json" id="or-datos">{js}</script>
  </div>
</section>"""


def render(c: dict) -> str:
    url = c.get("url") or ""
    og_img = f"{url}/assets/og.png" if url else "assets/og.png"
    og_url = f'<meta property="og:url" content="{escape(url)}/">' if url else ""
    canonical = f'<link rel="canonical" href="{escape(url)}/">' if url else ""
    avisos = "".join(f'<div class="p-aviso">{escape(m)}</div>' for m in c["avisos"])
    tema = json.dumps(c["tema"], separators=(",", ":"))
    filas = (f'<p class="p-kicker p-sub">Las 3 horas más baratas de cada día</p>'
             f'<ul class="p-dias p-dias-tarjetas">{c["filas"]}</ul>{c["nota_rank"]}'
             if c["filas"] else "")  # fmt: skip
    gris = ('<p class="p-nota">Las casillas grises son horas sin precio: no cuentan como caras '
            "ni entran en el reparto de tercios.</p>" if c["mapa_gris"] else "")  # fmt: skip
    if c["figs"].get("precision"):
        precision = (
            _grafico(c, "precision", "Error medio por antelación de Pulso y de las referencias", 330)
            + '<p class="p-kicker p-sub">Mejora sobre la referencia de persistencia (skill)</p>'
            f'<div class="p-skill">{c["skill"]}</div>'
            '<p class="p-nota">Skill = 1 − error de Pulso / error de la referencia de persistencia. '
            "0 % equivale a empatar. Error medido como MAE horario en €/MWh.</p>"
        )
    else:
        precision = ('<p class="p-nota">Aún no hay resultados de backtest '
                     "(<code>data/outputs/backtest_summary.csv</code>).</p>")  # fmt: skip
    corte = escape(c["corte"])
    n = 4 if c.get("oraculo") else 3
    c["n_mapa"], c["n_prec"], c["n_bt"], c["n_met"] = (f"{i:02d}" for i in range(n, n + 4))
    enlaces = [("hoy", "Hoy"), ("proximos", "Próximos días"), ("calculadora", "Calculadora"),
               ("ahorro", "Ahorro"), ("mapa", "Mapa"), ("precision", "Precisión"),
               ("backtest", "Backtest"), ("metodologia", "Método")]  # fmt: skip
    presentes = {"hoy": bool(c.get("hoy")), "ahorro": bool(c.get("oraculo"))}
    nav = "".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in enlaces if presentes.get(i, True))
    return f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(TITULO)}</title>
<meta name="description" content="{escape(DESCRIPCION)}">
<meta name="color-scheme" content="dark light">
<meta name="theme-color" content="#111317" media="(prefers-color-scheme: dark)">
<meta name="theme-color" content="#f6f4ee" media="(prefers-color-scheme: light)">
{canonical}
<meta property="og:type" content="website">
<meta property="og:locale" content="es_ES">
<meta property="og:site_name" content="Pulso PVPC">
<meta property="og:title" content="{escape(TITULO)}">
<meta property="og:description" content="{escape(DESCRIPCION)}">
<meta property="og:image" content="{escape(og_img)}">
<meta property="og:image:alt" content="Portada de Pulso PVPC con la cifra de mejora y el gráfico de próximos días">
{og_url}
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="assets/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FUENTES}">
<link rel="stylesheet" href="assets/pulso.css">
<link rel="preload" as="fetch" href="data/forecast.json" crossorigin>
</head>
<body>
<a class="p-saltar" href="#contenido">Saltar al contenido</a>
<header class="p-nav">
  <a class="p-nav-marca" href="#contenido"><span class="dot" aria-hidden="true"></span>Pulso PVPC</a>
  <nav aria-label="Secciones"><ul>{nav}</ul></nav>
</header>
<main id="contenido" class="p-pagina">

<section class="p-hero" aria-label="Resumen">
  <div class="p-hero-txt">
    <p class="p-kicker">Pronóstico del precio de la luz · España</p>
    <h1 class="p-h1"><span class="p-cifra">{c["cifra"]}</span>
    <span class="p-titular">{c["titular"]}</span></h1>
    <p class="p-lead">Pronóstico del precio mayorista de la luz en España (OMIE) de 2 a 7 días vista,
    con las horas más baratas de cada día, validado con un backtest de un año sin información
    futura.</p>
  </div>
  <div class="p-hero-panel">
    <div class="p-cristal p-revela p-hero-pulso">
      <p class="p-kicker">Precio de mañana y próximos días</p>
      {c["pulso"]}
    </div>
    <div class="p-stats">{c["stats"]}</div>
  </div>
  <div class="p-hero-meta">
    <p class="p-meta">{c["actualizado"]}</p>
    <p class="p-meta">Versión 2 · incorpora la previsión de viento, radiación solar y temperatura
    (ECMWF vía Open-Meteo) tal como estaba disponible el día del pronóstico. El último día (D+7)
    queda casi sin meteorología, porque esa previsión aún no existe a esa hora.</p>
  </div>
</section>
{avisos}
{_hoy(c)}

<section class="p-sec" id="proximos" aria-labelledby="proximos-t">
  {_seccion("proximos", "01 · Próximos días", c["titulo_2"], c["lead_2"])}
  <div class="p-cristal p-revela p-tarjeta">
  {_grafico(c, "proximos", "Precio publicado de mañana y pronóstico horario a 2–7 días con su franja", 290)}
  </div>
  {filas}
</section>

<section class="p-sec" id="calculadora" aria-labelledby="calculadora-t">
  {_seccion("calculadora", "02 · Calculadora de ahorro",
            "Cuándo poner un consumo grande y cuánto se ahorra.",
            "Elige un aparato (o tu propio consumo), cuántas horas seguidas necesita y el día. La "
            "calculadora busca el bloque de horas más barato y lo compara con el precio medio del "
            "día y con el peor bloque.")}
  <div class="p-cristal p-revela p-tarjeta">{_calculadora(c)}</div>
</section>
{_oraculo(c)}

<section class="p-sec" id="mapa" aria-labelledby="mapa-t">
  {_seccion("mapa", f"{c['n_mapa']} · Mapa de la semana", "Horas baratas y caras de la semana.",
            "Cada casilla es una hora. El color compara con el resto de la semana: un tercio de "
            "las horas es barato, otro medio y otro caro. El punto marca las 3 horas más baratas "
            "de cada día.")}
  <div class="p-cristal p-revela p-tarjeta">
  <div class="p-leyenda"><span><i class="barato"></i>Barato</span><span><i class="medio"></i>Medio</span>
    <span><i class="caro"></i>Caro</span><span><i class="marca"></i>3 más baratas del día</span></div>
  {gris}
  {_grafico(c, "mapa", "Mapa de calor de precios por hora y día de la semana", 520)}
  </div>
</section>

<section class="p-sec" id="precision" aria-labelledby="precision-t">
  {_seccion("precision", f"{c['n_prec']} · Precisión", "Comparación con dos referencias y un modelo académico.")}
  <div class="p-rivales">
    <div class="p-rival p-cristal p-revela"><b>Referencia semanal</b>Repite el mismo día de la semana anterior.
      <br><code>lag-7</code></div>
    <div class="p-rival p-cristal p-revela"><b>Referencia de persistencia</b>Repite el último día de precios ya
      publicado.<br><code>persistencia</code></div>
  </div>
  <p class="p-lead">Un modelo solo aporta valor si mejora a estas referencias. Se compara además con
  un <b>LASSO autorregresivo (inspirado en LEAR)</b>, referencia académica del sector, y con el
  <b>LightGBM de Pulso</b>, entrenado por horizonte, en sus dos versiones: con previsión
  meteorológica (v2, la actual) y sin ella (v1). Cuanto más baja la línea, menor error.</p>
  <div class="p-cristal p-revela p-tarjeta">{precision}</div>
</section>

<section class="p-sec" id="backtest" aria-labelledby="backtest-t">
  {_seccion("backtest", f"{c['n_bt']} · Pronóstico frente a realidad", "Backtest de un año, hora a hora.",
            f"Cada día de test, el modelo solo vio lo publicado antes de las {corte} y predijo "
            "los días siguientes. Elige con cuántos días de antelación y qué mes ver.")}
  <div class="p-cristal p-revela p-tarjeta">{_backtest(c)}
  {c["nota_cobertura"]}</div>
</section>

<section class="p-sec" id="metodologia" aria-labelledby="metodologia-t">
  {_seccion("metodologia", f"{c['n_met']} · Metodología y límites", "Método, alcance y limitaciones.")}
  <ul class="p-metodo">
    <li class="p-cristal p-revela"><b>Backtest walk-forward «as-of»</b> {c["periodo"]}: cada día se
    reconstruye solo con los datos que estaban publicados a las {corte}, se reentrena cada 28 días y
    los hiperparámetros se fijaron antes del año de test, sin mirarlo.</li>
    <li class="p-cristal p-revela"><b>Qué predice:</b> el precio horario del mercado diario español
    (OMIE, €/MWh) de D+2 a D+7. D+1 no se predice: se muestra el precio publicado por OMIE cuando ya
    está completo a la hora del corte.</li>
    <li class="p-cristal p-revela"><b>Meteorología sin trampa.</b> Viento, sol y temperatura entran
    como la previsión que existía al corte (corridas anteriores de ECMWF), nunca como lo que pasó
    después. A D+7 esa previsión aún no está publicada, así que ese día depende casi solo del
    histórico de precios.</li>
    <li class="p-cristal p-revela"><b>No es una factura ni una recomendación.</b> El PVPC añade
    peajes, cargos, impuestos y una parte ligada a futuros. Las gráficas muestran el precio
    mayorista; la calculadora usa un PVPC estimado a partir de él y solo el término de energía (sin
    potencia, alquiler de contador ni bono social). 100 €/MWh = 0,10 €/kWh.</li>
  </ul>
  <p class="p-kicker p-sub">Fuentes</p>
  <ul class="p-lista">
    <li>Precios del mercado diario: <a href="https://www.omie.es" target="_blank" rel="noopener">OMIE</a>
    (Operador del Mercado Ibérico de Energía).</li>
    <li>Previsión meteorológica: <a href="https://open-meteo.com" target="_blank"
    rel="noopener">Open-Meteo</a> (modelo ECMWF IFS, archivo de corridas anteriores).</li>
    <li>Demanda y PVPC: <a href="https://www.ree.es/es/datos/apidatos" target="_blank"
    rel="noopener">REData, Red Eléctrica de España</a>.</li>
    <li>Los datos pertenecen a sus titulares y se usan según sus condiciones de uso; este
    proyecto no está afiliado a ninguno de ellos.</li>
  </ul>
</section>

<footer class="p-firma">Hecho por {escape(AUTOR)} · <a href="{escape(LINKEDIN)}" target="_blank"
rel="noopener">LinkedIn</a> · Python, LightGBM, Plotly</footer>
</main>

<script src="{PLOTLY_JS}" integrity="{PLOTLY_SRI}" crossorigin="anonymous" defer></script>
<script defer src="assets/ahorro.js"></script>
<script defer src="assets/hoy.js"></script>
<script defer src="assets/panel.js"></script>
<script>{_JS.replace("__TEMA__", tema)}</script>
</body>
</html>
"""


# Carga perezosa de figuras, cambio de tema y explorador del backtest (sin dependencias).
_JS = r"""
(function () {
  var TEMA = __TEMA__, CONF = {displayModeBar: false, scrollZoom: false, responsive: true};
  var claro = window.matchMedia('(prefers-color-scheme: light)');
  var cache = {};
  function tematiza(fig) {
    var s = JSON.stringify(fig);
    if (claro.matches) for (var k in TEMA) s = s.split(k).join(TEMA[k]);
    return JSON.parse(s);
  }
  function json(url) {
    if (!cache[url]) cache[url] = fetch(url).then(function (r) {
      if (!r.ok) throw new Error(url + ' ' + r.status); return r.json(); });
    return cache[url];
  }
  function pinta(el) {
    if (!window.Plotly) { el.dataset.pendiente = '1'; return; }
    Promise.all([json(el.dataset.fig), el._bt || null]).then(function (r) {
      var fig = r[0];
      if (r[1]) { fig = JSON.parse(JSON.stringify(fig)); aplicaBt(fig, r[1]); }
      var f = tematiza(fig);
      el.style.minHeight = '';
      return Plotly.react(el, f.data, f.layout, CONF);
    }).then(function () { el.dataset.listo = '1'; })
      .catch(function () { el.innerHTML = '<p class="p-nota">No se pudo cargar el gráfico.</p>'; });
  }
  var graficos = [].slice.call(document.querySelectorAll('[data-fig]'));
  var io = 'IntersectionObserver' in window ? new IntersectionObserver(function (es) {
    es.forEach(function (e) { if (e.isIntersecting) { io.unobserve(e.target); e.target.dataset.ver = '1'; pinta(e.target); } });
  }, {rootMargin: '300px 0px'}) : null;
  function arranca() {
    graficos.forEach(function (el) { if (io) io.observe(el); else { el.dataset.ver = '1'; pinta(el); } });
  }
  window.addEventListener('load', function () {
    graficos.forEach(function (el) { if (el.dataset.pendiente) { delete el.dataset.pendiente; pinta(el); } });
  });
  var retema = function () { graficos.forEach(function (el) { if (el.dataset.ver) pinta(el); }); };
  if (claro.addEventListener) claro.addEventListener('change', retema); else if (claro.addListener) claro.addListener(retema);

  // --- Explorador del backtest (05) ---
  var bt = document.getElementById('bt');
  var fmt = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit',
    day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  function local(ms) {
    var p = {}; fmt.formatToParts(new Date(ms)).forEach(function (x) { p[x.type] = x.value; });
    return p.year + '-' + p.month + '-' + p.day + ' ' + p.hour + ':' + p.minute;
  }
  function aplicaBt(fig, d) {
    var x = d.y.map(function (_, i) { return local(d.t0 + 3600000 * (d.dt ? d.dt[i] : i)); });
    var ys = [d.p90, d.p10, d.y, d.yhat];
    for (var i = 0; i < 4; i++) { fig.data[i].x = x; fig.data[i].y = ys[i]; }
    fig.layout.xaxis.tickvals = d.ticks[0]; fig.layout.xaxis.ticktext = d.ticks[1];
  }
  if (bt) {
    var idx = JSON.parse(document.getElementById('bt-index').textContent);
    var graf = bt.querySelector('[data-fig]'), mes = document.getElementById('bt-mes');
    var botones = [].slice.call(bt.querySelectorAll('[data-h]')).filter(function (b) { return b.tagName === 'BUTTON'; });
    var txt = function (id, v) { document.getElementById(id).textContent = v; };
    function actualiza() {
      var h = bt.dataset.h, m = idx.meses[+mes.value], st = idx.stats[h], sm = st[m.id] || {cov: '—', mae: '—'};
      botones.forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.h === h ? 'true' : 'false'); });
      txt('bt-mes-txt', m.label); mes.setAttribute('aria-valuetext', m.label);
      txt('bt-cov-h', st.cov_h + '%'); txt('bt-cov-h-l', 'D+' + h);
      txt('bt-cov-m', sm.cov + '%'); txt('bt-cov-m-l', m.label); txt('bt-mae', sm.mae);
      if (!graf) return;
      var p = json('data/backtest/h' + h + '-' + m.id + '.json');
      graf._bt = p;
      p.then(function () { if (graf._bt === p && graf.dataset.listo) pinta(graf); });
    }
    actualiza();
    botones.forEach(function (b) { b.addEventListener('click', function () { bt.dataset.h = b.dataset.h; actualiza(); }); });
    mes.addEventListener('input', actualiza);
  }
  arranca();
})();
"""
