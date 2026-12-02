"""Open-Meteo Previous Runs, preserving every lead for downstream availability selection."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pandas as pd

from pulso import config
from pulso.ingest import http

log = logging.getLogger(__name__)
CHUNK_DAYS = 90


def _chunks(start: date, end: date) -> Iterator[tuple[date, date]]:
    while start <= end:
        stop = min(start + timedelta(days=CHUNK_DAYS - 1), end)
        yield start, stop
        start = stop + timedelta(days=1)


def parse_hourly(payload: dict[str, Any], point: str) -> pd.DataFrame:
    """Convert hourly arrays to UTC long format, dropping only wholly null rows."""
    hourly = payload["hourly"]
    timestamps = pd.to_datetime(hourly["time"], utc=True)
    frames = []
    for lead in range(1, config.METEO_MAX_LEAD_DAYS + 1):
        frame = pd.DataFrame({"start_utc": timestamps})
        frame["point"] = pd.Series(point, index=frame.index, dtype="str")
        frame["lead_days"] = pd.Series(lead, index=frame.index, dtype="int8")
        for variable in config.METEO_VARIABLES:
            frame[variable] = pd.Series(
                hourly[f"{variable}_previous_day{lead}"], dtype="float64"
            ).to_numpy()
        frames.append(frame.dropna(subset=list(config.METEO_VARIABLES), how="all"))
    return pd.concat(frames, ignore_index=True).sort_values(
        ["start_utc", "point", "lead_days"], ignore_index=True
    )


def download_range(start: date, end: date) -> pd.DataFrame:
    """Download all configured points and leads in inclusive 90-day chunks."""
    frames = []
    variables = [
        f"{variable}_previous_day{lead}"
        for variable in config.METEO_VARIABLES
        for lead in range(1, config.METEO_MAX_LEAD_DAYS + 1)
    ]
    for point, (latitude, longitude, _) in config.METEO_POINTS.items():
        for first, last in _chunks(start, end):
            log.info("Open-Meteo %s: %s..%s", point, first, last)
            response = http.get(config.OPENMETEO_PREVIOUS_RUNS_URL, params={
                "latitude": latitude,
                "longitude": longitude,
                "models": config.METEO_MODEL,
                "hourly": ",".join(variables),
                "timezone": "UTC",
                "start_date": first.isoformat(),
                "end_date": last.isoformat(),
            })
            response.raise_for_status()
            frames.append(parse_hourly(response.json(), point))
    if not frames:
        return parse_hourly({"hourly": {"time": [], **{v: [] for v in variables}}}, "")
    return pd.concat(frames, ignore_index=True).sort_values(
        ["start_utc", "point", "lead_days"], ignore_index=True
    )
