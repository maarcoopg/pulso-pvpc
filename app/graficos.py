"""Figuras Plotly con una sola gramática visual: trazos finos, rejilla discreta,
etiquetas directas selectivas y sin zoom por arrastre (en móvil atrapa el scroll)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from datos import MESES, MODELO_PRINCIPAL, MODELOS, ORDEN_MODELOS, TZ, fecha_corta, num
from estilo import Paleta

CONFIG = {"displayModeBar": False, "scrollZoom": False, "responsive": True}
FUENTE = "IBM Plex Sans, sans-serif"
MONO = "IBM Plex Mono, monospace"


def _base(fig: go.Figure, p: Paleta, alto: int, margen_der: int = 8) -> go.Figure:
    fig.update_layout(
        height=alto,
        margin=dict(l=46, r=margen_der, t=10, b=30),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FUENTE, size=12, color=p.tinta_2),
        hoverlabel=dict(font=dict(family=MONO, size=12), bgcolor=p.fondo, bordercolor=p.rejilla),
        showlegend=False,
        dragmode=False,
        separators=",.",
    )
    fig.update_xaxes(
        showgrid=False, zeroline=False, fixedrange=True, linecolor=p.rejilla,
        tickfont=dict(family=MONO, size=11, color=p.tenue), ticks="",
    )  # fmt: skip
    fig.update_yaxes(
        gridcolor=p.rejilla, zeroline=False, fixedrange=True, ticks="",
        tickfont=dict(family=MONO, size=11, color=p.tenue), title_font=dict(size=11, color=p.tenue),
    )  # fmt: skip
    return fig


def _etiquetas_hora(ts: pd.Series) -> list[str]:
    return [f"{fecha_corta(t)} · {t.hour:02d}:00" for t in ts]


def _banda(fig, x, lo, hi, color, nombre="Banda P10–P90"):
    fig.add_trace(go.Scatter(x=x, y=hi, mode="lines", line=dict(width=0), hoverinfo="skip",
                             showlegend=False))  # fmt: skip
    fig.add_trace(go.Scatter(x=x, y=lo, mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor=color, name=nombre, hoverinfo="skip"))  # fmt: skip


# --- 2. Próximos días ---------------------------------------------------------


def proximos_dias(pub: pd.DataFrame, fc: pd.DataFrame, p: Paleta, nominal: int = 80) -> go.Figure:
    fig = go.Figure()
    if not fc.empty and fc["yhat_p10"].notna().any():
        _banda(fig, fc["start_local"], fc["yhat_p10"], fc["yhat_p90"], p.banda)
    if not pub.empty:
        fig.add_trace(go.Scatter(
            x=pub["start_local"], y=pub["yhat"], mode="lines", name="Publicado (OMIE)",
            line=dict(color=p.real, width=2, shape="hv"),
            text=_etiquetas_hora(pub["start_local"]),
            hovertemplate="%{text}<br><b>%{y:.1f} €/MWh</b> publicado<extra></extra>",
        ))  # fmt: skip
    if not fc.empty:
        fig.add_trace(go.Scatter(
            x=fc["start_local"], y=fc["yhat"], mode="lines", name="Pronóstico (P50)",
            line=dict(color=p.modelos[MODELO_PRINCIPAL], width=2, shape="hv"),
            customdata=np.stack([fc["yhat_p10"], fc["yhat_p90"]], axis=-1),
            text=_etiquetas_hora(fc["start_local"]),
            hovertemplate="%{text}<br><b>%{y:.1f} €/MWh</b> previsto"
                          f"<br>{nominal} %: %{{customdata[0]:.0f}}–%{{customdata[1]:.0f}}<extra></extra>",
        ))  # fmt: skip
    if not pub.empty and not fc.empty:
        frontera = fc["start_local"].min()
        fig.add_vline(x=frontera, line=dict(color=p.tenue, width=1, dash="dot"))
        fig.add_annotation(x=frontera, y=1, yref="paper", text="pronóstico →", showarrow=False,
                           xanchor="left", yanchor="top", xshift=4,
                           font=dict(family=MONO, size=10, color=p.tenue))  # fmt: skip
        fig.add_annotation(x=frontera, y=1, yref="paper", text="← mañana", showarrow=False,
                           xanchor="right", yanchor="top", xshift=-4,
                           font=dict(family=MONO, size=10, color=p.tenue))  # fmt: skip
    fig = _base(fig, p, 290)
    todo = pd.concat([pub["start_local"], fc["start_local"]])
    dias = sorted(todo.dt.date.unique())
    fig.update_xaxes(
        tickvals=[pd.Timestamp(d).tz_localize(todo.dt.tz) + pd.Timedelta(hours=12) for d in dias],
        ticktext=[fecha_corta(d).rsplit(" ", 1)[0] for d in dias],
    )
    fig.update_yaxes(title_text="€/MWh", rangemode="tozero", title_standoff=6)
    return fig


# --- 3. Mapa de calor ---------------------------------------------------------

ETIQUETAS_NIVEL = ("Barato", "Medio", "Caro")
SIN_DATO = "rgba(128,128,128,0.22)"


def filas_horarias(serie: pd.DataFrame) -> pd.DataFrame:
    """Una fila por hora real (por instante UTC), con su día local y su fila en el mapa.

    El día va de medianoche local a la siguiente medianoche local: 23, 24 o 25 horas.
    Las filas del mapa son horas de reloj; la 02h repetida del día de 25 h tiene su
    propia fila («02h·2») y en los demás días queda vacía. La 02h que no existe el día
    de 23 h queda vacía. Nada se promedia ni se inventa.
    """
    df = serie.copy()
    utc = df["start_utc"] if "start_utc" in df else df["start_local"]
    df["start_utc"] = pd.to_datetime(utc, utc=True)
    df = df.drop_duplicates("start_utc").sort_values("start_utc")
    df["start_local"] = df["start_utc"].dt.tz_convert(TZ)
    df["dia"] = df["start_local"].dt.date
    df["hora"] = df["start_local"].dt.hour
    df["vez"] = df.groupby(["dia", "hora"]).cumcount()  # 1 = segunda 02h (cambio de octubre)
    df["repetida"] = df.groupby(["dia", "hora"])["hora"].transform("size") > 1
    return df.reset_index(drop=True)


def mapa_calor(serie: pd.DataFrame, p: Paleta) -> go.Figure:
    """serie: columnas start_utc (o start_local con zona), yhat, fuente."""
    df = filas_horarias(serie)
    validos = df["yhat"].dropna()
    t1, t2 = np.quantile(validos, [1 / 3, 2 / 3]) if len(validos) else (np.nan, np.nan)
    df["nivel"] = np.where(
        df["yhat"].isna(), np.nan, np.select([df["yhat"] <= t1, df["yhat"] <= t2], [0, 1], 2)
    )
    claves = sorted({(int(h), int(v)) for h, v in zip(df["hora"], df["vez"], strict=True)})
    fila = {k: i for i, k in enumerate(claves)}
    dias = sorted(df["dia"].unique())
    col = {d: j for j, d in enumerate(dias)}
    etiquetas = [fecha_corta(d).rsplit(" ", 1)[0] for d in dias]
    z = np.full((len(claves), len(dias)), np.nan)
    z_gris = np.full_like(z, np.nan)
    txt = np.full(z.shape, "", dtype=object)
    for r in df.itertuples():
        i, j = fila[(r.hora, r.vez)], col[r.dia]
        reloj = f"{r.hora:02d}:00" + (f" {r.start_local.strftime('%Z')}" if r.repetida else "")
        cab = f"{fecha_corta(r.dia)} · {reloj}"
        if np.isnan(r.nivel):
            z_gris[i, j] = 0
            txt[i, j] = f"{cab}<br>sin dato · {r.fuente}"
        else:
            z[i, j] = r.nivel
            txt[i, j] = (f"{cab}<br><b>{num(r.yhat)} €/MWh</b>"
                         f"<br>{ETIQUETAS_NIVEL[int(r.nivel)]} · {r.fuente}")  # fmt: skip
    escala = [[0, p.barato], [1 / 3, p.barato], [1 / 3, p.medio], [2 / 3, p.medio],
              [2 / 3, p.caro], [1, p.caro]]  # fmt: skip
    ys = list(range(len(claves)))
    fig = go.Figure()
    if not np.all(np.isnan(z_gris)):  # horas sin precio: gris neutro, nunca "caro"
        fig.add_trace(go.Heatmap(
            z=z_gris, x=etiquetas, y=ys, zmin=0, zmax=1, showscale=False, xgap=2, ygap=2,
            colorscale=[[0, SIN_DATO], [1, SIN_DATO]], text=txt,
            hovertemplate="%{text}<extra></extra>",
        ))  # fmt: skip
    fig.add_trace(go.Heatmap(
        z=z, x=etiquetas, y=ys, zmin=0, zmax=2, colorscale=escala, showscale=False,
        xgap=2, ygap=2, text=txt, hovertemplate="%{text}<extra></extra>",
    ))  # fmt: skip
    # Las 3 horas más baratas de cada día (solo con precio): un punto, no depende del color
    baratas = df.dropna(subset=["yhat"]).sort_values("yhat").groupby("dia").head(3)
    fig.add_trace(go.Scatter(
        x=[etiquetas[col[d]] for d in baratas["dia"]],
        y=[fila[(int(h), int(v))] for h, v in zip(baratas["hora"], baratas["vez"], strict=True)],
        mode="markers", marker=dict(symbol="circle", size=7, color=p.marca, line=dict(width=0)),
        hoverinfo="skip", name="3 horas más baratas",
    ))  # fmt: skip
    fig = _base(fig, p, 520 + 20 * (len(claves) - 24))
    marcas = [(i, h, v) for i, (h, v) in enumerate(claves) if v > 0 or h in (0, 4, 8, 12, 16, 20, 23)]
    fig.update_yaxes(
        autorange="reversed", showgrid=False, tickvals=[i for i, _, _ in marcas],
        ticktext=[f"{h:02d}h" + ("·2" if v else "") for _, h, v in marcas],
    )  # fmt: skip
    fig.update_xaxes(side="top", tickfont=dict(size=11))
    fig.update_layout(margin=dict(l=40, r=4, t=26, b=4))
    return fig


# --- 4. Cuánto acierta --------------------------------------------------------


def mae_por_horizonte(res: pd.DataFrame, p: Paleta) -> go.Figure:
    h = res[res["dimension"] == "horizon"].copy()
    h["horizon"] = h["value"].astype(int)
    estilos = {
        "lgbm_meteo": dict(width=3, dash="solid"),
        "lgbm_direct": dict(width=2, dash="solid"),
        "lasso_ar": dict(width=2, dash="solid"),
        "persistence_last_day": dict(width=2, dash="dash"),
        "lag7_weekly": dict(width=2, dash="dot"),
    }
    fig = go.Figure()
    for m in ORDEN_MODELOS:
        d = h[h["model"] == m].sort_values("horizon")
        if d.empty:
            continue
        corto, tecnico = MODELOS[m]
        fig.add_trace(go.Scatter(
            x=d["horizon"], y=d["mae"], mode="lines+markers", name=corto,
            line=dict(color=p.modelos[m], **estilos[m]),
            marker=dict(size=8 if m == MODELO_PRINCIPAL else 7, color=p.modelos[m],
                        line=dict(width=2, color=p.fondo)),
            hovertemplate=f"<b>{corto}</b> ({tecnico})<br>D+%{{x}} · MAE %{{y:.1f}} €/MWh<extra></extra>",
        ))  # fmt: skip
        # Etiqueta directa al final de cada línea (identidad sin depender del color)
        fin = d.iloc[-1]
        fig.add_annotation(x=fin["horizon"], y=fin["mae"], text=corto, showarrow=False,
                           xanchor="left", xshift=9, font=dict(size=11, color=p.tinta_2))  # fmt: skip
    # Cruce de las dos referencias
    pers = h[h["model"] == "persistence_last_day"].set_index("horizon")["mae"]
    lag7 = h[h["model"] == "lag7_weekly"].set_index("horizon")["mae"]
    comunes = pers.index.intersection(lag7.index)
    cruce = next((k for k in sorted(comunes) if lag7[k] < pers[k]), None)
    if cruce is not None:
        fig.add_vrect(x0=cruce - 0.5, x1=max(comunes) + 0.3, fillcolor=p.rejilla, line_width=0, layer="below")
        fig.add_annotation(x=cruce - 0.45, y=0.02, yref="paper", xanchor="left", yanchor="bottom",
                           text="la referencia semanal<br>supera a la persistencia", showarrow=False, align="left",
                           font=dict(family=MONO, size=10, color=p.tenue))  # fmt: skip
    fig = _base(fig, p, 330, margen_der=118)
    fig.update_xaxes(tickvals=list(range(2, 8)), ticktext=[f"D+{k}" for k in range(2, 8)],
                     range=[1.7, 7.25])  # fmt: skip
    fig.update_yaxes(title_text="Error medio (MAE, €/MWh)")
    return fig


# --- 5. Pronóstico vs real -----------------------------------------------------


def pronostico_vs_real(df: pd.DataFrame, p: Paleta) -> go.Figure:
    fig = go.Figure()
    if df["yhat_p10"].notna().any():
        _banda(fig, df["start_local"], df["yhat_p10"], df["yhat_p90"], p.banda)
    fig.add_trace(go.Scatter(
        x=df["start_local"], y=df["y"], mode="lines", name="Real",
        line=dict(color=p.real, width=1.4),
        text=_etiquetas_hora(df["start_local"]),
        hovertemplate="%{text}<br>real <b>%{y:.1f}</b><extra></extra>",
    ))  # fmt: skip
    fig.add_trace(go.Scatter(
        x=df["start_local"], y=df["yhat"], mode="lines", name="Pronóstico",
        line=dict(color=p.modelos[MODELO_PRINCIPAL], width=1.6),
        hovertemplate="previsto <b>%{y:.1f}</b><extra></extra>",
    ))  # fmt: skip
    fig = _base(fig, p, 320)
    fig.update_layout(hovermode="x unified")
    lunes = df.loc[(df["start_local"].dt.weekday == 0) & (df["start_local"].dt.hour == 0), "start_local"]
    fig.update_xaxes(tickvals=list(lunes), ticktext=[f"{t.day} {MESES[t.month - 1]}" for t in lunes])
    fig.update_yaxes(title_text="€/MWh")
    return fig
