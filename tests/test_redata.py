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
