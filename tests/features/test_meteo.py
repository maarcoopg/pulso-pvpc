"""Bloque meteo opcional: regla anti-fuga por corrida, horas DST y ablación limpia."""

from datetime import date

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from pulso.config import METEO_AVAILABILITY_LAG_H, METEO_START
from pulso.features import (
    build_prediction_features,
    build_training_table,
    meteo_init_utc,
    meteo_publication,
)
from pulso.models.lgbm import LightGBMDirect, feature_columns
from tests.features.test_features import bundle

POINTS = {"burgos": "viento", "sevilla": "sol", "madrid": "temperatura"}
HOURS = pd.Timedelta(hours=1)
TRAP = 1e9


def meteo_frame(start="2024-02-15", end="2024-11-10"):
    """Cada fila codifica su corrida: viento = sol = horas desde 1970 del init."""
    utc = pd.date_range(pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"), freq="h")
    parts = []
    for point in POINTS:
        for lead in range(1, 8):
            parts.append(pd.DataFrame({"start_utc": utc, "point": point, "lead_days": lead}))
    frame = pd.concat(parts, ignore_index=True)
    init_hours = (meteo_init_utc(frame) - pd.Timestamp(0, tz="UTC")) / HOURS
    frame["wind_speed_100m"] = init_hours.to_numpy()
    frame["shortwave_radiation"] = init_hours.to_numpy()
    frame["temperature_2m"] = frame.lead_days.astype(float)
    return frame


@pytest.fixture(scope="module")
def data():
    out = bundle()
    out["meteo"] = meteo_publication(meteo_frame())
    return out


def cutoff_of(run):
    return pd.Timestamp(run, tz="Europe/Madrid") + pd.Timedelta(hours=14)


def latest_init(cutoff):
    return (cutoff.tz_convert("UTC") - pd.Timedelta(hours=METEO_AVAILABILITY_LAG_H)).floor("6h")


# 2024-03-29 -> D+2 es el día de 23 h; 2024-10-25 -> D+2 es el día de 25 h.
@pytest.mark.parametrize("run", ["2024-03-29", "2024-06-14", "2024-10-25"])
def test_no_value_from_a_later_init_and_smallest_lead(data, run):
    cutoff = cutoff_of(run)
    features = build_prediction_features(data, run, cutoff)
    latest = latest_init(cutoff)
    used = features.dropna(subset=["f_meteo_wind"])
    init = pd.Timestamp(0, tz="UTC") + used.f_meteo_wind.to_numpy() * HOURS
    assert (init <= latest).all()
    # La corrida coincide con el lead declarado y un lead menor ya no estaría disponible.
    floor6 = used.start_utc.dt.floor("6h")
    lead = pd.to_timedelta(used.f_meteo_lead, unit="D")
    assert (pd.DatetimeIndex(floor6 - lead) == init).all()
    # Regla conservadora: se exige T - N días <= última corrida usable (no floor_6h(T)).
    assert (pd.DatetimeIndex(used.start_utc - lead) <= latest).all()
    smaller_ok = used.start_utc - lead + pd.Timedelta(days=1) <= latest
    assert ((used.f_meteo_lead == 1) | ~smaller_ok).all()
    assert (used.f_meteo_temp == used.f_meteo_lead).all()
    # D+2..D+6 completos; en D+7 solo las primeras horas tienen previsión.
    assert features.loc[features.horizon <= 6, "f_meteo_wind"].notna().all()
    late = features[features.horizon == 7]
    assert late.f_meteo_wind.isna().any() and late.f_meteo_wind_day.isna().all()
    assert features.loc[features.horizon <= 6, "f_meteo_solar_day"].notna().all()
    counts = features.groupby("horizon").size()
    assert counts[2] == {"2024-03-29": 23, "2024-10-25": 25}.get(run, 24)


@pytest.mark.parametrize("run", ["2024-03-29", "2024-10-25"])
def test_traps_in_later_inits_do_not_change_features(data, run):
    cutoff = cutoff_of(run)
    trapped = {k: v.copy() for k, v in data.items()}
    meteo = trapped["meteo"]
    late = meteo_init_utc(meteo) > latest_init(cutoff)
    assert late.any()
    meteo.loc[late.to_numpy(), ["wind_speed_100m", "shortwave_radiation", "temperature_2m"]] = TRAP
    clean = build_prediction_features(data, run, cutoff)
    assert_frame_equal(clean, build_prediction_features(trapped, run, cutoff))
    # La publicación sintética deja fuera exactamente esas corridas en la vista as-of.
    assert (meteo.published_utc > cutoff).to_numpy().tolist() == late.tolist()


def test_training_equals_asof_prediction(data):
    run = "2024-10-25"
    cutoff = cutoff_of(run)
    training = build_training_table(data, [run])
    visible = {k: v[v.published_utc <= cutoff] for k, v in data.items()}
    assert_frame_equal(training.drop(columns="y"), build_prediction_features(visible, run, cutoff))


def test_absent_meteo_keeps_table_and_early_rows_are_nan(data):
    runs = [date(2024, 2, 20), date(2024, 7, 1)]
    with_meteo = build_training_table(data, runs)
    without = build_training_table({k: v for k, v in data.items() if k != "meteo"}, runs)
    assert not any(c.startswith("f_meteo_") for c in without)
    assert_frame_equal(with_meteo[without.columns], without)
    early = with_meteo.target_date < METEO_START
    assert early.any()
    meteo_cols = [c for c in with_meteo if c.startswith("f_meteo_")]
    assert with_meteo.loc[early, meteo_cols].isna().all().all()
    empty = build_training_table(data, [])
    assert list(empty.columns) == list(with_meteo.columns)


def test_lgbm_ignores_meteo_unless_requested(data):
    runs = [d.date() for d in pd.date_range("2024-04-01", "2024-07-31")]
    with_meteo = build_training_table(data, runs, [2, 3])
    without = build_training_table({k: v for k, v in data.items() if k != "meteo"}, runs, [2, 3])
    params = {"n_estimators": 5, "num_leaves": 4, "min_child_samples": 20}

    def fitted(table, **kw):
        model = LightGBMDirect(params, quantiles=False, horizons=[2, 3], n_jobs=1, **kw)
        model.fit_table(table)
        return model

    base, blind = fitted(without), fitted(with_meteo)
    assert blind.features == base.features == feature_columns(without)
    assert_frame_equal(base.predict_table(without), blind.predict_table(with_meteo))
    meteo = fitted(with_meteo, use_meteo=True, name="lgbm_meteo")
    assert {c for c in meteo.features if c.startswith("f_meteo_")} == {
        "f_meteo_wind", "f_meteo_solar", "f_meteo_temp",
        "f_meteo_wind_day", "f_meteo_solar_day", "f_meteo_lead",
    }
    with pytest.raises(ValueError, match="f_meteo_"):
        fitted(without, use_meteo=True)


def test_invalid_meteo_is_rejected(data):
    bad = {**data, "meteo": data["meteo"].assign(lead_days=8)}
    with pytest.raises(ValueError, match="lead_days"):
        build_prediction_features(bad, "2024-06-14", cutoff_of("2024-06-14"))
    dup = {**data, "meteo": pd.concat([data["meteo"].iloc[:2], data["meteo"].iloc[:1]])}
    with pytest.raises(ValueError, match="Duplicate meteo"):
        build_prediction_features(dup, "2024-06-14", cutoff_of("2024-06-14"))
