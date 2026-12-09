"""Ahorro frente al oráculo: ¿cuánto del ahorro posible captura quien sigue el pronóstico?

Para cada día del backtest, modelo, antelación y duración del consumo (k horas seguidas dentro
del día local), se elige el bloque con el menor precio *pronosticado* y se paga el precio
*real* de ese bloque. Se compara con:

- el **oráculo**, que conoce de antemano el precio real y elige el mejor bloque posible;
- la **media del día**, es decir, consumir sin planificar.

captura = (media - elegido) / (media - oráculo), como cociente de sumas sobre todos los días:
100 % es lo mismo que el oráculo, 0 % no ahorra nada respecto a consumir sin mirar el precio.

Uso: ``python -m pulso.backtest.oraculo`` (lee y escribe en data/outputs).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

TZ = "Europe/Madrid"
BLOQUES = (1, 2, 3, 6)
PRINCIPAL = "lgbm_meteo"
REFERENCIAS = ("persistence_last_day", "lag7_weekly")
COCHE_KWH, COCHE_HORAS = 40.0, 6


def horas_del_dia(dia) -> pd.DatetimeIndex:
    """Inicio UTC de cada hora del día local (23, 24 o 25 según el cambio de hora)."""
    ini = pd.Timestamp(dia).tz_localize(TZ).tz_convert("UTC")
    fin = (pd.Timestamp(dia) + pd.Timedelta(days=1)).tz_localize(TZ).tz_convert("UTC")
    return pd.date_range(ini, fin, freq="h", inclusive="left")


def _medias_moviles(x: np.ndarray, k: int) -> np.ndarray:
    c = np.concatenate([[0.0], np.cumsum(x)])
    return (c[k:] - c[:-k]) / k


def bloques_del_dia(y: np.ndarray, yhat: np.ndarray, k: int) -> dict | None:
    """Bloque elegido con el pronóstico, bloque del oráculo y media del día (precios reales)."""
    if k > len(y):
        return None
    real, prev = _medias_moviles(y, k), _medias_moviles(yhat, k)
    i_elegido, i_oraculo = int(np.argmin(prev)), int(np.argmin(real))
    solape = max(0, k - abs(i_elegido - i_oraculo)) / k
    return {
        "elegido": float(real[i_elegido]), "oraculo": float(real[i_oraculo]),
        "media": float(y.mean()), "acierto": i_elegido == i_oraculo, "solape": solape,
    }  # fmt: skip


def evaluar(preds: pd.DataFrame, bloques=BLOQUES) -> pd.DataFrame:
    """Una fila por (modelo, antelación, k, día). Se saltan días con horas que faltan."""
    df = preds.dropna(subset=["y", "yhat"]).copy()
    df["start_utc"] = pd.to_datetime(df["start_utc"], utc=True)
    df["dia"] = df["start_utc"].dt.tz_convert(TZ).dt.date
    filas = []
    esperadas: dict = {}
    for (modelo, h, dia), g in df.groupby(["model", "horizon", "dia"], sort=True):
        if dia not in esperadas:
            esperadas[dia] = horas_del_dia(dia)
        g = g.drop_duplicates("start_utc").sort_values("start_utc")
        if not pd.DatetimeIndex(g["start_utc"]).equals(esperadas[dia]):
            continue
        y, yhat = g["y"].to_numpy(float), g["yhat"].to_numpy(float)
        for k in bloques:
            r = bloques_del_dia(y, yhat, k)
            if r is not None:
                filas.append({"model": modelo, "horizon": int(h), "k": k, "dia": dia, **r})
    return pd.DataFrame(filas)


def resumir(dias: pd.DataFrame) -> pd.DataFrame:
    """Métricas por (modelo, antelación, k)."""

    def agrega(g: pd.DataFrame) -> pd.Series:
        ahorro, posible = (g["media"] - g["elegido"]).sum(), (g["media"] - g["oraculo"]).sum()
        return pd.Series({
            "dias": len(g),
            "elegido": g["elegido"].mean(), "oraculo": g["oraculo"].mean(),
            "media": g["media"].mean(),
            "ahorro": (g["media"] - g["elegido"]).mean(),
            "ahorro_oraculo": (g["media"] - g["oraculo"]).mean(),
            "captura": ahorro / posible if posible > 0 else np.nan,
            "arrepentimiento": (g["elegido"] - g["oraculo"]).mean(),
            "acierto": g["acierto"].mean(), "solape_50": (g["solape"] >= 0.5).mean(),
        })  # fmt: skip

    cols = ["model", "horizon", "k"]
    return dias.groupby(cols).apply(agrega, include_groups=False).reset_index()


def _r(x, dec=3):
    return None if pd.isna(x) else round(float(x), dec)


def resumen_json(res: pd.DataFrame, dias: pd.DataFrame) -> dict:
    p = res[res["model"] == PRINCIPAL]

    def fila(m, h, k):
        r = res[(res["model"] == m) & (res["horizon"] == h) & (res["k"] == k)]
        if r.empty:
            return None
        r = r.iloc[0]
        claves = ("captura", "ahorro", "ahorro_oraculo", "media", "elegido", "oraculo",
                  "acierto", "solape_50", "arrepentimiento")
        return {c: _r(r[c]) for c in claves} | {"dias": int(r["dias"])}

    coche = p[(p["horizon"] == 2) & (p["k"] == COCHE_HORAS)]
    ejemplo = None
    if not coche.empty:
        c = coche.iloc[0]
        anual = COCHE_KWH / 1000 * 365  # €/MWh -> € al año cargando cada día
        ejemplo = {
            "kwh": COCHE_KWH, "horas": COCHE_HORAS,
            "ahorro_anual_eur": _r(c["ahorro"] * anual, 0),
            "ahorro_oraculo_anual_eur": _r(c["ahorro_oraculo"] * anual, 0),
            "nota": "Solo precio mayorista (OMIE): sin peajes, cargos ni impuestos.",
        }  # fmt: skip
    modelos = sorted(res["model"].unique(), key=lambda m: (m != PRINCIPAL, m))
    return {
        "periodo": {"inicio": str(min(dias["dia"])), "fin": str(max(dias["dia"]))},
        "modelo": PRINCIPAL,
        "titular": {str(k): fila(PRINCIPAL, 2, k) for k in BLOQUES},
        "por_horizonte": {str(k): {str(int(h)): _r(v) for h, v in
                                   p[p["k"] == k].set_index("horizon")["captura"].items()}
                          for k in BLOQUES},
        "modelos_d2": {m: {str(k): fila(m, 2, k) for k in BLOQUES}
                       for m in modelos},
        "coche": ejemplo,
    }


def main(argv: list[str] | None = None) -> None:
    from pulso.config import OUTPUTS_DIR

    ap = argparse.ArgumentParser(prog="python -m pulso.backtest.oraculo", description=__doc__)
    ap.add_argument("--outputs", type=Path, default=OUTPUTS_DIR)
    a = ap.parse_args(argv)
    preds = pd.read_parquet(a.outputs / "backtest_predictions.parquet",
                            columns=["model", "horizon", "start_utc", "yhat", "y"])  # fmt: skip
    dias = evaluar(preds)
    res = resumir(dias)
    res.to_csv(a.outputs / "ahorro_oraculo.csv", index=False, float_format="%.4f")
    resumen = resumen_json(res, dias)
    (a.outputs / "ahorro_oraculo.json").write_text(
        json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    t = resumen["titular"]
    for k in ("3", "6"):
        if t[k]:
            c, a, o = t[k]["captura"], t[k]["ahorro"], t[k]["ahorro_oraculo"]
            print(f"{PRINCIPAL} D+2, {k} h: captura {c:.1%}, ahorro {a:.1f} de {o:.1f} EUR/MWh")


if __name__ == "__main__":
    main()
