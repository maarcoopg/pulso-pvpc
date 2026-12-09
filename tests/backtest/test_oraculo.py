"""Ahorro frente al oráculo: casos sintéticos."""

from __future__ import annotations

import numpy as np
import pandas as pd

from pulso.backtest import oraculo


def _preds(dia: str, y, yhat, model="lgbm_meteo", h=2) -> pd.DataFrame:
    t = oraculo.horas_del_dia(pd.Timestamp(dia).date())
    return pd.DataFrame({"model": model, "horizon": h, "start_utc": t, "y": y, "yhat": yhat})


def test_pronostico_perfecto_captura_todo():
    y = 100 + 50 * np.sin(np.arange(24) / 24 * 2 * np.pi)
    res = oraculo.resumir(oraculo.evaluar(_preds("2026-12-01", y, y + 7)))
    assert np.allclose(res["captura"], 1.0)
    assert res["acierto"].eq(1.0).all()


def test_pronostico_invertido_pierde():
    y = np.arange(24, dtype=float)
    res = oraculo.resumir(oraculo.evaluar(_preds("2026-12-01", y, -y), ))
    assert (res["captura"] < 0).all()


def test_cambio_de_hora_y_dias_incompletos():
    oct25 = _preds("2026-10-25", np.arange(25.0), np.arange(25.0))
    mar29 = _preds("2026-03-29", np.arange(23.0), np.arange(23.0))
    roto = _preds("2026-12-02", np.arange(24.0), np.arange(24.0)).drop(index=5)
    dias = oraculo.evaluar(pd.concat([oct25, mar29, roto]))
    assert sorted({str(d) for d in dias["dia"]}) == ["2026-03-29", "2026-10-25"]
    assert len(oraculo.horas_del_dia(pd.Timestamp("2026-10-25").date())) == 25


def test_bloque_y_solape():
    r = oraculo.bloques_del_dia(np.array([5, 1, 1, 5, 0, 0.0]), np.array([5, 1, 1, 5, 9, 9.0]), 2)
    assert (r["elegido"], r["oraculo"], r["acierto"], r["solape"]) == (1.0, 0.0, False, 0.0)
    assert oraculo.bloques_del_dia(np.ones(3), np.ones(3), 6) is None


def test_precio_plano_sin_captura_no_rompe_la_web(tmp_path):
    import json

    from pulso.site import build

    dias = oraculo.evaluar(_preds("2026-12-01", np.full(24, 80.0), np.arange(24.0)))
    res = oraculo.resumir(dias)
    assert res["captura"].isna().all()
    js = oraculo.resumen_json(res, dias)
    assert js["titular"]["3"]["captura"] is None
    (tmp_path / "ahorro_oraculo.json").write_text(json.dumps(js), encoding="utf-8")
    avisos: list[str] = []
    assert build._oraculo(tmp_path, avisos) is None and not avisos  # la vista se omite
