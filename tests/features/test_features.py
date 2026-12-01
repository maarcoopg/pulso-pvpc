from datetime import date
from time import perf_counter

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal

from pulso.features import build_prediction_features, build_training_table
from pulso.ingest.meta import OMIE_PUBLICATION_LOCAL, day_ahead_publication, demand_publication


def bundle(start="2024-01-01", end="2024-11-10"):
    utc = pd.Series(
        pd.date_range(
            pd.Timestamp(start, tz="Europe/Madrid"),
            pd.Timestamp(end, tz="Europe/Madrid"),
            freq="h",
            inclusive="left",
        ).tz_convert("UTC")
    )
    spot = pd.DataFrame(
        {
            "start_utc": utc,
            "price_es": np.arange(len(utc), dtype=float),
            "published_utc": day_ahead_publication(utc, OMIE_PUBLICATION_LOCAL),
        }
    )
    demand = pd.DataFrame(
        {
            "start_utc": utc,
            "demand_mw": np.arange(len(utc), dtype=float),
            "published_utc": demand_publication(utc),
        }
    )
    return {"spot_hourly": spot, "redata_demand": demand}


@pytest.mark.parametrize("run,count", [("2024-03-29", 23), ("2024-10-25", 25)])
def test_equivalence_dst_and_asof(run, count):
    data = bundle()
    cutoff = pd.Timestamp(run, tz="Europe/Madrid") + pd.Timedelta(hours=14)
    training = build_training_table(data, [run], [2])
    visible = {k: v[v.published_utc <= cutoff] for k, v in data.items()}
    prediction = build_prediction_features(visible, run, cutoff, [2])
    assert len(training) == count
    assert_frame_equal(training.drop(columns="y"), prediction)
    assert all(
        pd.api.types.is_numeric_dtype(prediction[c]) for c in prediction if c.startswith("f_")
    )
    poisoned = {k: v.copy() for k, v in data.items()}
    for key, value in (("spot_hourly", "price_es"), ("redata_demand", "demand_mw")):
        poisoned[key].loc[poisoned[key].published_utc > cutoff, value] = -999999
    assert_frame_equal(prediction, build_prediction_features(poisoned, run, cutoff, [2]))


def test_delay_labels_and_missing_data():
    data = bundle()
    run = date(2024, 2, 1)
    cutoff = pd.Timestamp("2024-02-01 14:00", tz="Europe/Madrid")
    visible = {k: v[v.published_utc <= cutoff] for k, v in data.items()}
    assert build_training_table(visible, [run], [2]).empty
    result = build_prediction_features(data, run, cutoff, [2])
    demand = visible["redata_demand"].iloc[-24:]
    assert result.f_demand_last_day.tolist() == demand.demand_mw.tolist()
    # A late hour makes that entire latest price day unavailable.
    spot = data["spot_hourly"].copy()
    latest = spot.start_utc.dt.tz_convert("Europe/Madrid").dt.date == date(2024, 2, 2)
    spot.loc[spot[latest].index[-1], "published_utc"] = cutoff + pd.Timedelta(hours=1)
    late = build_prediction_features({"spot_hourly": spot}, run, cutoff, [2])
    previous = spot[spot.start_utc.dt.tz_convert("Europe/Madrid").dt.date == run]
    assert late.f_price_last_day.tolist() == previous.price_es.tolist()
    assert late.f_demand_last_day.isna().all()


def test_calendar_and_lag_values():
    data = bundle()
    result = build_prediction_features(data, "2024-03-27", pd.Timestamp("2024-03-27 13:00Z"), [2])
    assert result.f_holiday.eq(1).all()  # Good Friday
    source = data["spot_hourly"]
    expected = source[source.start_utc.dt.tz_convert("Europe/Madrid").dt.date == date(2024, 3, 22)]
    assert result.f_price_lag7.tolist() == expected.price_es.tolist()


def test_long_training_performance():
    data = bundle("2021-01-01", "2026-12-02")
    start = perf_counter()
    table = build_training_table(data, pd.date_range("2021-01-01", "2026-11-24"), range(2, 8))
    elapsed = perf_counter() - start
    assert len(table) > 300000
    assert elapsed < 60, f"Training table took {elapsed:.2f}s"
    print(f"\nTraining table: {len(table)} rows in {elapsed:.2f}s")


def test_original_cutoffs_in_batch_and_late_old_day():
    data = bundle()
    spot = data["spot_hourly"]
    late = spot.start_utc.dt.tz_convert("Europe/Madrid").dt.date == date(2024, 2, 1)
    spot.loc[late, "published_utc"] = pd.Timestamp("2024-02-05 13:00Z")
    runs = ["2024-02-03", "2024-02-06"]
    batch = build_training_table(data, runs, [2, 7])
    for run in runs:
        cutoff = (pd.Timestamp(run) + pd.Timedelta(hours=14)).tz_localize("Europe/Madrid")
        visible = {k: v[v.published_utc <= cutoff] for k, v in data.items()}
        prediction = build_prediction_features(visible, run, cutoff, [2, 7])
        trained = batch[batch.run_date == pd.Timestamp(run).date()].drop(columns="y")
        assert_frame_equal(trained.reset_index(drop=True), prediction)
        days = visible["spot_hourly"].start_utc.dt.tz_convert("Europe/Madrid").dt.date
        latest = sorted(days.unique())[-7:]
        expected = visible["spot_hourly"].loc[days.isin(latest), "price_es"].mean()
        assert prediction.f_price_mean_7d.eq(expected).all()


def test_empty_runs_have_same_feature_schema():
    data = bundle()
    empty = build_training_table(data, [], [2])
    full = build_training_table(data, ["2024-02-01"], [2])
    assert empty.empty
    assert list(empty.columns) == list(full.columns)


@pytest.mark.parametrize("run", ["2024-02-01", "2024-07-01"])
@pytest.mark.parametrize("seconds,visible", [(0, True), (1, False)])
def test_custom_cutoff_publication_boundary(run, seconds, visible):
    day = pd.Timestamp(run)
    data = bundle(str(day.date()), str((day + pd.Timedelta(days=4)).date()))
    cutoff = (day + pd.Timedelta(hours=9, minutes=30)).tz_localize("Europe/Madrid")
    for frame in data.values():
        frame["published_utc"] = cutoff + pd.Timedelta(seconds=seconds)
    training = build_training_table(data, [run], [2], run_time_local="09:30")
    prediction = build_prediction_features(data, run, horizons=[2], run_time_local="09:30")
    assert_frame_equal(training.drop(columns="y"), prediction)
    for column in ("f_price_last_day", "f_price_mean_7d", "f_demand_last_day"):
        assert prediction[column].notna().all() if visible else prediction[column].isna().all()


@pytest.mark.parametrize(
    "target,thursday,transferred,holiday,eve,bridge",
    [
        ("2024-03-27", 0, 0, 0, 1, 0),
        ("2024-03-28", 1, 0, 1, 1, 0),
        ("2024-03-29", 0, 0, 1, 0, 0),
        ("2023-01-02", 0, 1, 1, 0, 0),
        ("2023-01-01", 0, 0, 1, 1, 0),
        ("2023-08-14", 0, 0, 0, 1, 1),
        ("2023-10-13", 0, 0, 0, 0, 1),
        ("2023-10-11", 0, 0, 0, 1, 0),
        ("2023-10-16", 0, 0, 0, 0, 0),
    ],
)
def test_holidays_bridges_and_eves(target, thursday, transferred, holiday, eve, bridge):
    run = pd.Timestamp(target) - pd.Timedelta(days=2)
    result = build_prediction_features({}, run, horizons=[2])
    for column, expected in (
        ("f_jueves_santo", thursday),
        ("f_festivo_trasladado", transferred),
        ("f_holiday", holiday),
        ("f_holiday_eve", eve),
        ("f_bridge", bridge),
    ):
        assert result[column].eq(expected).all()
