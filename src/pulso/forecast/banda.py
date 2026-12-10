"""Banda adaptativa: la franja P10-P90 se escala con el error reciente del modelo.

La calibración conformal de ``LightGBMDirect`` fija el ancho con una reserva de 56 días y lo
aplica igual a todas las horas. Si esos días fueron muy volátiles, la franja se queda ancha
aunque ahora el modelo acierte (y al revés). Aquí se recalibra cada día con los pronósticos
ya comprobados (backtest + historial real):

1. Escala ``s`` del día: error absoluto medio del modelo en los objetivos de los últimos
   ``ESCALA_DIAS`` días cuyo precio ya se conoce.
2. Por horizonte, errores normalizados ``e / s_r`` (``s_r`` = escala del día en que se emitió
   cada pronóstico pasado) de los últimos ``VENTANA_DIAS`` días.
3. Franja = ``yhat - q_abajo * s`` .. ``yhat + q_arriba * s``, con los cuantiles de muestra finita
   de cada cola al ``(1 + COBERTURA) / 2`` (80 % central entre ambas).

Anti-fuga: solo se usan objetivos con ``target_date <= día`` y precios visibles al corte; los
pronósticos pasados son de horizonte >= 2, así que se emitieron antes. Si faltan datos para un
horizonte se conserva la franja conformal de LightGBM.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ESCALA_DIAS = 7
VENTANA_DIAS = 112
COBERTURA = 0.8
#: Filas mínimas (dos semanas horarias) para calibrar un horizonte.
MIN_FILAS = 24 * 14
COLUMNAS = ["origen", "run_date", "target_date", "horizon", "start_utc",
            "yhat", "yhat_p10", "yhat_p90"]  # fmt: skip


def _fecha(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.date


def pronosticos_pasados(outputs: Path, modelo: str) -> pd.DataFrame:
    """Pronósticos emitidos por ``modelo`` (backtest + historial diario), sin duplicados."""
    partes = []
    for origen, nombre in (("backtest", "backtest_predictions.parquet"),
                           ("real", "forecast_history.parquet")):  # fmt: skip
        path = outputs / nombre
        if not path.exists():
            continue
        df = pd.read_parquet(path)
        df = df[(df["model"] == modelo) & (df["horizon"] >= 2)].assign(origen=origen)
        partes.append(df.reindex(columns=COLUMNAS))
    if not partes:
        return pd.DataFrame(columns=COLUMNAS)
    df = pd.concat(partes, ignore_index=True)
    df["run_date"], df["target_date"] = _fecha(df["run_date"]), _fecha(df["target_date"])
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df["horizon"] = df["horizon"].astype(int)
    # si un día está en ambos, manda el historial real (es lo que se publicó)
    return df.drop_duplicates(["run_date", "horizon", "start_utc"], keep="last").reset_index(
        drop=True
    )


def errores(pasados: pd.DataFrame, precios: pd.DataFrame) -> pd.DataFrame:
    """Pronósticos pasados con su precio real (``y``) y error ``e = y - yhat``."""
    p = precios[["start_utc", "price_es"]].dropna().drop_duplicates("start_utc", keep="last")
    p = p.assign(start_utc=pd.to_datetime(p["start_utc"], utc=True))
    df = pasados.merge(p.rename(columns={"price_es": "y"}), on="start_utc", how="inner")
    return df.assign(e=df["y"] - df["yhat"]).dropna(subset=["e"])


def _escalas(err: pd.DataFrame, dias: list[date]) -> dict[date, float]:
    """Error absoluto medio de los objetivos en ``(d - ESCALA_DIAS, d]`` para cada día ``d``."""
    diario = err.assign(a=err["e"].abs()).groupby("target_date")["a"].agg(["sum", "count"])
    fechas = np.array(diario.index, dtype="datetime64[D]")
    suma, cuenta = diario["sum"].to_numpy(), diario["count"].to_numpy()
    out = {}
    for d in dias:
        fin = np.datetime64(d, "D")
        m = (fechas <= fin) & (fechas > fin - np.timedelta64(ESCALA_DIAS, "D"))
        out[d] = float(suma[m].sum() / cuenta[m].sum()) if cuenta[m].sum() else float("nan")
    return out


def _cuantil(z: np.ndarray, nivel: float) -> float:
    """Estadístico ordenado de rango ``ceil((n + 1) * nivel)`` (cuantil conformal finito)."""
    n = len(z)
    k = min(n, int(np.ceil((n + 1) * nivel)))
    return float(np.sort(z)[k - 1])


def intervalo(yhat: np.ndarray, abajo: float, arriba: float) -> tuple[np.ndarray, np.ndarray]:
    """Límites publicados: ``yhat - abajo`` .. ``yhat + arriba``, ordenados y con el P50 dentro."""
    from pulso.models.lgbm import ordered_interval

    return ordered_interval(yhat, yhat - abajo, yhat + arriba)


def calibrar(err: pd.DataFrame, dia: date, horizontes, escalas: dict | None = None) -> dict:
    """Escala del día y márgenes (abajo/arriba, €/MWh) por horizonte; ``{}`` si no hay datos."""
    err = err[err["target_date"] <= dia]
    if escalas is None:
        escalas = _escalas(err, sorted({*err["run_date"].unique(), dia}))
    s = escalas.get(dia, float("nan"))
    if not np.isfinite(s) or s <= 0:
        return {}
    ventana = err[err["target_date"] > dia - timedelta(days=VENTANA_DIAS)]
    sr = ventana["run_date"].map(escalas).to_numpy(dtype=float)
    ok = np.isfinite(sr) & (sr > 0)
    nivel = (1 + COBERTURA) / 2
    out = {"escala": s, "horizontes": {}}
    for h in horizontes:
        m = ok & (ventana["horizon"].to_numpy() == int(h))
        if m.sum() < MIN_FILAS:
            continue
        z = ventana["e"].to_numpy(dtype=float)[m] / sr[m]
        out["horizontes"][int(h)] = {
            "abajo": _cuantil(-z, nivel) * s, "arriba": _cuantil(z, nivel) * s, "n": int(m.sum()),
        }
    return out


def ajustar(frame: pd.DataFrame, err: pd.DataFrame, dia: date, modelo: str
            ) -> tuple[pd.DataFrame, dict]:  # fmt: skip
    """Sustituye P10/P90 de ``modelo`` por la banda adaptativa. Devuelve (frame, info)."""
    filas = frame["model"] == modelo
    cal = calibrar(err, dia, sorted(frame.loc[filas, "horizon"].unique()))
    info = {"metodo": "conformal", "cobertura": COBERTURA, "escala_dias": ESCALA_DIAS,
            "ventana_dias": VENTANA_DIAS, "escala": None, "horizontes": {}}  # fmt: skip
    if not cal.get("horizontes"):
        return frame, info
    out = frame.copy()
    for h, c in cal["horizontes"].items():
        m = filas & (out["horizon"] == h)
        yhat = out.loc[m, "yhat"].to_numpy(dtype=float)
        lo, hi = intervalo(yhat, c["abajo"], c["arriba"])
        out.loc[m, "yhat_p10"], out.loc[m, "yhat_p90"] = lo, hi
    info.update(metodo="adaptativa", escala=round(cal["escala"], 2), horizontes={
        str(h): {k: round(v, 2) if isinstance(v, float) else v for k, v in c.items()}
        for h, c in cal["horizontes"].items()
    })  # fmt: skip
    return out, info


def simular(err: pd.DataFrame) -> pd.DataFrame:
    """Banda adaptativa que se habría publicado en cada pronóstico pasado (``lo``/``hi``).

    Para comparar con la franja fija; las filas sin calibración posible quedan con NaN.
    """
    err = err.copy()
    dias = sorted(err["run_date"].unique())
    escalas = _escalas(err, dias)
    err["lo"], err["hi"] = np.nan, np.nan
    for d in dias:
        cal = calibrar(err, d, range(2, 8), escalas)
        for h, c in cal.get("horizontes", {}).items():
            m = (err["run_date"] == d) & (err["horizon"] == h)
            err.loc[m, "lo"], err.loc[m, "hi"] = intervalo(
                err.loc[m, "yhat"].to_numpy(dtype=float), c["abajo"], c["arriba"]
            )
    return err
