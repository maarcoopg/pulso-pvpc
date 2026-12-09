"""Figuras Plotly de la web estática (misma gramática visual que app/graficos.py).

Se construyen con la paleta oscura y se exportan a JSON. El navegador las pinta con
Plotly.js y, si el sistema pide tema claro, cambia cada color oscuro por su pareja clara
(`mapa_tema`). Los ejes de tiempo van en hora local peninsular sin zona ("2026-12-03 14:00"):
Plotly.js no interpreta desfases horarios.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from pulso.site.datos import (
    MESES,
    MODELO_PRINCIPAL,
    MODELOS,
    ORDEN_MODELOS,
    TZ,
    fecha_corta,
    num,
)

CONFIG = {"displayModeBar": False, "scrollZoom": False, "responsive": True}
FUENTE = "IBM Plex Sans, sans-serif"
MONO = "IBM Plex Mono, monospace"
RAYA = chr(0x2013)  # raya entre cifras


@dataclass(frozen=True)
class Paleta:
    fondo: str
    tinta: str
    tinta_2: str
    tenue: str
    rejilla: str
    real: str
    principal: str
    v1: str
    persistencia: str
    lasso: str
    semanal: str
    banda: str
    barato: str
    medio: str
    caro: str
    marca: str
    sin_dato: str

    @property
    def modelos(self) -> dict[str, str]:
        return {
            "lgbm_meteo": self.principal, "lgbm_direct": self.v1,
            "persistence_last_day": self.persistencia, "lasso_ar": self.lasso,
            "lag7_weekly": self.semanal,
        }  # fmt: skip


# Mismos valores que app/estilo.py (CLARO / OSCURO)
OSCURO = Paleta(
    fondo="#111317", tinta="#ebe8e1", tinta_2="#b9b6ae", tenue="#8c8a85",
    rejilla="rgba(235,232,225,0.09)", real="#ebe8e1", principal="#3987e5", v1="#7d8ea3",
    persistencia="#d95926", lasso="#199e70", semanal="#9085e9",
    banda="rgba(57,135,229,0.24)", barato="#2f7d43", medio="#c98a12", caro="#e0625e",
    marca="#ebe8e1", sin_dato="rgba(140,138,133,0.24)",
)  # fmt: skip
CLARO = Paleta(
    fondo="#f6f4ee", tinta="#17191d", tinta_2="#4d4f55", tenue="#7b7d83",
    rejilla="rgba(23,25,29,0.08)", real="#17191d", principal="#2a78d6", v1="#8a9cb2",
    persistencia="#eb6834", lasso="#1baf7a", semanal="#6250d6",
    banda="rgba(42,120,214,0.16)", barato="#9fd8a9", medio="#efb446", caro="#b8312f",
    marca="#17191d", sin_dato="rgba(123,125,131,0.22)",
)  # fmt: skip


def mapa_tema(oscuro: Paleta = OSCURO, claro: Paleta = CLARO) -> dict[str, str]:
    """Color oscuro -> color claro. Falla si un mismo color oscuro tuviera dos parejas."""
    m: dict[str, str] = {}
    for f in fields(Paleta):
        o, c = getattr(oscuro, f.name), getattr(claro, f.name)
        if m.setdefault(o, c) != c:
            raise ValueError(f"Color oscuro {o} ambiguo en el cambio de tema")
    return m


def a_json(fig: go.Figure) -> dict:
    """Figura -> dict serializable (data + layout), sin la plantilla por defecto."""
    d = fig.to_plotly_json()
    lay = dict(d["layout"])
    lay.pop("template", None)
    return {"data": d["data"], "layout": lay}


def local_naive(ts: pd.Series) -> list[str]:
    t = pd.to_datetime(ts, utc=True).dt.tz_convert(TZ)
    return [x.strftime("%Y-%m-%d %H:%M") for x in t]


def _base(fig: go.Figure, p: Paleta, alto: int, margen_der: int = 8) -> go.Figure:
    fig.update_layout(
        height=alto,
        margin=dict(l=46, r=margen_der, t=10, b=30),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FUENTE, size=12, color=p.tinta_2),
        hoverlabel=dict(font=dict(family=MONO, size=12, color=p.tinta), bgcolor=p.fondo,
                        bordercolor=p.tenue),
        showlegend=False,
        dragmode=False,
        separators=",.",
        template="none",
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
    t = pd.to_datetime(ts, utc=True).dt.tz_convert(TZ)
    return [f"{fecha_corta(x)} · {x.hour:02d}:00" for x in t]


def _banda(fig, x, lo, hi, color, nombre="Banda P10-P90"):
    fig.add_trace(go.Scatter(x=x, y=hi, mode="lines", line=dict(width=0), hoverinfo="skip",
                             showlegend=False))  # fmt: skip
    fig.add_trace(go.Scatter(x=x, y=lo, mode="lines", line=dict(width=0), fill="tonexty",
                             fillcolor=color, name=nombre, hoverinfo="skip"))  # fmt: skip


def _r(s: pd.Series, dec: int = 2) -> list:
    return [None if pd.isna(v) else round(float(v), dec) for v in s]


# --- 01. Próximos días --------------------------------------------------------


def proximos_dias(pub: pd.DataFrame, fc: pd.DataFrame, nominal: int = 80,
                  p: Paleta = OSCURO) -> go.Figure:  # fmt: skip
    fig = go.Figure()
    if not fc.empty and fc["yhat_p10"].notna().any():
        _banda(fig, local_naive(fc["start_utc"]), _r(fc["yhat_p10"]), _r(fc["yhat_p90"]), p.banda)
    if not pub.empty:
        fig.add_trace(go.Scatter(
            x=local_naive(pub["start_utc"]), y=_r(pub["yhat"]), mode="lines",
            name="Publicado (OMIE)", line=dict(color=p.real, width=2, shape="hv"),
            text=_etiquetas_hora(pub["start_utc"]),
            hovertemplate="%{text}<br><b>%{y:.1f} €/MWh</b> publicado<extra></extra>",
        ))  # fmt: skip
    if not fc.empty:
        fig.add_trace(go.Scatter(
            x=local_naive(fc["start_utc"]), y=_r(fc["yhat"]), mode="lines",
            name="Pronóstico (P50)", line=dict(color=p.principal, width=2, shape="hv"),
            customdata=[[a, b] for a, b in zip(_r(fc["yhat_p10"], 0), _r(fc["yhat_p90"], 0),
                                               strict=True)],
            text=_etiquetas_hora(fc["start_utc"]),
            hovertemplate="%{text}<br><b>%{y:.1f} €/MWh</b> previsto"
                          f"<br>{nominal} %: %{{customdata[0]:.0f}}{RAYA}%{{customdata[1]:.0f}}"
                          "<extra></extra>",
        ))  # fmt: skip
    if not pub.empty and not fc.empty:
        frontera = local_naive(pd.Series([fc["start_utc"].min()]))[0]
        fig.add_shape(type="line", x0=frontera, x1=frontera, y0=0, y1=1, yref="paper",
                      line=dict(color=p.tenue, width=1, dash="dot"))  # fmt: skip
        for texto, anc, sh in (("pronóstico →", "left", 4), ("← mañana", "right", -4)):
            fig.add_annotation(x=frontera, y=1, yref="paper", text=texto, showarrow=False,
                               xanchor=anc, yanchor="top", xshift=sh,
                               font=dict(family=MONO, size=10, color=p.tenue))  # fmt: skip
    fig = _base(fig, p, 290)
    todo = pd.concat([pub["start_local"], fc["start_local"]])
    dias = sorted(todo.dt.date.unique())
    fig.update_xaxes(
        type="date",
        tickvals=[f"{d.isoformat()} 12:00" for d in dias],
        ticktext=[fecha_corta(d).rsplit(" ", 1)[0] for d in dias],
    )
    fig.update_yaxes(title_text="€/MWh", rangemode="tozero", title_standoff=6)
    return fig


# --- 03. Mapa de calor --------------------------------------------------------

ETIQUETAS_NIVEL = ("Barato", "Medio", "Caro")


def filas_horarias(serie: pd.DataFrame) -> pd.DataFrame:
    """Una fila por hora real (instante UTC); la 02h repetida del día de 25 h tiene fila propia."""
    df = serie.copy()
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df = df.drop_duplicates("start_utc").sort_values("start_utc")
    df["start_local"] = df["start_utc"].dt.tz_convert(TZ)
    df["dia"] = df["start_local"].dt.date
    df["hora"] = df["start_local"].dt.hour
    df["vez"] = df.groupby(["dia", "hora"]).cumcount()
    df["repetida"] = df.groupby(["dia", "hora"])["hora"].transform("size") > 1
    return df.reset_index(drop=True)


def mapa_calor(serie: pd.DataFrame, p: Paleta = OSCURO) -> go.Figure:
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

    def lista(a):
        return [[None if (isinstance(v, float) and np.isnan(v)) else v for v in fila_]
                for fila_ in a.tolist()]  # fmt: skip

    fig = go.Figure()
    if not np.all(np.isnan(z_gris)):  # horas sin precio: gris neutro, nunca "caro"
        fig.add_trace(go.Heatmap(
            z=lista(z_gris), x=etiquetas, y=ys, zmin=0, zmax=1, showscale=False, xgap=2, ygap=2,
            colorscale=[[0, p.sin_dato], [1, p.sin_dato]], text=txt.tolist(),
            hovertemplate="%{text}<extra></extra>",
        ))  # fmt: skip
    fig.add_trace(go.Heatmap(
        z=lista(z), x=etiquetas, y=ys, zmin=0, zmax=2, colorscale=escala, showscale=False,
        xgap=2, ygap=2, text=txt.tolist(), hovertemplate="%{text}<extra></extra>",
    ))  # fmt: skip
    baratas = df.dropna(subset=["yhat"]).sort_values("yhat").groupby("dia").head(3)
    fig.add_trace(go.Scatter(
        x=[etiquetas[col[d]] for d in baratas["dia"]],
        y=[fila[(int(h), int(v))] for h, v in zip(baratas["hora"], baratas["vez"], strict=True)],
        mode="markers", marker=dict(symbol="circle", size=7, color=p.marca, line=dict(width=0)),
        hoverinfo="skip", name="3 horas más baratas",
    ))  # fmt: skip
    fig = _base(fig, p, 520 + 20 * (len(claves) - 24))
    visibles = (0, 4, 8, 12, 16, 20, 23)
    marcas = [(i, h, v) for i, (h, v) in enumerate(claves) if v > 0 or h in visibles]
    fig.update_yaxes(
        autorange="reversed", showgrid=False, tickvals=[i for i, _, _ in marcas],
        ticktext=[f"{h:02d}h" + ("·2" if v else "") for _, h, v in marcas],
    )  # fmt: skip
    fig.update_xaxes(side="top", tickfont=dict(size=11))
    fig.update_layout(margin=dict(l=40, r=4, t=26, b=4))
    return fig


# --- 04. Precisión ------------------------------------------------------------


def mae_por_horizonte(res: pd.DataFrame, p: Paleta = OSCURO) -> go.Figure:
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
            x=d["horizon"].tolist(), y=_r(d["mae"]), mode="lines+markers", name=corto,
            line=dict(color=p.modelos[m], **estilos[m]),
            marker=dict(size=8 if m == MODELO_PRINCIPAL else 7, color=p.modelos[m],
                        line=dict(width=2, color=p.fondo)),
            hovertemplate=f"<b>{corto}</b> ({tecnico})<br>D+%{{x}} · MAE %{{y:.1f}} €/MWh"
                          "<extra></extra>",
        ))  # fmt: skip
        fin = d.iloc[-1]
        fig.add_annotation(x=int(fin["horizon"]), y=float(fin["mae"]), text=corto,
                           showarrow=False, xanchor="left", xshift=9,
                           font=dict(size=11, color=p.tinta_2))  # fmt: skip
    pers = h[h["model"] == "persistence_last_day"].set_index("horizon")["mae"]
    lag7 = h[h["model"] == "lag7_weekly"].set_index("horizon")["mae"]
    comunes = pers.index.intersection(lag7.index)
    cruce = next((k for k in sorted(comunes) if lag7[k] < pers[k]), None)
    if cruce is not None:
        fig.add_vrect(x0=cruce - 0.5, x1=max(comunes) + 0.3, fillcolor=p.rejilla, line_width=0,
                      layer="below")  # fmt: skip
        fig.add_annotation(x=cruce - 0.45, y=0.02, yref="paper", xanchor="left", yanchor="bottom",
                           text="la referencia semanal<br>supera a la persistencia",
                           showarrow=False, align="left",
                           font=dict(family=MONO, size=10, color=p.tenue))  # fmt: skip
    fig = _base(fig, p, 330, margen_der=118)
    fig.update_xaxes(tickvals=list(range(2, 8)), ticktext=[f"D+{k}" for k in range(2, 8)],
                     range=[1.7, 7.25])  # fmt: skip
    fig.update_yaxes(title_text="Error medio (MAE, €/MWh)")
    return fig


# --- 05. Pronóstico frente a realidad ------------------------------------------


def serie_backtest(df: pd.DataFrame) -> dict:
    """Datos compactos de un horizonte x mes: instante UTC inicial (ms), desfases en horas
    solo si hay huecos, y valores con un decimal."""
    t = pd.to_datetime(df["start_utc"], utc=True)
    horas = ((t - t.iloc[0]) / pd.Timedelta(hours=1)).round().astype(int).tolist()
    out = {"t0": int(t.iloc[0].value // 1_000_000)}
    if horas != list(range(len(horas))):
        out["dt"] = horas
    for k, c in (("y", "y"), ("yhat", "yhat"), ("p10", "yhat_p10"), ("p90", "yhat_p90")):
        out[k] = _r(df[c], 1)
    return out


def ticks_lunes(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    loc = pd.to_datetime(df["start_utc"], utc=True).dt.tz_convert(TZ)
    lunes = loc[(loc.dt.day_of_week == 0) & (loc.dt.hour == 0)]
    return ([t.strftime("%Y-%m-%d %H:%M") for t in lunes],
            [f"{t.day} {MESES[t.month - 1]}" for t in lunes])  # fmt: skip


def pronostico_vs_real(df: pd.DataFrame, p: Paleta = OSCURO) -> go.Figure:
    """Siempre 4 trazas en este orden (banda alta, banda baja, real, pronóstico): el JS de la
    página sustituye sus x/y al cambiar de antelación o de mes."""
    x = local_naive(df["start_utc"])
    fig = go.Figure()
    _banda(fig, x, _r(df["yhat_p10"], 1), _r(df["yhat_p90"], 1), p.banda)
    fig.add_trace(go.Scatter(
        x=x, y=_r(df["y"], 1), mode="lines", name="Real", line=dict(color=p.real, width=1.4),
        hovertemplate="real <b>%{y:.1f}</b><extra></extra>",
    ))  # fmt: skip
    fig.add_trace(go.Scatter(
        x=x, y=_r(df["yhat"], 1), mode="lines", name="Pronóstico",
        line=dict(color=p.principal, width=1.6),
        hovertemplate="previsto <b>%{y:.1f}</b><extra></extra>",
    ))  # fmt: skip
    fig = _base(fig, p, 320)
    fig.update_layout(hovermode="x unified")
    tv, tt = ticks_lunes(df)
    fig.update_xaxes(type="date", tickvals=tv, ticktext=tt, hoverformat="%d/%m · %H:00")
    fig.update_yaxes(title_text="€/MWh")
    return fig
