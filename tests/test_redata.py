"""Parseo de REData: PVPC y demanda en UTC, tramos de petición y respuesta 'sin datos'."""

from __future__ import annotations

import itertools
import json
from datetime import date, timedelta

import pandas as pd
import pytest

from pulso.ingest import redata
from tests.conftest import FakeResponse


def test_pvpc_dst_day_has_25_hours_in_utc(fixture_text):
    payload = json.loads(fixture_text("redata_pvpc_20261025.json"))
    df = redata.parse_series(payload, "PVPC", "pvpc_eur_mwh")

    assert len(df) == 25
    assert df["start_utc"].iloc[0] == pd.Timestamp("2026-10-24 22:00", tz="UTC")
    assert df["start_utc"].is_unique and df["start_utc"].is_monotonic_increasing
    assert df["pvpc_eur_mwh"].iloc[0] == 261.99


def test_subhourly_series_is_averaged_to_hour(fixture_text):
    """El spot de REData viene en cuartos: el parser lo agrega a 25 horas igualmente."""
    payload = json.loads(fixture_text("redata_pvpc_20261025.json"))
    df = redata.parse_series(payload, "Precio mercado spot", "spot")
    assert len(df) == 25


def test_demand(fixture_text):
    payload = json.loads(fixture_text("redata_demand_20261025.json"))
    df = redata.parse_series(payload, "Demanda", "demand_mw")
    assert len(df) == 25
    assert df["demand_mw"].between(10_000, 50_000).all()


def test_missing_series_returns_empty():
    assert redata.parse_series({}, "PVPC", "x").empty


def test_no_data_response_is_empty(monkeypatch, fixture_text):
    body = fixture_text("redata_no_data.json")
    monkeypatch.setattr(redata.http, "get", lambda *a, **k: FakeResponse(body, 502))
    monkeypatch.setattr(redata, "PAUSE_S", 0)
    assert redata.fetch_demand(date(2026, 11, 30), date(2026, 12, 1)).empty


def test_other_api_errors_raise(monkeypatch):
    body = json.dumps({"errors": [{"description": "Petición fuera de rango. Límite: 744."}]})
    monkeypatch.setattr(redata.http, "get", lambda *a, **k: FakeResponse(body, 400))
    with pytest.raises(redata.RedataError):
        redata.fetch_pvpc(date(2026, 1, 1), date(2026, 1, 2))


def test_chunks_cover_range_within_api_limit():
    start, end = date(2021, 1, 1), date(2021, 12, 31)
    chunks = list(redata._chunks(start, end))
    assert chunks[0][0] == start and chunks[-1][1] == end
    for (_, b), (c, _) in itertools.pairwise(chunks):
        assert c == b + timedelta(days=1)
    # 15 días x 25 h como máximo = 375 valores < 744 permitidos por petición.
    assert all((b - a).days + 1 <= redata.CHUNK_DAYS for a, b in chunks)


@pytest.fixture
def generation_api(monkeypatch, fixture_text):
    payload = json.loads(fixture_text("redata_generation_20261024.json"))
    calls = []

    def get(url, params):
        calls.append((url, params))
        return FakeResponse(json.dumps(payload))

    monkeypatch.setattr(redata.http, "get", get)
    monkeypatch.setattr(redata, "PAUSE_S", 0)
    monkeypatch.setattr(redata.meta, "utc_now", lambda: pd.Timestamp("2026-12-01", tz="UTC"))
    return payload, calls


def test_generation_parsing_dst_and_publication(generation_api):
    from pulso import config

    df = redata.fetch_generation(date(2026, 10, 24), date(2026, 10, 27))
    assert list(df.columns) == [
        "start_utc", "wind_mwh", "solar_pv_mwh", "solar_thermal_mwh", *redata.meta.META_COLUMNS,
    ]
    assert df.wind_mwh.tolist() == [124547.52, 192834.01, 93613.72, 121305.55]
    assert df.solar_pv_mwh.tolist() == [161330.04, 136068.56, 187389.02, 157798.43]
    assert df.solar_thermal_mwh.tolist() == [10232.22, 12531.62, 12681.14, 5560.34]
    assert df.start_utc.tolist() == list(pd.to_datetime([
        "2026-10-23T22:00Z", "2026-10-24T22:00Z", "2026-10-25T23:00Z", "2026-10-26T23:00Z",
    ]))
    assert df.start_utc.diff().iloc[2] == pd.Timedelta(hours=25)
    for row in df.itertuples():
        publication_day = row.start_local.date() + timedelta(
            days=config.GENERATION_PUBLICATION_LAG_DAYS
        )
        expected = pd.Timestamp(publication_day, tz=config.MARKET_TZ).tz_convert("UTC")
        assert row.published_utc == expected
        assert row.published_estimated
    _, calls = generation_api
    assert calls == [(f"{redata.REDATA_BASE_URL}/generacion/estructura-generacion", {
        "start_date": "2026-10-24T00:00", "end_date": "2026-10-27T23:59",
        "time_trunc": "day", "geo_trunc": "electric_system", "geo_limit": "peninsular",
        "geo_ids": config.REDATA_PENINSULAR_GEO_ID,
    })]


def test_generation_missing_technology_is_nan(generation_api):
    payload, _ = generation_api
    payload["included"] = [
        item for item in payload["included"]
        if item["attributes"]["title"] != "Solar térmica"
    ]
    df = redata.fetch_generation(date(2026, 10, 24), date(2026, 10, 27))
    assert len(df) == 4
    assert df.solar_thermal_mwh.isna().all()
    assert df.wind_mwh.notna().all()


def test_generation_chunks_and_empty_schema(generation_api):
    payload, calls = generation_api
    payload.clear()
    start, end = date(2024, 1, 1), date(2026, 1, 1)
    df = redata.fetch_generation(start, end)
    assert df.empty
    assert "solar_thermal_mwh" in df.columns
    assert set(redata.meta.META_COLUMNS) <= set(df.columns)
    bounds = [(date.fromisoformat(p["start_date"][:10]),
               date.fromisoformat(p["end_date"][:10])) for _, p in calls]
    assert len(bounds) == 3
    assert bounds[0][0] == start and bounds[-1][1] == end
    assert all((b - a).days < 365 for a, b in bounds)
    assert all(c == b + timedelta(days=1) for (_, b), (c, _) in itertools.pairwise(bounds))
