"""Parseo y descarga de OMIE: HTML de 'no publicado', cuartos de hora y cambios de hora."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from pulso.ingest import omie
from tests.conftest import FIXTURES, FakeResponse

UTC = "UTC"


# (fichero, periodos, resolución en min, horas del día local, inicio del día en UTC)
CASES = [
    ("marginalpdbc_20210328.1", 23, 60, 23, "2021-03-27 23:00"),  # cambio a verano, horario
    ("marginalpdbc_20211031.1", 25, 60, 25, "2021-10-30 22:00"),  # cambio a invierno, horario
    ("marginalpdbc_20250930.1", 24, 60, 24, "2025-09-29 22:00"),  # último día horario
    ("marginalpdbc_20251001.1", 96, 15, 24, "2025-09-30 22:00"),  # primer día en 15 min
    ("marginalpdbc_20251026.1", 100, 15, 25, "2025-10-25 22:00"),  # invierno, 15 min
    ("marginalpdbc_20260329.1", 92, 15, 23, "2026-03-28 23:00"),  # verano, 15 min
]


@pytest.mark.parametrize(("name", "n_periods", "resolution", "hours", "first_utc"), CASES)
def test_parse_periods_resolution_and_utc(fixture_text, name, n_periods, resolution, hours,
                                          first_utc):
    df = omie.parse_marginalpdbc(fixture_text(name))

    assert len(df) == n_periods
    assert (df["resolution_min"] == resolution).all()
    assert str(df["start_utc"].dt.tz) == UTC
    assert df["start_utc"].iloc[0] == pd.Timestamp(first_utc, tz=UTC)
    # Periodos equiespaciados y sin huecos: el día dura exactamente `hours` horas reales.
    steps = df["start_utc"].diff().dropna().unique()
    assert list(steps) == [pd.Timedelta(minutes=resolution)]
    day_end = df["start_utc"].iloc[-1] + pd.Timedelta(minutes=resolution)
    assert day_end - df["start_utc"].iloc[0] == pd.Timedelta(hours=hours)


@pytest.mark.parametrize(("name", "n_periods", "resolution", "hours", "first_utc"), CASES)
def test_to_hourly_gives_one_row_per_real_hour(fixture_text, name, n_periods, resolution, hours,
                                               first_utc):
    hourly = omie.to_hourly(omie.parse_marginalpdbc(fixture_text(name)))

    assert len(hourly) == hours
    assert hourly["start_utc"].is_unique
    assert (hourly["n_periods"] == 60 // resolution).all()


def test_quarter_hours_are_averaged_into_the_hour(fixture_text):
    native = omie.parse_marginalpdbc(fixture_text("marginalpdbc_20251001.1"))
    hourly = omie.to_hourly(native)

    expected = native["price_es"].iloc[:4].mean()
    assert hourly["price_es"].iloc[0] == pytest.approx(expected, abs=1e-4)


def test_transition_to_quarter_hours_is_contiguous(fixture_text):
    """El 30-sep-2025 (horario) y el 1-oct-2025 (15 min) encajan sin hueco ni solape."""
    a = omie.to_hourly(omie.parse_marginalpdbc(fixture_text("marginalpdbc_20250930.1")))
    b = omie.to_hourly(omie.parse_marginalpdbc(fixture_text("marginalpdbc_20251001.1")))
    assert b["start_utc"].iloc[0] - a["start_utc"].iloc[-1] == pd.Timedelta(hours=1)


def test_spain_price_is_last_column(fixture_text):
    """Formato: año;mes;día;periodo;precio_PT;precio_ES. Comprobamos con una línea conocida."""
    text = "MARGINALPDBC;\n2021;03;28;1;10.00;47.41;\n" + "\n".join(
        f"2021;03;28;{p};1;1;" for p in range(2, 24)
    ) + "\n*\n"
    df = omie.parse_marginalpdbc(text)
    assert df["price_es"].iloc[0] == 47.41
    assert df["price_pt"].iloc[0] == 10.00


# --------------------------------------------------------------- día no publicado (HTML)


@pytest.mark.parametrize("name", ["omie_not_published.html", "omie_redirect.html"])
def test_html_is_detected_as_not_published(fixture_text, name):
    html = fixture_text(name)
    assert omie.looks_like_html(html)
    with pytest.raises(omie.OmieNotPublishedError):
        omie.parse_marginalpdbc(html)


def test_real_file_is_not_html(fixture_text):
    assert not omie.looks_like_html(fixture_text("marginalpdbc_20251001.1"))


@pytest.mark.parametrize("status", [200, 404])
def test_fetch_day_html_response_raises_not_published(monkeypatch, status):
    """OMIE puede devolver HTML con 200 o con 404: en ambos casos es 'no publicado'."""
    html = (FIXTURES / "omie_not_published.html").read_bytes()
    monkeypatch.setattr(omie.http, "get", lambda *a, **k: FakeResponse(html, status))
    with pytest.raises(omie.OmieNotPublishedError):
        omie.fetch_day(date(2026, 12, 15))


def test_fetch_day_ok(monkeypatch):
    content = (FIXTURES / "marginalpdbc_20251026.1").read_bytes()
    monkeypatch.setattr(omie.http, "get", lambda *a, **k: FakeResponse(content))
    assert len(omie.fetch_day(date(2025, 10, 26))) == 100


def test_fetch_day_rejects_file_of_another_day(monkeypatch):
    content = (FIXTURES / "marginalpdbc_20251026.1").read_bytes()
    monkeypatch.setattr(omie.http, "get", lambda *a, **k: FakeResponse(content))
    with pytest.raises(omie.OmieFormatError):
        omie.fetch_day(date(2025, 10, 27))


# --------------------------------------------------------------- formatos inválidos


@pytest.mark.parametrize(
    "text",
    [
        "2021;03;28;1;1;1;\n*",  # sin cabecera
        "MARGINALPDBC;\n*",  # sin datos
        "MARGINALPDBC;\n2021;01;01;1;1;1;\n2021;01;01;3;1;1;\n*",  # periodo saltado
        "MARGINALPDBC;\n2021;01;01;1;1;1;\n2021;01;02;2;1;1;\n*",  # mezcla de días
        "MARGINALPDBC;\n2021;01;01;1;abc;1;\n*",  # no numérico
    ],
)
def test_invalid_formats_raise(text):
    with pytest.raises(omie.OmieFormatError):
        omie.parse_marginalpdbc(text)


def test_24_periods_on_a_25_hour_day_is_rejected():
    """Si OMIE mandara 24 periodos en un día de 25 h, no hay forma honesta de ubicarlos."""
    text = "MARGINALPDBC;\n" + "\n".join(f"2021;10;31;{p};1;1;" for p in range(1, 25)) + "\n*"
    with pytest.raises(omie.OmieFormatError):
        omie.parse_marginalpdbc(text)


# --------------------------------------------------------------- zip anual y rangos


def _zip_with(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_year_archive_uses_latest_version():
    v1 = (FIXTURES / "marginalpdbc_20210328.1").read_bytes()
    v2 = v1.replace(b"2021;03;28;1;47.41;47.41;", b"2021;03;28;1;99.0;99.0;")
    content = _zip_with({"marginalpdbc_20210328.1": v1, "marginalpdbc_20210328.2": v2,
                         "marginalpdbc_20211031.1":
                         (FIXTURES / "marginalpdbc_20211031.1").read_bytes()})
    df = omie.parse_year_archive(content)
    assert df["delivery_date"].nunique() == 2
    assert df.loc[df["period"].eq(1) & df["delivery_date"].eq(date(2021, 3, 28)),
                  "price_es"].item() == 99.0


def test_download_range_records_missing_days(monkeypatch):
    def fake_fetch_day(day):
        if day == date(2025, 10, 26):
            raise omie.OmieNotPublishedError("html")
        return omie.parse_marginalpdbc((FIXTURES / f"marginalpdbc_{day:%Y%m%d}.1")
                                       .read_text("latin-1"))

    monkeypatch.setattr(omie, "fetch_year_archive", lambda year: None)
    monkeypatch.setattr(omie, "fetch_day", fake_fetch_day)
    result = omie.download_range(date(2025, 9, 30), date(2025, 10, 1), workers=2)
    assert len(result.data) == 24 + 96
    assert result.missing_days == []

    result = omie.download_range(date(2025, 10, 26), date(2025, 10, 26))
    assert result.data.empty
    assert result.missing_days == [date(2025, 10, 26)]


@pytest.mark.network
def test_live_omie_known_day():
    df = omie.fetch_day(date(2025, 10, 26))
    assert len(df) == 100


def test_fetch_day_falls_back_to_republished_version(monkeypatch):
    """OMIE retira la .1 cuando republica un día corregido como .2/.3."""
    html = (FIXTURES / "omie_not_published.html").read_bytes()
    content = (FIXTURES / "marginalpdbc_20251026.1").read_bytes()
    asked: list[str] = []

    def fake_get(url, params, **kwargs):
        asked.append(params["filename"])
        ok = params["filename"].endswith(".3")
        return FakeResponse(content if ok else html, 200 if ok else 404)

    monkeypatch.setattr(omie.http, "get", fake_get)
    assert len(omie.fetch_day(date(2025, 10, 26))) == 100
    assert asked == [f"marginalpdbc_20251026.{v}" for v in (1, 2, 3)]
