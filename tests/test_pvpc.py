"""Calendario 2.0TD, ajuste robusto y frontera de publicación PVPC."""

import numpy as np
import pandas as pd
import pytest

from pulso.pvpc import estimate_pvpc, fit_pvpc, tariff_period


@pytest.mark.parametrize("hour,period", [
    (0, "P3"), (7, "P3"), (8, "P2"), (9, "P2"), (10, "P1"), (13, "P1"),
    (14, "P2"), (17, "P2"), (18, "P1"), (21, "P1"), (22, "P2"), (23, "P2"),
])
@pytest.mark.parametrize("day", ["2026-01-13", "2026-07-14"])
def test_weekday_boundaries(day, hour, period):
    stamp = pd.Timestamp(day, tz="Europe/Madrid") + pd.Timedelta(hours=hour)
    assert tariff_period(stamp.tz_convert("UTC")) == period


@pytest.mark.parametrize("day,count", [
    ("2026-03-29", 23), ("2026-10-25", 25), ("2026-07-18", 24),
    ("2026-01-06", 24), ("2026-04-03", 24), ("2026-12-08", 24),
])
def test_dst_weekends_and_national_holidays(day, count):
    start = pd.Timestamp(day, tz="Europe/Madrid")
    hours = pd.date_range(start, start + pd.DateOffset(days=1), inclusive="left", freq="h")
    assert len(hours) == count
    assert {tariff_period(h) for h in hours.tz_convert("UTC")} == {"P3"}


def test_regional_proxies_are_not_national():
    assert tariff_period(pd.Timestamp("2026-04-02 10:00", tz="Europe/Madrid")) == "P1"
    assert tariff_period(pd.Timestamp("2026-11-02 10:00", tz="Europe/Madrid")) == "P1"


@pytest.fixture
def history():
    hours = pd.date_range("2026-05-01", "2026-06-03", freq="h", tz="UTC").as_unit("ns")
    x = 50 + 30 * np.sin(np.arange(len(hours)))
    spot = pd.DataFrame({"start_utc": hours, "published_utc": hours - pd.Timedelta(days=1),
                         "price_es": x})
    pvpc = spot.drop(columns="price_es").assign(pvpc_eur_mwh=60 + 0.6 * x)
    return pvpc, spot


def test_as_of_excludes_unpublished_and_old_data(history):
    pvpc, spot = history
    cutoff = pd.Timestamp("2026-06-01 13:00Z")
    expected = fit_pvpc(pvpc, spot, cutoff)
    changed = pvpc.copy()
    changed.loc[changed.published_utc.gt(cutoff), "pvpc_eur_mwh"] = 1e9
    changed.loc[changed.start_utc.lt("2026-05-04"), "pvpc_eur_mwh"] = -1e9
    assert fit_pvpc(changed, spot, cutoff) == expected
    # Publication exactly at cutoff is included; one nanosecond later is excluded.
    row = changed.index[changed.start_utc.eq("2026-06-01 13:00Z")][0]
    changed.loc[row, "published_utc"] = cutoff + pd.Timedelta(nanoseconds=1)
    changed.loc[row, "pvpc_eur_mwh"] = 1e9
    excluded = fit_pvpc(changed, spot, cutoff)
    changed.loc[row, "published_utc"] = cutoff
    assert fit_pvpc(changed, spot, cutoff) != excluded
    for coef in expected.values():
        assert coef["a"] == pytest.approx(60, abs=1e-4)
        assert coef["b"] == pytest.approx(0.6, abs=1e-4)


def test_quantiles_positive_slope_and_missing_data(history):
    pvpc, spot = history
    coefs = fit_pvpc(pvpc, spot, pd.Timestamp("2026-06-01 13:00Z"))
    frame = spot.rename(columns={"price_es": "yhat"}).assign(yhat_p10=-100, yhat_p90=300)
    result = estimate_pvpc(frame, coefs)
    assert result.pvpc_p10.le(result.pvpc_eur_mwh).all()
    assert result.pvpc_eur_mwh.le(result.pvpc_p90).all()
    coefs["P1"]["b"] = -1
    with pytest.raises(ValueError, match="b > 0"):
        estimate_pvpc(frame, coefs)
    with pytest.raises(ValueError, match="insuficientes"):
        fit_pvpc(pvpc[pvpc.start_utc.eq("2026-06-01 12:00Z")], spot,
                 pd.Timestamp("2026-06-01 13:00Z"))


def test_huber_resists_outlier(history):
    pvpc, spot = history
    pvpc.loc[pvpc.start_utc.eq("2026-05-20 10:00Z"), "pvpc_eur_mwh"] += 10000
    coefs = fit_pvpc(pvpc, spot, pd.Timestamp("2026-06-01 13:00Z"))
    assert coefs["P1"]["b"] == pytest.approx(0.6, abs=0.02)
