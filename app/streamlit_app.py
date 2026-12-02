"""Pulso PVPC: web pública (Streamlit). Solo lee ficheros de data/outputs/."""

from __future__ import annotations

import base64
import sys
from html import escape
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ahorro
import graficos
from datos import (
    MODELO_PRINCIPAL,
    MODELO_PUBLICADO,
    REFERENCIA,
    avisos,
    cargar_meta_backtest,
    cargar_predicciones,
    cargar_pronostico,
    cargar_resumen,
    cargar_validacion_pvpc,
    cobertura,
    fecha_corta,
    fecha_larga,
    mes_legible,
    modelo_principal,
    num,
    reiniciar_avisos,
)
from estilo import inyectar_css, paleta

AUTOR = "Marco Padilla Gómez"
LINKEDIN = "https://www.linkedin.com/in/marco-padilla-gomez/"

st.set_page_config(
    page_title="Pulso PVPC · pronóstico del precio de la electricidad",
    page_icon="⚡",
    layout="centered",
    initial_sidebar_state="collapsed",
)
inyectar_css()
P = paleta()


def seccion(kicker: str, titulo: str, lead: str | None = None) -> None:
    st.html(f'<div class="p-sec"><p class="p-kicker">{escape(kicker)}</p></div>')
    st.header(titulo, anchor=False)
    if lead:
        st.html(f'<p class="p-lead">{lead}</p>')


def grafico(fig) -> None:
    st.plotly_chart(fig, width="stretch", config=graficos.CONFIG, theme=None)


def svg_pulso(valores: np.ndarray) -> str:
    v = np.asarray(valores, dtype=float)
    v = v[~np.isnan(v)]
    if len(v) < 2:
        return ""
    w, h = 600.0, 56.0
    lo, hi = v.min(), v.max()
    ys = h - 4 - (v - lo) / (hi - lo or 1) * (h - 8)
    xs = np.linspace(0, w, len(v))
    d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys, strict=True))
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" '
        'preserveAspectRatio="none"><style>'
        "path{fill:none;stroke:%s;stroke-width:2;stroke-linejoin:round;stroke-linecap:round;"
        "stroke-dasharray:1;stroke-dashoffset:1;animation:t 1.6s cubic-bezier(.22,.8,.2,1) .2s forwards}"
        "@keyframes t{to{stroke-dashoffset:0}}"
        "@media (prefers-reduced-motion:reduce){path{animation:none;stroke-dashoffset:0}}"
        f'</style><path pathLength="1" d="{d}"/></svg>'
    ) % P.modelos[MODELO_PRINCIPAL]
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return (f'<img class="p-pulso" src="{uri}" alt="" aria-hidden="true" '
            'style="width:100%;height:56px;display:block">')


# --- Datos --------------------------------------------------------------------

reiniciar_avisos()
pron = cargar_pronostico()
resumen = cargar_resumen()
meta_bt = cargar_meta_backtest()
preds = cargar_predicciones()
fc_all = pron.df
pub = fc_all[fc_all["model"] == MODELO_PUBLICADO].sort_values("start_local")
PRINCIPAL_FC = modelo_principal(fc_all["model"].unique())
fc = fc_all[(fc_all["model"] == PRINCIPAL_FC) & (fc_all["horizon"] >= 2)].sort_values("start_local")

# Lo que dicen los propios ficheros (nada de cifras fijas en el texto)
_q = pron.meta.get("quantiles") or [0.1, 0.9]
try:
    NOMINAL = round((float(max(_q)) - float(min(_q))) * 100)
except (TypeError, ValueError):
    NOMINAL = 80
VECES = f"{NOMINAL // 10} de cada 10 veces" if NOMINAL % 10 == 0 else f"el {NOMINAL} % de las veces"
CORTE = str(pron.meta.get("run_time_local") or "14:00")

glob = None
PRINCIPAL_BT = (modelo_principal(resumen["model"].unique()) if resumen is not None
                else MODELO_PRINCIPAL)
if resumen is not None:
    g = resumen[resumen["dimension"] == "global"].set_index("model")
    if PRINCIPAL_BT in g.index and REFERENCIA in g.index:
        glob = g

# --- 1. Hero ------------------------------------------------------------------

try:
    run_date = pd.to_datetime(pron.meta.get("run_date") or fc_all["run_date"].max()).date()
except (TypeError, ValueError):
    run_date = fc_all["run_date"].max()
intervalo = meta_bt.get("interval") or {}
ini, fin = intervalo.get("start_date"), intervalo.get("end_date")
try:
    dias_test = (pd.Timestamp(fin) - pd.Timestamp(ini)).days + 1 if ini and fin else None
except (TypeError, ValueError):
    ini = fin = dias_test = None
serie_pulso = pd.concat([pub["yhat"], fc["yhat"]]).to_numpy()

if glob is not None:
    skill = float(glob.loc[PRINCIPAL_BT, "skill"])
    mae_m = float(glob.loc[PRINCIPAL_BT, "mae"])
    mae_r = float(glob.loc[REFERENCIA, "mae"])
    n = int(glob.loc[PRINCIPAL_BT, "n"])
    cifra = f'{num(skill * 100)}<small>%</small>'
    titular = ("menos error que la <em>referencia de persistencia</em>: repetir el último día "
               "de precios publicado, el benchmark más difícil de batir a corto plazo.")  # fmt: skip
    stats = (
        f'<div class="p-stat"><b>{num(mae_m)}</b><span>€/MWh de error medio (D+2…D+7)</span></div>'
        f'<div class="p-stat"><b>{num(mae_r)}</b><span>€/MWh la referencia de persistencia</span></div>'
        f'<div class="p-stat"><b>{num(n, 0)}</b><span>horas pronosticadas en '
        f'{f"{num(dias_test, 0)} días" if dias_test else "el periodo"} de test</span></div>'
    )
else:
    cifra, titular, stats = "—", "Backtest aún no disponible.", ""

st.html(f"""
<section class="p-hero">
  <div class="p-marca"><span class="dot"></span>Pulso PVPC</div>
  <div class="p-cifra">{cifra}</div>
  <p class="p-titular">{titular}</p>
  <p class="p-lead">Pronóstico del precio mayorista de la luz en España (OMIE) de 2 a 7 días vista,
  con las horas más baratas de cada día, validado con un backtest de un año sin información
  futura.</p>
  {svg_pulso(serie_pulso)}
  <div class="p-stats">{stats}</div>
  <p class="p-meta">Actualizado {fecha_larga(run_date)} · corte {escape(CORTE)} (hora peninsular)</p>
  <p class="p-meta">Versión 2 · incorpora la previsión de viento, radiación solar y temperatura
  (ECMWF vía Open-Meteo) tal como estaba disponible el día del pronóstico. El último día (D+7)
  queda casi sin meteorología, porque esa previsión aún no existe a esa hora.</p>
</section>
""")

if pron.es_ejemplo:
    motivo = pron.avisos[0] if pron.avisos else "No hay pronóstico real"
    st.html(
        f'<div class="p-aviso"><b>Datos de ejemplo.</b> {motivo}, así que las secciones de '
        "pronóstico muestran una curva sintética con el mismo formato. Las métricas de acierto "
        "salen de los ficheros de backtest.</div>"
    )

for msg in avisos():
    st.html(f'<div class="p-aviso">{escape(msg)}</div>')

# --- 2. Próximos días ----------------------------------------------------------

_d1 = pron.meta.get("omie_d1_published")
d1_publicado = (not pub.empty) if _d1 is None else (bool(_d1) and not pub.empty)
manana = fecha_corta(run_date + pd.Timedelta(days=1))
if not d1_publicado:
    titulo_2 = "Pronóstico a 2–7 días, con su incertidumbre."
    lead_2 = (f"Pronóstico del precio para los próximos días, con la franja donde debería caer "
              f"{VECES}. A las {escape(CORTE)} del {fecha_corta(run_date)} OMIE aún no había "
              f"publicado completo el precio de mañana ({manana}), así que hoy no se muestra.")  # fmt: skip
else:
    titulo_2 = "Precio publicado de mañana y pronóstico a 2–7 días."
    lead_2 = (f"La línea oscura es el precio de mañana ({manana}), ya publicado por OMIE. La azul "
              f"es el pronóstico para los días siguientes, con la franja donde debería caer el "
              f"precio {VECES}.")  # fmt: skip
seccion("01 · Próximos días", titulo_2, lead_2)
if not pub.empty or not fc.empty:
    grafico(graficos.proximos_dias(pub, fc, P, NOMINAL))


def fila_dia(d, df: pd.DataFrame, etiqueta: str, estimado: bool) -> str:
    df = df.dropna(subset=["yhat"])
    if df.empty:
        return ""
    baratas = df.nsmallest(3, "yhat").sort_values("start_local")
    clase = "p-chip est" if estimado else "p-chip"
    chips = "".join(f'<span class="{clase}">{t.hour:02d}h</span>' for t in baratas["start_local"])
    sub = "€/MWh media"
    if estimado and baratas[["yhat_p10", "yhat_p90"]].notna().all(axis=None):
        sub = (f"media · esas horas {num(baratas['yhat_p10'].mean(), 0)}–"
               f"{num(baratas['yhat_p90'].mean(), 0)}")  # fmt: skip
    return (f'<li class="p-dia"><div class="d">{fecha_corta(d)}<i>{etiqueta}</i></div>'
            f'<div class="p-chips">{chips}</div>'
            f'<div class="m">{num(df["yhat"].mean(), 0)}<span>{sub}</span></div></li>')  # fmt: skip


filas = []
for d, df in pub.groupby("target_date"):
    filas.append(fila_dia(d, df, "publicado", estimado=False))
for d, df in fc.groupby("target_date"):
    filas.append(fila_dia(d, df, f"estimado D+{int(df['horizon'].iloc[0])}", estimado=True))
ancho = (fc["yhat_p90"] - fc["yhat_p10"]).median() if not fc.empty else float("nan")
nota_rank = (
    f'<p class="p-nota">En los días pronosticados (borde discontinuo) el orden es una estimación: '
    f"la franja del {NOMINAL} % mide de mediana {num(ancho, 0)} €/MWh de ancho, así que horas con "
    "precios parecidos pueden cambiar de puesto. A la derecha, la media del día y la franja media "
    "de esas 3 horas.</p>"
    if pd.notna(ancho) else ""
)  # fmt: skip
if any(filas):
    st.html(f'<p class="p-kicker" style="margin-top:0.8rem">Las 3 horas más baratas de cada día</p>'
            f'<ul class="p-dias">{"".join(filas)}</ul>{nota_rank}')  # fmt: skip

# --- 2b. Calculadora de ahorro -----------------------------------------------------

seccion(
    "02 · Calculadora de ahorro",
    "Cuándo poner un consumo grande y cuánto se ahorra.",
    "Elige un aparato (o tu propio consumo), cuántas horas seguidas necesita y el día. La "
    "calculadora busca el bloque de horas más barato y lo compara con el precio medio del día "
    "y con el peor bloque.",
)
base_calc = pd.concat([pub, fc], ignore_index=True)
horizonte_dia = base_calc.groupby("target_date")["horizon"].min().to_dict()
dias_calc = sorted(horizonte_dia)

if dias_calc:
    preset = st.selectbox("Consumo", options=list(ahorro.PRESETS), index=0, key="calc_preset")
    kwh_def, horas_def = ahorro.PRESETS.get(preset) or ahorro.PERSONALIZADO_DEFECTO
    col_kwh, col_h = st.columns(2)
    # La clave depende del aparato: al cambiarlo, vuelven sus valores por defecto.
    kwh = col_kwh.number_input("Energía (kWh)", min_value=0.1, max_value=200.0,
                               value=float(kwh_def), step=0.1, key=f"calc_kwh_{preset}")
    horas = int(col_h.number_input("Horas seguidas", min_value=1, max_value=12,
                                   value=int(horas_def), step=1, key=f"calc_h_{preset}"))
    TODOS = "todos"
    dia_sel = st.segmented_control(
        "Día", options=[TODOS, *dias_calc], default=TODOS, key="calc_dia",
        format_func=lambda d: "Todos" if d == TODOS else fecha_corta(d),
    )  # fmt: skip
    dia_sel = dia_sel or TODOS
    resultados = ahorro.calcular(base_calc, kwh, horas, None if dia_sel == TODOS else [dia_sel])

    if any(not r.pvpc for r in resultados):
        st.html(
            '<div class="p-aviso"><b>Sin PVPC estimado.</b> En los días marcados como '
            "«mayorista» los bloques se ordenan por el precio de OMIE, sin peajes, cargos ni "
            "impuestos. Los peajes del PVPC cambian según el periodo (punta, llano y valle), así "
            "que para el consumidor el bloque más barato puede ser otro, y el coste real en la "
            "factura será mayor.</div>"
        )

    def eur(x: float) -> str:
        return f"{num(x, 2)} €"

    def franja(r: ahorro.Resultado) -> str:
        if pd.isna(r.coste_mejor_p10) or pd.isna(r.coste_mejor_p90):
            return ""
        return f"entre {num(r.coste_mejor_p10, 2)} y {num(r.coste_mejor_p90, 2)} €"

    def etiqueta_dia(r: ahorro.Resultado) -> str:
        h = int(horizonte_dia.get(r.dia, 0))
        if h <= 1:  # D+1: el mayorista está publicado; el PVPC sigue siendo una estimación
            return "mayorista publicado · PVPC estimado" if r.pvpc else "mayorista publicado"
        return f"estimado D+{h}" if r.pvpc else f"estimado D+{h} · mayorista"

    if not resultados:
        st.html(f'<p class="p-nota">No hay precios suficientes para un bloque de {horas} h '
                "en ese día.</p>")  # fmt: skip
    elif dia_sel != TODOS:
        r = resultados[0]
        rango = franja(r)
        st.html(
            '<div class="p-stats">'
            f'<div class="p-stat"><b>{ahorro.rango_horas(r)}</b><span>mejor bloque, '
            f"{fecha_corta(r.dia)} ({etiqueta_dia(r)})</span></div>"
            f'<div class="p-stat"><b>{eur(r.coste_mejor)}</b><span>coste en ese bloque'
            f"{f' · {rango}' if rango else ''}</span></div>"
            f'<div class="p-stat"><b>{eur(r.ahorro_vs_medio)}</b><span>menos que al precio '
            f"medio del día ({eur(r.coste_medio)}) · {eur(r.ahorro_vs_peor)} menos que el peor "
            f"bloque ({eur(r.coste_peor)})</span></div>"
            "</div>"
        )
    else:
        filas_calc = []
        for r in resultados:
            clase = "p-chip est" if horizonte_dia.get(r.dia, 0) >= 2 else "p-chip"
            filas_calc.append(
                f'<li class="p-dia"><div class="d">{fecha_corta(r.dia)}<i>{etiqueta_dia(r)}</i>'
                f'</div><div class="p-chips"><span class="{clase}">{ahorro.rango_horas(r)}'
                f'</span></div><div class="m">{eur(r.coste_mejor)}'
                f"<span>&minus;{num(r.ahorro_vs_medio, 2)} vs media · "
                f"&minus;{num(r.ahorro_vs_peor, 2)} vs peor</span>"
                + (f"<span>franja {num(r.coste_mejor_p10, 2)}&ndash;"
                   f"{num(r.coste_mejor_p90, 2)} €</span>" if franja(r) else "")
                + "</div></li>"
            )  # fmt: skip
        st.html(f'<ul class="p-dias">{"".join(filas_calc)}</ul>')

    val_pvpc = cargar_validacion_pvpc()
    mae2, mae7 = ahorro.mae_horizonte(val_pvpc, 2), ahorro.mae_horizonte(val_pvpc, 7)
    if pd.notna(mae2):
        extra = f" y {num(mae7, 0)} €/MWh a 7 días" if pd.notna(mae7) else ""
        periodo_val = ""
        try:
            v_ini = pd.Timestamp(val_pvpc["test_start"]).date()
            v_fin = pd.Timestamp(val_pvpc["test_end"]).date()
            periodo_val = f" (validación del {fecha_larga(v_ini)} al {fecha_larga(v_fin)})"
        except (KeyError, TypeError, ValueError):
            pass
        precision_pvpc = (
            f"Precisión: la estimación del PVPC se equivoca de media {num(mae2, 0)} €/MWh a 2 días "
            f"vista ({num(mae2 / 10, 1)} céntimos por kWh){extra}{periodo_val}."
        )
    else:
        precision_pvpc = "Aún no hay una validación publicada de la estimación del PVPC."
    impuestos = (
        "Coste = kWh &times; precio medio del bloque (€/MWh) / 1000, con impuesto eléctrico "
        "(5,11 %) e IVA (21 %). Es solo el término de energía: no incluye potencia ni "
        "alquiler del contador."
        if any(r.pvpc for r in resultados)
        else "Coste = kWh &times; precio medio del bloque (€/MWh) / 1000, sin impuestos."
    )
    st.html(
        f'<p class="p-nota">{impuestos} El consumo se reparte por igual entre las horas del '
        "bloque. El bloque se busca dentro del día elegido, de 00:00 a 24:00, sin pasar a la "
        "madrugada siguiente; los días de cambio de hora cuentan sus 23 o 25 horas reales. La "
        "franja sale de los percentiles 10 y 90 de cada hora y es orientativa. "
        f"{precision_pvpc}</p>"
    )

# --- 3. Mapa de calor -------------------------------------------------------------

seccion(
    "03 · Mapa de la semana",
    "Horas baratas y caras de la semana.",
    "Cada casilla es una hora. El color compara con el resto de la semana: un tercio de las "
    "horas es barato, otro medio y otro caro. El punto marca las 3 horas más baratas de cada día.",
)
st.html(
    f'<div class="p-leyenda"><span><i style="background:{P.barato}"></i>Barato</span>'
    f'<span><i style="background:{P.medio}"></i>Medio</span>'
    f'<span><i style="background:{P.caro}"></i>Caro</span>'
    f'<span><i style="background:{P.marca};border-radius:50%;width:.55rem;height:.55rem"></i>'
    "3 más baratas del día</span></div>"
)
serie_semana = pd.concat([
    pub[["start_utc", "start_local", "yhat"]].assign(fuente="publicado"),
    fc[["start_utc", "start_local", "yhat"]].assign(fuente="pronóstico"),
])  # fmt: skip
if serie_semana["yhat"].isna().any():
    st.html('<p class="p-nota">Las casillas grises son horas sin precio: no cuentan como caras '
            "ni entran en el reparto de tercios.</p>")  # fmt: skip
if serie_semana["yhat"].notna().any():
    grafico(graficos.mapa_calor(serie_semana, P))

# --- 4. Cuánto acierta -------------------------------------------------------------

seccion(
    "04 · Precisión",
    "Comparación con dos referencias y un modelo académico.",
)
st.html("""
<div class="p-rivales">
  <div class="p-rival"><b>Referencia semanal</b>Repite el mismo día de la semana anterior.
    <br><code>lag-7</code></div>
  <div class="p-rival"><b>Referencia de persistencia</b>Repite el último día de precios ya
    publicado.<br><code>persistencia</code></div>
</div>
<p class="p-lead">Un modelo solo aporta valor si mejora a estas referencias. Se compara además con
un <b>LASSO autorregresivo (inspirado en LEAR)</b>, referencia académica del sector, y con el
<b>LightGBM de Pulso</b>, entrenado por horizonte, en sus dos versiones: con previsión
meteorológica (v2, la actual) y sin ella (v1). Cuanto más baja la línea, menor error.</p>
""")
if resumen is not None:
    grafico(graficos.mae_por_horizonte(resumen, P))
    hz = resumen[(resumen["dimension"] == "horizon") & (resumen["model"] == PRINCIPAL_BT)].copy()
    hz["h"] = hz["value"].astype(int)
    celdas = "".join(
        f'<div><b>{"+" if r.skill > 0 else ""}{num(r.skill * 100, 0)}%</b><span>D+{r.h}</span></div>'
        for r in hz.sort_values("h").itertuples()
    )
    st.html(
        '<p class="p-kicker" style="margin-top:0.6rem">Mejora sobre la referencia de persistencia '
        f"(skill)</p><div class='p-skill'>{celdas}</div>"
        '<p class="p-nota">Skill = 1 − error de Pulso / error de la referencia de persistencia. 0 % equivale a empatar. '
        "Error medido como MAE horario en €/MWh.</p>"
    )
else:
    st.info("Aún no hay resultados de backtest (`data/outputs/backtest_summary.csv`).")

# --- 5. Pronóstico vs real ------------------------------------------------------------


seccion(
    "05 · Pronóstico frente a realidad",
    "Backtest de un año, hora a hora.",
    f"Cada día de test, el modelo solo vio lo publicado antes de las {escape(CORTE)} y predijo "
    "los días siguientes. Elige con cuántos días de antelación y qué mes ver.",
)


def texto_cobertura() -> str:
    """Nota sobre la franja calculada con backtest_summary.csv, no escrita a mano."""
    if resumen is None:
        return ""
    r = resumen[resumen["model"] == PRINCIPAL_BT]
    cov_hz = pd.to_numeric(r.loc[r["dimension"] == "horizon", "coverage_p10_p90"], errors="coerce")
    cov_hz = cov_hz.dropna()
    if cov_hz.empty:
        return ""
    lo, hi = cov_hz.min() * 100, cov_hz.max() * 100
    rango = f"un {num(lo)} %" if abs(hi - lo) < 0.05 else f"entre un {num(lo)} % y un {num(hi)} %"
    texto = f"La franja aspira al {NOMINAL} %. En el periodo de test cubre {rango} según la antelación"
    meses = r[r["dimension"] == "month"].copy()
    meses["n"] = pd.to_numeric(meses["n"], errors="coerce")
    meses["cov"] = pd.to_numeric(meses["coverage_p10_p90"], errors="coerce")
    meses = meses[(meses["n"] >= 24 * 20) & meses["cov"].notna()]
    if hi < NOMINAL - 1:
        texto += ": el precio se movió más de lo que el modelo esperaba"
        if not meses.empty:
            peor = meses.loc[meses["cov"].idxmin()]
            texto += (f", y en {mes_legible(str(peor['value']))} se quedó en un "
                      f"{num(peor['cov'] * 100, 0)} %")  # fmt: skip
        texto += ". Se documenta como limitación conocida; recalibrar la banda es el siguiente paso."
    elif lo > NOMINAL + 1:
        texto += ": es algo más ancha de lo necesario (conservadora)."
    else:
        texto += ": está bien calibrada."
    return f'<p class="p-nota">{texto}</p>'


nota_cobertura = texto_cobertura()
if preds is not None and not preds.empty:
    horizontes = sorted(preds["horizon"].unique())
    h_sel = st.segmented_control(
        "Antelación", options=horizontes, default=horizontes[0],
        format_func=lambda h: f"D+{h}", key="h_sel",
    )  # fmt: skip
    h_sel = h_sel or horizontes[0]
    meses = sorted(preds["mes"].unique())
    meses_completos = [m for m in meses if (preds["mes"] == m).sum() >= 24 * 20 * len(horizontes)]
    meses_sel = meses_completos or meses
    mes = st.select_slider("Mes", options=meses_sel, value=meses_sel[-1], format_func=mes_legible)
    sub = preds[(preds["horizon"] == h_sel) & (preds["mes"] == mes)]
    grafico(graficos.pronostico_vs_real(sub, P))

    todo_h = preds[preds["horizon"] == h_sel]
    cov_h, cov_mes = cobertura(todo_h), cobertura(sub)
    mae_mes = (sub["y"] - sub["yhat"]).abs().mean()
    st.html(
        f'<div class="p-stats">'
        f'<div class="p-stat"><b>{num(cov_h * 100, 0)}%</b><span>dentro de la franja, D+{h_sel} '
        f"todo el año</span></div>"
        f'<div class="p-stat"><b>{num(cov_mes * 100, 0)}%</b><span>dentro de la franja en '
        f"{mes_legible(mes)}</span></div>"
        f'<div class="p-stat"><b>{num(mae_mes)}</b><span>€/MWh de error medio ese mes</span></div>'
        f"</div>"
        + nota_cobertura
    )
else:
    st.info("Aún no hay predicciones de backtest (`data/outputs/backtest_predictions.parquet`).")

# --- 6. Metodología y límites -----------------------------------------------------------

periodo = (f"del {fecha_larga(pd.Timestamp(ini).date())} al {fecha_larga(pd.Timestamp(fin).date())}"
           if ini and fin else "durante un año completo")  # fmt: skip
seccion("06 · Metodología y límites", "Método, alcance y limitaciones.")
st.html(f"""
<ul class="p-lista">
  <li><b>Backtest walk-forward «as-of»</b> {periodo}: cada día se reconstruye solo con los datos
  que estaban publicados a las {escape(CORTE)}, se reentrena cada 28 días y los hiperparámetros se
  fijaron antes del año de test, sin mirarlo.</li>
  <li><b>Qué predice:</b> el precio horario del mercado diario español (OMIE, €/MWh) de D+2 a D+7.
  D+1 no se predice: se muestra el precio publicado por OMIE cuando ya está completo a la hora
  del corte.</li>
  <li><b>Meteorología sin trampa.</b> Viento, sol y temperatura entran como la previsión que
  existía al corte (corridas anteriores de ECMWF), nunca como lo que pasó después. A D+7 esa
  previsión aún no está publicada, así que ese día depende casi solo del histórico de precios.</li>
  <li><b>No es una factura ni una recomendación.</b> El PVPC añade peajes, cargos, impuestos y una parte
  ligada a futuros. Las gráficas muestran el precio mayorista; la calculadora usa un PVPC estimado a
  partir de él y solo el término de energía (sin potencia, alquiler de contador ni bono social).
  100 €/MWh = 0,10 €/kWh.</li>
</ul>
<p class="p-kicker" style="margin-top:1.2rem">Fuentes</p>
<ul class="p-lista">
  <li>Precios del mercado diario: <a href="https://www.omie.es" target="_blank" rel="noopener">OMIE</a>
  (Operador del Mercado Ibérico de Energía).</li>
  <li>Previsión meteorológica: <a href="https://open-meteo.com" target="_blank"
  rel="noopener">Open-Meteo</a> (modelo ECMWF IFS, archivo de corridas anteriores).</li>
  <li>Demanda y PVPC: <a href="https://www.ree.es/es/datos/apidatos" target="_blank" rel="noopener">REData,
  Red Eléctrica de España</a>.</li>
  <li>Los datos pertenecen a sus titulares y se usan según sus condiciones de uso;
  este proyecto no está afiliado a ninguno de ellos.</li>
</ul>
<p class="p-firma">Hecho por {escape(AUTOR)} · <a href="{escape(LINKEDIN)}" target="_blank"
rel="noopener">LinkedIn</a> · Python, LightGBM, Streamlit</p>
""")
