"""Rivales de referencia: valores esperados y regla de días de 23/25 horas."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from pulso.config import MARKET_TZ
from pulso.models.base import PREDICTION_COLUMNS, Forecaster
from pulso.models.baselines import Lag7Weekly, PersistenceLastDay, local_day_hours
from tests.models.synthetic import cutoff_for, spot_frame, value, view

HORIZONS = range(2, 8)


@pytest.fixture(scope="module")
def spot() -> pd.DataFrame:
    return spot_frame()


def _predict(model, spot, run_date, horizons=HORIZONS, at="14:00"):
    cutoff = cutoff_for(run_date, at)
    return model.predict(view(spot, cutoff), run_date, cutoff, horizons)


def _day(pred: pd.DataFrame, target: date) -> pd.DataFrame:
    return pred[pred["target_date"] == target].reset_index(drop=True)


@pytest.mark.parametrize("model", [Lag7Weekly(), PersistenceLastDay()])
def test_cumple_contrato(model, spot):
    assert isinstance(model, Forecaster)
    run = date(2025, 2, 10)
    model.fit(view(spot, cutoff_for(run)), cutoff_for(run))  # no-op
    pred = _predict(model, spot, run)
    assert list(pred.columns) == list(PREDICTION_COLUMNS)
    assert len(pred) == 6 * 24
    assert sorted(pred["horizon"].unique()) == list(HORIZONS)
    assert pred["yhat"].notna().all()
    assert (pred["start_local"].dt.tz_convert("UTC") == pred["start_utc"]).all()
    assert str(pred["start_local"].dt.tz) == "Europe/Madrid"


def test_lag7_mismo_dia_hora_de_hace_7_dias(spot):
    run = date(2025, 2, 10)
    pred = _predict(Lag7Weekly(), spot, run)
    for h in HORIZONS:
        target = run + timedelta(days=h)
        day = _day(pred, target)
        expected = [value(target - timedelta(days=7), hh) for hh in range(24)]
        assert day["yhat"].tolist() == expected
        assert (day["horizon"] == h).all()


def test_persistencia_usa_d_mas_1_si_ya_esta_publicado(spot):
    run = date(2025, 2, 10)
    model = PersistenceLastDay()
    cutoff = cutoff_for(run)
    last, _ = model.last_complete_day(view(spot, cutoff))
    assert last == run + timedelta(days=1)
    pred = _predict(model, spot, run)
    for h in HORIZONS:
        day = _day(pred, run + timedelta(days=h))
        assert day["yhat"].tolist() == [value(last, hh) for hh in range(24)]


def test_persistencia_usa_d_si_d_mas_1_no_esta_publicado(spot):
    run = date(2025, 2, 10)
    pred = _predict(PersistenceLastDay(), spot, run, at="12:00")  # OMIE publica a las 13:00
    day = _day(pred, run + timedelta(days=2))
    assert day["yhat"].tolist() == [value(run, hh) for hh in range(24)]


def test_persistencia_salta_un_ultimo_dia_incompleto(spot):
    run = date(2025, 2, 10)
    cutoff = cutoff_for(run)
    v = view(spot, cutoff)
    d1_10h = pd.Timestamp(f"{run + timedelta(days=1)} 10:00").tz_localize(MARKET_TZ)
    v["spot_hourly"] = v["spot_hourly"][v["spot_hourly"]["start_utc"] != d1_10h]
    pred = PersistenceLastDay().predict(v, run, cutoff, [2])
    assert pred["yhat"].tolist() == [value(run, hh) for hh in range(24)]


def test_lag7_retrocede_otra_semana_si_falta_el_dia_origen(spot):
    run = date(2025, 2, 10)
    target = run + timedelta(days=2)
    source = target - timedelta(days=7)
    cutoff = cutoff_for(run)
    v = view(spot, cutoff)
    local_day = v["spot_hourly"]["start_utc"].dt.tz_convert(MARKET_TZ).dt.date
    v["spot_hourly"] = v["spot_hourly"][local_day != source]
    pred = Lag7Weekly().predict(v, run, cutoff, [2])
    assert pred["yhat"].tolist() == [value(target - timedelta(days=14), hh) for hh in range(24)]


# --- Cambios de hora --------------------------------------------------------------------
SPRING = date(2025, 3, 30)  # 23 h: de 02:00 se salta a 03:00
FALL = date(2025, 10, 26)  # 25 h: la 02:00 se repite


def test_local_day_hours_23_24_25():
    assert len(local_day_hours(SPRING)) == 23
    assert len(local_day_hours(FALL)) == 25
    assert len(local_day_hours(date(2025, 6, 1))) == 24


@pytest.mark.parametrize("model", [Lag7Weekly(), PersistenceLastDay()])
def test_objetivo_de_23_horas_no_tiene_las_2(model, spot):
    run = SPRING - timedelta(days=2)
    pred = _day(_predict(model, spot, run, horizons=[2]), SPRING)
    assert len(pred) == 23
    assert 2 not in set(pred["start_local"].dt.hour)
    assert pred["start_utc"].is_unique


@pytest.mark.parametrize("model", [Lag7Weekly(), PersistenceLastDay()])
def test_objetivo_de_25_horas_repite_valor_en_las_2(model, spot):
    run = FALL - timedelta(days=2)
    pred = _day(_predict(model, spot, run, horizons=[2]), FALL)
    assert len(pred) == 25
    assert pred["start_utc"].is_unique
    twos = pred[pred["start_local"].dt.hour == 2]
    assert len(twos) == 2
    assert twos["yhat"].nunique() == 1


def test_lag7_origen_de_23_horas_rellena_las_2_con_media_de_1_y_3(spot):
    target = SPRING + timedelta(days=7)
    pred = _day(_predict(Lag7Weekly(), spot, target - timedelta(days=2), horizons=[2]), target)
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour[2] == (value(SPRING, 1) + value(SPRING, 3)) / 2
    assert by_hour[3] == value(SPRING, 3)


def test_lag7_origen_de_25_horas_promedia_las_dos_2(spot):
    target = FALL + timedelta(days=7)
    pred = _day(_predict(Lag7Weekly(), spot, target - timedelta(days=2), horizons=[2]), target)
    assert len(pred) == 24
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour[2] == value(FALL, 2) + 0.25  # media de x.0 y x.5
    assert by_hour[3] == value(FALL, 3)


def test_persistencia_con_ultimo_dia_de_25_horas(spot):
    run = FALL - timedelta(days=1)  # a las 14:00 del 25-oct ya está publicado el 26-oct
    pred = _predict(PersistenceLastDay(), spot, run, horizons=[2])
    assert len(pred) == 24
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour[2] == value(FALL, 2) + 0.25
    assert by_hour[23] == value(FALL, 23)


def test_persistencia_con_ultimo_dia_de_23_horas(spot):
    run = SPRING - timedelta(days=1)
    pred = _predict(PersistenceLastDay(), spot, run, horizons=[2])
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour[2] == (value(SPRING, 1) + value(SPRING, 3)) / 2


def _drop_instants(spot: pd.DataFrame, day: date, hour: int, which: list[int]) -> pd.DataFrame:
    """Quita de ``spot`` los instantes ``which`` (0 = primera, 1 = segunda) de esa hora local."""
    local = spot["start_utc"].dt.tz_convert(MARKET_TZ)
    hits = spot.index[(local.dt.date == day) & (local.dt.hour == hour)]
    return spot.drop(hits[which]).reset_index(drop=True)


def test_lag7_objetivo_de_23_horas_no_exige_las_2_del_origen(spot):
    """Regresión: origen 23-mar sin 02:00 y objetivo 30-mar (23 h) no debe fallar."""
    source = SPRING - timedelta(days=7)
    holed = _drop_instants(spot, source, 2, [0])
    pred = _day(_predict(Lag7Weekly(), holed, SPRING - timedelta(days=2), horizons=[2]), SPRING)
    assert len(pred) == 23
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour.tolist() == [value(source, hh) for hh in range(24) if hh != 2]


@pytest.mark.parametrize("which", [[0], [1]])
def test_lag7_origen_de_25_horas_sin_una_de_las_2_usa_la_semana_anterior(spot, which):
    """Regresión: falta una de las dos 02:00 de octubre: no se acepta la media de la otra."""
    target = FALL + timedelta(days=7)
    holed = _drop_instants(spot, FALL, 2, which)
    pred = _day(_predict(Lag7Weekly(), holed, target - timedelta(days=2), horizons=[2]), target)
    by_hour = pred.set_index(pred["start_local"].dt.hour)["yhat"]
    assert by_hour[2] == value(FALL - timedelta(days=7), 2)
    assert by_hour[3] == value(FALL, 3)


def test_lag7_recorta_la_vista_sin_cambiar_resultados(spot):
    """El recorte de rendimiento da lo mismo que pasar solo las semanas necesarias."""
    run = date(2025, 9, 15)
    cutoff = cutoff_for(run)
    full = view(spot, cutoff)
    start = spot["start_utc"].dt.tz_convert(MARKET_TZ).dt.date
    window = spot[start >= run - timedelta(days=7 * 8)]
    short = view(window, cutoff)
    pd.testing.assert_frame_equal(
        Lag7Weekly().predict(full, run, cutoff, HORIZONS),
        Lag7Weekly().predict(short, run, cutoff, HORIZONS),
    )
