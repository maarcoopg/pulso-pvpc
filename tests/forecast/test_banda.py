"""Banda adaptativa: escala con el error reciente, anti-fuga y respaldo conformal."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from pulso.forecast import banda


def _pool(inicio: date, fin: date, ruido, semilla: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Pronósticos D+2..D+7 de cada día y precios; ``ruido(target_date)`` = desviación del error."""
    rng = np.random.default_rng(semilla)
    horas = pd.date_range(pd.Timestamp(inicio, tz="UTC"), pd.Timestamp(fin + timedelta(days=8),
                          tz="UTC"), freq="h", inclusive="left")  # fmt: skip
    onda = 100 + 20 * np.sin(np.arange(len(horas)))
    precios = pd.DataFrame({"start_utc": horas, "price_es": onda})
    y = precios.set_index("start_utc")["price_es"]
    filas = []
    d = inicio
    while d <= fin:
        for h in range(2, 8):
            t = d + timedelta(days=h)
            hs = pd.date_range(pd.Timestamp(t, tz="UTC"), periods=24, freq="h")
            yhat = y.reindex(hs).to_numpy() + rng.normal(0, ruido(t), 24)
            filas.append(pd.DataFrame({
                "origen": "backtest", "run_date": d, "target_date": t, "horizon": h,
                "start_utc": hs, "yhat": yhat, "yhat_p10": yhat - 50, "yhat_p90": yhat + 50,
            }))  # fmt: skip
        d += timedelta(days=1)
    return pd.concat(filas, ignore_index=True), precios


def test_cubre_cerca_del_objetivo_y_se_estrecha_cuando_el_error_baja():
    corte = date(2026, 6, 1)
    pasados, precios = _pool(date(2026, 1, 1), date(2026, 8, 1),
                             lambda t: 30.0 if t < corte else 5.0)  # fmt: skip
    sim = banda.simular(banda.errores(pasados, precios)).dropna(subset=["lo", "hi"])
    dentro = ((sim["y"] >= sim["lo"]) & (sim["y"] <= sim["hi"])).mean()
    assert 0.74 < dentro < 0.88
    ancho = (sim["hi"] - sim["lo"]).groupby(sim["run_date"]).mean()
    # una semana después del cambio la banda ya es mucho más estrecha que antes
    assert ancho[date(2026, 7, 20)] < ancho[date(2026, 5, 1)] / 3


def test_no_usa_precios_posteriores_al_dia():
    pasados, precios = _pool(date(2026, 1, 1), date(2026, 4, 1), lambda t: 10.0)
    err = banda.errores(pasados, precios)
    dia = date(2026, 3, 1)
    base = banda.calibrar(err, dia, range(2, 8))
    trampa = err.copy()
    trampa.loc[trampa["target_date"] > dia, "e"] *= 1000  # el futuro no debe influir
    assert banda.calibrar(trampa, dia, range(2, 8)) == base


def test_ajustar_sustituye_solo_el_modelo_principal():
    pasados, precios = _pool(date(2026, 1, 1), date(2026, 4, 1), lambda t: 10.0)
    err = banda.errores(pasados, precios)
    dia = date(2026, 4, 3)
    hs = pd.date_range(pd.Timestamp(dia + timedelta(days=2), tz="UTC"), periods=24, freq="h")
    modelos = ("lgbm_meteo", "persistence_last_day")
    frame = pd.concat([pd.DataFrame({"model": m, "horizon": 2, "start_utc": hs, "yhat": 100.0,
                                     "yhat_p10": 0.0, "yhat_p90": 200.0})
                       for m in modelos], ignore_index=True)  # fmt: skip
    out, info = banda.ajustar(frame, err, dia, "lgbm_meteo")
    assert info["metodo"] == "adaptativa" and "2" in info["horizontes"]
    p = out[out["model"] == "lgbm_meteo"]
    assert (p["yhat_p10"] <= p["yhat"]).all() and (p["yhat"] <= p["yhat_p90"]).all()
    assert (p["yhat_p90"] - p["yhat_p10"]).max() < 60  # mucho más estrecha que la fija (200)
    otro = out[out["model"] == "persistence_last_day"]
    assert (otro["yhat_p10"] == 0).all() and (otro["yhat_p90"] == 200).all()


def test_sin_historia_suficiente_conserva_la_franja_conformal():
    pasados, precios = _pool(date(2026, 1, 1), date(2026, 1, 5), lambda t: 10.0)
    err = banda.errores(pasados, precios)
    frame = pd.DataFrame({"model": "lgbm_meteo", "horizon": [2], "yhat": [1.0],
                          "yhat_p10": [0.0], "yhat_p90": [2.0]})  # fmt: skip
    out, info = banda.ajustar(frame, err, date(2026, 1, 12), "lgbm_meteo")
    assert info["metodo"] == "conformal"
    pd.testing.assert_frame_equal(out, frame)


def test_pronosticos_pasados_prefiere_el_historial_real(tmp_path):
    t = pd.Timestamp("2026-12-05", tz="UTC")
    fila = {"model": "lgbm_meteo", "run_date": date(2026, 12, 3), "target_date": date(2026, 12, 5),
            "horizon": 2, "start_utc": t, "yhat_p10": 0.0, "yhat_p90": 1.0}  # fmt: skip
    pd.DataFrame([{**fila, "yhat": 1.0}]).to_parquet(tmp_path / "backtest_predictions.parquet")
    pd.DataFrame([{**fila, "yhat": 2.0}, {**fila, "model": "otro", "yhat": 9.0}]).to_parquet(
        tmp_path / "forecast_history.parquet"
    )
    p = banda.pronosticos_pasados(tmp_path, "lgbm_meteo")
    assert len(p) == 1 and p["yhat"].iloc[0] == pytest.approx(2.0) and p["origen"].iloc[0] == "real"
