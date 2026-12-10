"""Calculadora de ahorro: lógica pura, referencia de site/assets/ahorro.js (tests de paridad).

Busca, dentro de cada día, el bloque contiguo de N horas más barato para un consumo
de X kWh repartido por igual entre esas horas. Las horas son las reales del día
(23, 24 o 25 en los cambios de hora) y el bloque nunca cruza la medianoche.

Coste del término de energía: kWh · €/MWh / 1000, más impuesto eléctrico (5,11 %)
e IVA (21 %) cuando el precio es el PVPC estimado. Con el precio mayorista (respaldo
si faltan columnas PVPC) se da sin impuestos, porque le faltan peajes y cargos.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

IMPUESTO_ELECTRICO = 0.0511
IVA = 0.21
FACTOR_IMPUESTOS = (1 + IMPUESTO_ELECTRICO) * (1 + IVA)

# Nombre -> (kWh, horas). None = personalizado.
PRESETS: dict[str, tuple[float, int] | None] = {
    "Coche eléctrico": (40.0, 6),
    "Lavadora": (1.0, 2),
    "Lavavajillas": (1.2, 2),
    "Bomba de calor / ACS": (3.0, 3),
    "Personalizado": None,
}
PERSONALIZADO_DEFECTO = (5.0, 3)

COLS_PVPC = ("pvpc_eur_mwh", "pvpc_p10", "pvpc_p90")
COLS_SPOT = ("yhat", "yhat_p10", "yhat_p90")


def coste_eur(kwh: float, eur_mwh: float, impuestos: bool = True) -> float:
    """Coste en € de consumir `kwh` al precio medio `eur_mwh`."""
    base = kwh * eur_mwh / 1000.0
    return base * FACTOR_IMPUESTOS if impuestos else base


def hay_pvpc(df: pd.DataFrame) -> bool:
    """True si el pronóstico trae el PVPC estimado con algún valor."""
    return "pvpc_eur_mwh" in df.columns and df["pvpc_eur_mwh"].notna().any()


def columnas_precio(df: pd.DataFrame) -> tuple[str, str, str]:
    """(central, p10, p90): PVPC si existe para estas horas; si no, precio mayorista."""
    return COLS_PVPC if hay_pvpc(df) else COLS_SPOT


@dataclass(frozen=True)
class Resultado:
    dia: object
    inicio: pd.Timestamp  # hora local de inicio del mejor bloque
    fin: pd.Timestamp  # hora local de fin (inicio de la hora siguiente al bloque)
    coste_mejor: float
    coste_mejor_p10: float  # NaN si no hay franja
    coste_mejor_p90: float
    coste_medio: float  # mismo consumo al precio medio del día
    coste_peor: float  # peor bloque contiguo del día
    pvpc: bool  # True: PVPC estimado con impuestos; False: mayorista sin impuestos
    horas_dia: int

    @property
    def ahorro_vs_medio(self) -> float:
        return self.coste_medio - self.coste_mejor

    @property
    def ahorro_vs_peor(self) -> float:
        return self.coste_peor - self.coste_mejor


def medias_moviles(valores: np.ndarray, horas: int) -> np.ndarray:
    """Media de cada ventana contigua de `horas`; NaN si la ventana tiene algún hueco."""
    v = np.asarray(valores, dtype=float)
    if horas < 1 or horas > len(v):
        return np.array([], dtype=float)
    ventanas = np.lib.stride_tricks.sliding_window_view(v, horas)
    return ventanas.mean(axis=1)  # NaN se propaga: ventana con hueco = NaN


def ventanas_seguidas(start_utc: pd.Series, horas: int) -> np.ndarray:
    """True para cada ventana de `horas` filas cuyas horas UTC son consecutivas (sin filas que
    falten): si falta la 01:00, un bloque de 2 h no puede ir de 00:00 a 03:00."""
    t = pd.to_datetime(start_utc, utc=True).to_numpy(dtype="datetime64[ns]")
    if horas < 1 or horas > len(t):
        return np.array([], dtype=bool)
    return (t[horas - 1 :] - t[: len(t) - horas + 1]) == np.timedelta64(horas - 1, "h")


def mejor_bloque_dia(df_dia: pd.DataFrame, kwh: float, horas: int) -> Resultado | None:
    """Mejor bloque de un día (filas de un único target_date). None si no cabe o no hay datos."""
    if df_dia.empty:
        return None
    df_dia = df_dia.sort_values("start_utc")
    pvpc = hay_pvpc(df_dia)
    c, c10, c90 = columnas_precio(df_dia)
    precio = df_dia[c].to_numpy(dtype=float)
    seguidas = ventanas_seguidas(df_dia["start_utc"], horas)
    medias = np.where(seguidas, medias_moviles(precio, horas), np.nan)
    if medias.size == 0 or np.isnan(medias).all():
        return None
    i_mejor = int(np.nanargmin(medias))
    i_peor = int(np.nanargmax(medias))

    def banda(col: str) -> float:
        if col not in df_dia.columns:
            return float("nan")
        m = np.where(seguidas, medias_moviles(df_dia[col].to_numpy(dtype=float), horas), np.nan)
        return coste_eur(kwh, m[i_mejor], pvpc) if m.size else float("nan")

    inicio_utc = df_dia["start_utc"].iloc[i_mejor]
    fin_utc = df_dia["start_utc"].iloc[i_mejor + horas - 1] + pd.Timedelta(hours=1)
    tz = df_dia["start_local"].iloc[0].tz
    return Resultado(
        dia=df_dia["target_date"].iloc[0],
        inicio=pd.Timestamp(inicio_utc).tz_convert(tz),
        fin=pd.Timestamp(fin_utc).tz_convert(tz),
        coste_mejor=coste_eur(kwh, medias[i_mejor], pvpc),
        coste_mejor_p10=banda(c10),
        coste_mejor_p90=banda(c90),
        coste_medio=coste_eur(kwh, float(np.nanmean(precio)), pvpc),
        coste_peor=coste_eur(kwh, medias[i_peor], pvpc),
        pvpc=pvpc,
        horas_dia=len(df_dia),
    )


def calcular(df: pd.DataFrame, kwh: float, horas: int, dias=None) -> list[Resultado]:
    """Un resultado por día (en orden); `dias` filtra target_date si se da."""
    if df.empty:
        return []
    if dias is not None:
        df = df[df["target_date"].isin(list(dias))]
    salida = []
    for _, df_dia in df.groupby("target_date", sort=True):
        r = mejor_bloque_dia(df_dia, kwh, horas)
        if r is not None:
            salida.append(r)
    return salida


def hora_local(t: pd.Timestamp) -> str:
    """'HH:MM'; en el cambio de hora de octubre la hora repetida lleva (1.a) o (2.a)."""
    texto = f"{t:%H:%M}"
    una_h = pd.Timedelta(hours=1)
    if f"{t + una_h:%H:%M}" == texto:
        return f"{texto} (1\u00aa)"
    if f"{t - una_h:%H:%M}" == texto:
        return f"{texto} (2\u00aa)"
    return texto


def rango_horas(r: Resultado) -> str:
    """'01:00-07:00' (con raya) en hora local; el fin a medianoche se escribe 24:00."""
    fin = "24:00" if r.fin.date() > r.inicio.date() else hora_local(r.fin)
    return f"{hora_local(r.inicio)}\u2013{fin}"


def mae_horizonte(resumen: dict, h: int) -> float:
    """MAE (€/MWh) a `h` días vista de pvpc_validation_summary.json; NaN si no está."""
    por_h = resumen.get("mae_by_horizon") or {}
    if not isinstance(por_h, dict):
        return float("nan")
    v = por_h.get(str(h), por_h.get(h))
    if isinstance(v, dict):
        v = v.get("mae")
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")
