"""Identidad visual: paleta por tema (claro/oscuro) y CSS ligero sobre Streamlit."""

from __future__ import annotations

from dataclasses import dataclass

import streamlit as st


@dataclass(frozen=True)
class Paleta:
    fondo: str
    tinta: str
    tinta_2: str
    tenue: str
    rejilla: str
    real: str  # precio real/publicado
    modelos: dict  # color por modelo (sigue a la entidad, nunca al orden)
    banda: str  # relleno P10-P90
    barato: str
    medio: str
    caro: str
    marca: str  # anillo de "hora más barata" sobre el mapa de calor


CLARO = Paleta(
    fondo="#f6f4ee",
    tinta="#17191d",
    tinta_2="#4d4f55",
    tenue="#7b7d83",
    rejilla="rgba(23,25,29,0.08)",
    real="#17191d",
    modelos={
        "lgbm_meteo": "#2a78d6",
        "lgbm_direct": "#8a9cb2",
        "persistence_last_day": "#eb6834",
        "lasso_ar": "#1baf7a",
        "lag7_weekly": "#6250d6",
    },
    banda="rgba(42,120,214,0.16)",
    # semáforo con escalones de luminosidad distintos (legible también con daltonismo)
    barato="#9fd8a9",
    medio="#efb446",
    caro="#b8312f",
    marca="#17191d",
)

OSCURO = Paleta(
    fondo="#111317",
    tinta="#ebe8e1",
    tinta_2="#b9b6ae",
    tenue="#8c8a85",
    rejilla="rgba(235,232,225,0.09)",
    real="#ebe8e1",
    modelos={
        "lgbm_meteo": "#3987e5",
        "lgbm_direct": "#7d8ea3",
        "persistence_last_day": "#d95926",
        "lasso_ar": "#199e70",
        "lag7_weekly": "#9085e9",
    },
    banda="rgba(57,135,229,0.24)",
    barato="#2f7d43",
    medio="#c98a12",
    caro="#e0625e",
    marca="#ebe8e1",
)


def paleta() -> Paleta:
    try:
        tipo = st.context.theme.type
    except Exception:
        tipo = None
    return OSCURO if tipo == "dark" else CLARO


CSS = """
<style>
:root { --pulso-azul: #2a78d6; }
/* Ocultar el cromo de Streamlit que delata la plantilla */
header[data-testid="stHeader"] { background: transparent; height: 0; }
[data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none !important; }
.block-container { padding-top: 1.6rem !important; padding-bottom: 3rem !important; max-width: 760px; }
@media (max-width: 640px) {
  .block-container { padding-left: 1rem !important; padding-right: 1rem !important; }
}

h1, h2, h3 { letter-spacing: -0.01em; }
h2 { font-size: 2rem !important; line-height: 1.1 !important; padding-top: 0.2rem !important; }

/* --- Etiquetas tipo instrumento --- */
.p-kicker {
  font-family: "IBM Plex Mono", monospace; font-size: 0.72rem; letter-spacing: 0.14em;
  text-transform: uppercase; opacity: 0.68; margin: 0 0 0.35rem 0;
}
.p-sec { margin-top: 2.6rem; border-top: 1px solid color-mix(in srgb, currentColor 16%, transparent);
  padding-top: 1.1rem; }
.p-lead { font-size: 1.02rem; line-height: 1.5; opacity: 0.86; margin: 0.2rem 0 0.6rem 0; }
.p-nota { font-size: 0.82rem; line-height: 1.45; opacity: 0.66; margin: 0.3rem 0 0 0; }

/* --- Hero --- */
.p-hero { position: relative; padding: 0.4rem 0 0.2rem 0; }
.p-marca { font-family: "IBM Plex Mono", monospace; font-size: 0.78rem; letter-spacing: 0.16em;
  text-transform: uppercase; display: flex; align-items: center; gap: 0.5rem; }
.p-marca .dot { width: 8px; height: 8px; border-radius: 50%; background: #e0625e;
  box-shadow: 0 0 0 0 rgba(224,98,94,0.55); animation: latido 2.4s ease-out infinite; }
@keyframes latido { 0% { box-shadow: 0 0 0 0 rgba(224,98,94,0.55); }
  70% { box-shadow: 0 0 0 9px rgba(224,98,94,0); } 100% { box-shadow: 0 0 0 0 rgba(224,98,94,0); } }
.p-cifra { font-family: "Instrument Serif", serif; font-size: clamp(4.4rem, 19vw, 7.2rem);
  line-height: 0.92; letter-spacing: -0.03em; margin: 1.1rem 0 0.4rem 0; }
.p-cifra small { font-size: 0.42em; letter-spacing: 0; margin-left: 0.08em; }
.p-titular { font-family: "Instrument Serif", serif; font-size: clamp(1.55rem, 6.2vw, 2.15rem);
  line-height: 1.12; margin: 0 0 0.8rem 0; max-width: 34ch; }
.p-titular em { font-style: italic; }
.p-pulso { width: 100%; height: 56px; display: block; margin: 0.9rem 0 0.4rem 0; overflow: visible; }
.p-pulso path { fill: none; stroke: var(--pulso-azul); stroke-width: 2; stroke-linejoin: round;
  stroke-linecap: round; stroke-dasharray: 1; stroke-dashoffset: 1;
  animation: trazo 1.6s cubic-bezier(.22,.8,.2,1) 0.15s forwards; }
@keyframes trazo { to { stroke-dashoffset: 0; } }
@media (prefers-reduced-motion: reduce) {
  .p-pulso path { animation: none; stroke-dashoffset: 0; }
  .p-marca .dot { animation: none; }
}
.p-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.5rem; margin: 0.8rem 0 0 0; }
.p-stat { border: 1px solid color-mix(in srgb, currentColor 14%, transparent); border-radius: 0.5rem;
  padding: 0.55rem 0.65rem; min-width: 0; }
.p-stat b { display: block; font-family: "IBM Plex Mono", monospace; font-weight: 500;
  font-size: 1.12rem; white-space: nowrap; }
.p-stat span { display: block; font-size: 0.72rem; line-height: 1.3; opacity: 0.68; margin-top: 0.15rem; }
.p-meta { font-family: "IBM Plex Mono", monospace; font-size: 0.74rem; opacity: 0.62; margin-top: 0.8rem; }

/* --- Avisos --- */
.p-aviso { border-left: 3px solid #efb446; padding: 0.55rem 0.8rem; margin: 0.6rem 0 0.2rem 0;
  background: color-mix(in srgb, #efb446 12%, transparent); border-radius: 0 0.4rem 0.4rem 0;
  font-size: 0.86rem; line-height: 1.45; }

/* --- Lista de días --- */
.p-dias { list-style: none; padding: 0; margin: 0.6rem 0 0 0; }
.p-dia { display: grid; grid-template-columns: 5.6rem 1fr auto; align-items: center; gap: 0.6rem;
  padding: 0.62rem 0; border-bottom: 1px solid color-mix(in srgb, currentColor 10%, transparent); }
.p-dia:last-child { border-bottom: 0; }
.p-dia .d { font-weight: 600; font-size: 0.95rem; line-height: 1.2; }
.p-dia .d i { display: block; font-style: normal; font-weight: 400; font-size: 0.68rem;
  font-family: "IBM Plex Mono", monospace; letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.6; }
.p-chips { display: flex; flex-wrap: wrap; gap: 0.3rem; min-width: 0; }
.p-chip { font-family: "IBM Plex Mono", monospace; font-size: 0.8rem; padding: 0.12rem 0.45rem;
  border-radius: 999px; background: color-mix(in srgb, #2f9a52 18%, transparent);
  border: 1px solid color-mix(in srgb, #2f9a52 45%, transparent); white-space: nowrap; }
.p-chip.est { border-style: dashed; background: color-mix(in srgb, #2f9a52 10%, transparent); }
.p-dia .m { font-family: "IBM Plex Mono", monospace; font-size: 0.86rem; text-align: right; white-space: nowrap; }
.p-dia .m span { display: block; font-size: 0.66rem; opacity: 0.6; }

/* --- Leyenda semáforo --- */
.p-leyenda { display: flex; flex-wrap: wrap; gap: 0.4rem 1rem; font-size: 0.8rem; margin: 0.4rem 0 0.2rem 0; }
.p-leyenda span { display: inline-flex; align-items: center; gap: 0.35rem; }
.p-leyenda i { width: 0.85rem; height: 0.85rem; border-radius: 3px; display: inline-block; }

/* --- Skill por horizonte --- */
.p-skill { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0.3rem; margin-top: 0.5rem; }
.p-skill div { text-align: center; padding: 0.4rem 0.1rem;
  border-radius: 0.4rem; background: color-mix(in srgb, currentColor 6%, transparent); }
.p-skill b { display: block; font-family: "IBM Plex Mono", monospace; font-weight: 500; font-size: 0.92rem; }
.p-skill span { font-size: 0.66rem; opacity: 0.66; font-family: "IBM Plex Mono", monospace; }

.p-rivales { display: grid; grid-template-columns: 1fr 1fr; gap: 0.5rem; margin: 0.6rem 0; }
.p-rival { padding: 0.6rem 0.7rem; border-radius: 0.5rem;
  border: 1px solid color-mix(in srgb, currentColor 13%, transparent); font-size: 0.84rem; line-height: 1.4; }
.p-rival b { display: block; font-size: 0.92rem; }
.p-rival code { font-size: 0.72rem; }
@media (max-width: 420px) { .p-rivales { grid-template-columns: 1fr; } }

.p-lista { padding-left: 1.1rem; margin: 0.4rem 0; font-size: 0.92rem; line-height: 1.5; }
.p-lista li { margin: 0.25rem 0; }
.p-firma { margin-top: 2.4rem; font-family: "IBM Plex Mono", monospace; font-size: 0.74rem; opacity: 0.6; }

a, a:visited { color: inherit; text-decoration: underline; text-decoration-thickness: 1px;
  text-underline-offset: 3px; text-decoration-color: color-mix(in srgb, currentColor 40%, transparent); }
a:hover { text-decoration-color: currentColor; }

/* Plotly: que el gráfico nunca provoque scroll horizontal */
[data-testid="stPlotlyChart"] { overflow: hidden; }
</style>
"""


def inyectar_css() -> None:
    st.html(CSS)
