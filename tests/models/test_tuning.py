"""Tuning: bloques fuera del test, purga por publicación y salida congelada."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from pulso.models import tuning
from tests.models import synthetic_features as sf
from tests.models.synthetic import spot_frame


def test_bloques_por_defecto_fuera_del_test():
    blocks = tuning.blocks()
    assert len(blocks) == 4
    assert len({b["start"].month for b in blocks}) == 4
    for b in blocks:
        assert (b["end"] - b["start"]).days == tuning.BLOCK_DAYS - 1
        assert b["end"] + timedelta(days=7) < tuning.TEST_START
        assert b["refits"] == [b["start"], b["start"] + timedelta(days=28)]


def test_bloque_que_toca_el_test_falla():
    with pytest.raises(ValueError, match="test"):
        tuning.blocks([date(2025, 10, 1)])


def test_rejilla_pequena():
    assert len(tuning.lgbm_grid()) + len(tuning.lasso_grid()) <= tuning.MAX_CONFIGS


def test_train_rows_purga_etiquetas_no_publicadas():
    spot = spot_frame(date(2025, 1, 1), date(2025, 3, 31))
    table = sf.build_table({"spot_hourly": spot},
                           [date(2025, 2, 1) + timedelta(days=i) for i in range(40)], [2, 7])
    published = tuning.label_published(table, spot)
    rows = tuning.train_rows(table, date(2025, 3, 1), None, published)
    assert max(rows["run_date"]) == date(2025, 2, 28)
    # Publicado a las 13:00 del día anterior: como mucho el objetivo 2-mar (corte 1-mar 14:00).
    assert max(rows["target_date"]) == date(2025, 3, 2)
    assert (published[rows.index] <= tuning.cutoff(date(2025, 3, 1))).all()


def test_truncado_antes_del_test():
    spot = spot_frame(date(2025, 11, 1), date(2025, 11, 30))
    cut = tuning.truncate_before_test({"spot_hourly": spot})["spot_hourly"]
    last = pd.to_datetime(cut["start_utc"], utc=True).max().tz_convert("Europe/Madrid")
    assert last.date() == tuning.TEST_START  # D publicado a las 13:00 de D-1


def test_run_tuning_sintetico():
    spot = spot_frame()
    out = tuning.run_tuning(
        {"spot_hourly": spot},
        table_builder=sf.build_table,
        starts=[date(2025, 6, 2)],
        lgbm_configs=[{"n_estimators": 20, "num_leaves": 7, "min_child_samples": 5,
                       "train_window_days": 90}],
        lasso_configs=[{"alpha": 0.01, "asinh_target": False, "train_window_days": 90},
                       {"alpha": 50.0, "asinh_target": False, "train_window_days": 90}],
        log=lambda _msg: None,
    )
    assert out["frozen"] and out["test_start"] == "2025-11-25"
    assert out["lasso_ar"]["params"]["alpha"] == 0.01  # el mejor MAE gana
    assert len(out["lasso_ar"]["candidates"]) == 2
    assert out["lgbm"]["blocks"][0]["mae_by_horizon"].keys() == set(range(2, 8))
    assert out["reference_persistence"]["mae"] > 0
