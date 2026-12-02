"""Numeric features at each original publication cutoff.

Training labels come from the supplied (fit-cutoff-filtered) bundle. Missing labels
are excluded. Features always use the historical run cutoff, never label availability.
Complete source days are available only when all their hours have been published.
Seven-day summaries use the seven latest complete delivery days available at the
cutoff (the mean gives equal weight to each day). Duplicate/revised source hours
are rejected explicitly. Holiday proxies include Maundy Thursday and Monday
substitutions of Sunday national holidays; they are not regional calendars;
bridge means a working Monday/Friday adjoining a Tuesday/Thursday holiday.

Optional weather block (bundle key "meteo", Open-Meteo Previous Runs in long format):
for a cutoff c the latest usable model init is floor_6h(c - METEO_AVAILABILITY_LAG_H);
each target hour T takes the smallest lead N in 1..7 with floor_6h(T) - N days <= that
init (else NaN, typically late D+7 hours). Values are regional means by point role.
Without "meteo" no f_meteo_* column is produced and the table is unchanged.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, time, timedelta

import numpy as np
import pandas as pd
from dateutil.easter import easter

from pulso.config import (
    MARKET_TZ,
    METEO_AVAILABILITY_LAG_H,
    METEO_MAX_LEAD_DAYS,
    METEO_POINTS,
    METEO_START,
    METEO_VARIABLES,
)
from pulso.models.baselines import local_day_hours


class _DefaultRunTime(str):
    """Distinguish an omitted schedule from an explicit 14:00 override."""


_DEFAULT_RUN_TIME = _DefaultRunTime("14:00")
METEO_PREFIX = "f_meteo_"
# feature suffix -> (point role in METEO_POINTS, variable)
_METEO_ROLES = {
    "wind": ("viento", "wind_speed_100m"),
    "solar": ("sol", "shortwave_radiation"),
    "temp": ("temperatura", "temperature_2m"),
}
_H6 = pd.Timedelta(hours=6).value
_DAY = pd.Timedelta(days=1).value
_run_time_local = ContextVar("feature_run_time_local", default="14:00")


@contextmanager
def feature_run_time(run_time_local):
    """Scope the backtest schedule to legacy model calls without changing their API."""
    token = _run_time_local.set(run_time_local)
    try:
        yield
    finally:
        _run_time_local.reset(token)


def _run_cutoffs(runs, run_time_local):
    if run_time_local is _DEFAULT_RUN_TIME:
        run_time_local = _run_time_local.get()
    clock = time.fromisoformat(run_time_local)
    if clock.tzinfo is not None:
        raise ValueError("run_time_local must be a local time without timezone")
    offset = pd.Timedelta(
        hours=clock.hour,
        minutes=clock.minute,
        seconds=clock.second,
        microseconds=clock.microsecond,
    )
    return (runs + offset).tz_localize(MARKET_TZ).tz_convert("UTC")


def _days(frame, value):
    if frame is None or frame.empty:
        return pd.DataFrame()
    rows = frame[["start_utc", "published_utc", value]].copy()
    for col in ("start_utc", "published_utc"):
        if rows[col].isna().any() or any(pd.Timestamp(x).tzinfo is None for x in rows[col]):
            raise ValueError(f"{col}: timestamps must be timezone aware and non-null")
        rows[col] = pd.to_datetime(rows[col], utc=True)
    if not rows.start_utc.eq(rows.start_utc.dt.floor("h")).all():
        raise ValueError("Source timestamps must be hourly starts")
    if rows.start_utc.duplicated().any():
        raise ValueError("Duplicate source hours are not supported")
    local = rows.start_utc.dt.tz_convert(MARKET_TZ)
    rows["day"] = local.dt.tz_localize(None).dt.normalize()
    rows["hour"] = local.dt.hour
    rows[value] = pd.to_numeric(rows[value], errors="coerce")
    rows = rows[np.isfinite(rows[value])]
    grouped = rows.groupby("day")
    daily = grouped.agg(
        published_utc=("published_utc", "max"),
        count=(value, "size"),
        mean=(value, "mean"),
        min=(value, "min"),
        max=(value, "max"),
    )
    bounds = pd.DatetimeIndex(daily.index)
    expected = (
        (bounds + pd.Timedelta(days=1)).tz_localize(MARKET_TZ).tz_convert("UTC")
        - bounds.tz_localize(MARKET_TZ).tz_convert("UTC")
    ) / pd.Timedelta(hours=1)
    daily = daily[daily["count"].to_numpy() == expected]
    profile = rows.pivot_table(index="day", columns="hour", values=value, aggfunc="mean")
    profile = profile.reindex(columns=range(24))
    # Only complete 23-hour days can lack hour 02.
    profile[2] = profile[2].fillna((profile[1] + profile[3]) / 2)
    return daily.join(profile).sort_index()


def _lookup(daily, days, cutoffs, columns):
    """Vectorized as-of lookup, keyed by local source date."""
    if daily.empty:
        return np.full((len(days), len(columns)), np.nan)
    left = pd.DataFrame(
        {
            "day": pd.to_datetime(days),
            "cutoff": pd.to_datetime(cutoffs, utc=True),
            "order": np.arange(len(days)),
        }
    )
    right = daily.reset_index()[["day", "published_utc", *columns]]
    left["day"] = left["day"].astype("datetime64[ns]")
    right["day"] = right["day"].astype("datetime64[ns]")
    left["cutoff"] = left["cutoff"].dt.as_unit("ns")
    right["published_utc"] = right["published_utc"].dt.as_unit("ns")
    joined = pd.merge_asof(
        left.sort_values("cutoff"),
        right.sort_values("published_utc"),
        left_on="cutoff",
        right_on="published_utc",
        by="day",
    )
    return joined.sort_values("order")[columns].to_numpy(dtype=float)


def _build(data, runs, horizons, cutoffs):
    runs = pd.DatetimeIndex(pd.to_datetime(list(runs))).normalize()
    horizons = tuple(horizons)
    if not horizons or any(not isinstance(h, (int, np.integer)) or h < 2 for h in horizons):
        raise ValueError("Horizons must be integers >= 2")
    if len(set(horizons)) != len(horizons) or runs.duplicated().any():
        raise ValueError("Duplicate runs or horizons")
    parts = []
    # Calendar expansion only; no per-run data views.
    for i, run in enumerate(runs):
        for h in horizons:
            day = run.date() + timedelta(days=int(h))
            utc = local_day_hours(day).as_unit("ns")
            parts.append(
                pd.DataFrame(
                    {
                        "run_date": run.date(),
                        "horizon": h,
                        "start_utc": utc,
                        "start_local": utc.tz_convert(MARKET_TZ),
                        "target_date": day,
                        "_run": i,
                    }
                )
            )
    if not parts:
        # Preserve feature dtypes/schema even for an empty training interval.
        return _build(
            {k: v for k, v in data.items() if k == "meteo"},
            [date(2000, 1, 1)],
            horizons,
            pd.DatetimeIndex([pd.Timestamp("2000-01-01 13:00Z")]),
        ).iloc[:0]
    out = pd.concat(parts, ignore_index=True)
    local = out.start_local
    out["f_hour"] = local.dt.hour
    out["f_weekday"] = local.dt.day_of_week
    out["f_month"] = local.dt.month
    angle = 2 * np.pi * (local.dt.day_of_year - 1) / np.where(local.dt.is_leap_year, 366, 365)
    out["f_doy_sin"], out["f_doy_cos"] = np.sin(angle), np.cos(angle)
    calendar = {
        date(year, month, day)
        for year in range(local.dt.year.min() - 1, local.dt.year.max() + 2)
        for month, day in (
            (1, 1),
            (1, 6),
            (5, 1),
            (8, 15),
            (10, 12),
            (11, 1),
            (12, 6),
            (12, 8),
            (12, 25),
        )
    }
    calendar.update(
        easter(year) - timedelta(days=2)
        for year in range(local.dt.year.min() - 1, local.dt.year.max() + 2)
    )
    maundy_thursdays = {
        easter(year) - timedelta(days=3)
        for year in range(local.dt.year.min() - 1, local.dt.year.max() + 2)
    }
    transferred = {day + timedelta(days=1) for day in calendar if day.weekday() == 6}
    out["f_jueves_santo"] = out.target_date.isin(maundy_thursdays).astype(int)
    out["f_festivo_trasladado"] = out.target_date.isin(transferred).astype(int)
    calendar.update(maundy_thursdays | transferred)
    days = pd.to_datetime(out.target_date)
    out["f_holiday"] = out.target_date.isin(calendar).astype(int)
    tomorrow = (days + pd.Timedelta(days=1)).dt.date.isin(calendar)
    yesterday = (days - pd.Timedelta(days=1)).dt.date.isin(calendar)
    out["f_holiday_eve"] = tomorrow.astype(int)
    out["f_bridge"] = (
        (out.f_weekday < 5)
        & ~out.f_holiday.astype(bool)
        & (((out.f_weekday == 0) & tomorrow) | ((out.f_weekday == 4) & yesterday))
    ).astype(int)
    out["f_horizon"] = out.horizon
    ri = out._run.to_numpy()
    hours = out.f_hour.to_numpy()
    row_cutoffs = cutoffs.take(ri)
    for dataset, value, prefix in (
        ("spot_hourly", "price_es", "price"),
        ("redata_demand", "demand_mw", "demand"),
    ):
        daily = _days(data.get(dataset), value)
        last = np.full(len(runs), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
        stats = np.full((len(runs), 3), np.nan)
        profiles = np.full((len(runs), 24), np.nan)
        if not daily.empty:
            # Select the seven latest delivery days actually published at each cutoff.
            visible = (
                daily.published_utc.dt.as_unit("ns").array.asi8[None, :]
                <= cutoffs.as_unit("ns").asi8[:, None]
            )
            ranks = np.cumsum(visible[:, ::-1], axis=1)[:, ::-1]
            selected = visible & (ranks <= 7)
            available = visible.any(axis=1)
            idx = np.where(visible, np.arange(len(daily)), -1).max(axis=1)
            last[available] = daily.index.to_numpy()[idx[available]]
            weights = selected.astype(float)
            count = weights.sum(axis=1)
            stats[:, 0] = np.divide(
                weights @ daily["mean"].to_numpy(),
                count,
                out=np.full(len(runs), np.nan),
                where=count > 0,
            )
            stats[:, 1] = np.where(selected, daily["min"].to_numpy(), np.inf).min(axis=1)
            stats[:, 2] = np.where(selected, daily["max"].to_numpy(), -np.inf).max(axis=1)
            stats[~available] = np.nan
            profiles = np.divide(
                weights @ daily[list(range(24))].to_numpy(),
                count[:, None],
                out=np.full((len(runs), 24), np.nan),
                where=count[:, None] > 0,
            )
        # NaT source keys cannot match any publication.
        last = pd.DatetimeIndex(last).fillna(pd.Timestamp("1900-01-01"))
        values = _lookup(daily, last, cutoffs, list(range(24)))
        out[f"f_{prefix}_last_day"] = values[ri, hours]
        out[f"f_{prefix}_mean_7d"] = stats[ri, 0]
        if prefix == "price":
            out["f_price_min_7d"], out["f_price_max_7d"] = stats[ri, 1], stats[ri, 2]
            out["f_price_profile_7d"] = profiles[ri, hours]
            for lag in (7, 14):
                values = _lookup(daily, days - pd.Timedelta(days=lag), row_cutoffs, list(range(24)))
                out[f"f_price_lag{lag}"] = values[np.arange(len(out)), hours]
    meteo = data.get("meteo")
    if meteo is not None and not meteo.empty:
        _add_meteo(out, meteo, row_cutoffs)
    return out.drop(columns="_run")


def _meteo_utc(frame):
    """Validated hourly UTC starts (int64 ns) and integer leads of a meteo frame."""
    missing = {"start_utc", "point", "lead_days"} - set(frame.columns)
    if missing:
        raise ValueError(f"meteo: missing columns {sorted(missing)}")
    stamps = frame.start_utc
    if stamps.isna().any() or any(pd.Timestamp(x).tzinfo is None for x in stamps):
        raise ValueError("meteo.start_utc: timestamps must be timezone aware and non-null")
    start = pd.to_datetime(frame.start_utc, utc=True).dt.as_unit("ns")
    if not start.eq(start.dt.floor("h")).all():
        raise ValueError("meteo: timestamps must be hourly starts")
    lead = pd.to_numeric(frame.lead_days, errors="raise").to_numpy()
    if not np.isin(lead, np.arange(1, METEO_MAX_LEAD_DAYS + 1)).all():
        raise ValueError(f"meteo: lead_days must be integers in 1..{METEO_MAX_LEAD_DAYS}")
    return start.array.asi8, lead.astype(np.int64)


def meteo_init_utc(frame):
    """Model init time of each row (Series): floor_6h(start_utc) - lead_days."""
    start, lead = _meteo_utc(frame)
    return pd.Series(pd.to_datetime(start // _H6 * _H6 - lead * _DAY, utc=True), index=frame.index)


def meteo_publication(frame):
    """Copy with published_utc = model init + availability lag (overwrites any column).

    Lets the backtest engine's ``published_utc <= cutoff`` view apply the same anti-leak
    rule as the features (which still enforce it themselves).
    """
    out = frame.copy()
    if out.empty:
        return out
    out["published_utc"] = meteo_init_utc(out) + pd.Timedelta(hours=METEO_AVAILABILITY_LAG_H)
    return out


def _meteo_table(frame):
    """Regional means by role, indexed by start (seconds) * 8 + lead."""
    start, lead = _meteo_utc(frame)
    rows = pd.DataFrame(
        {"key": start // 10**9 * 8 + lead, "point": frame.point.to_numpy()}
    )
    if rows.duplicated(["key", "point"]).any():
        raise ValueError("Duplicate meteo rows (start_utc, point, lead_days) are not supported")
    roles = {name: role for name, (_, _, role) in METEO_POINTS.items()}
    rows["role"] = rows.point.map(roles)
    for variable in METEO_VARIABLES:
        values = pd.Series(frame.get(variable, np.nan), index=frame.index)
        rows[variable] = pd.to_numeric(values, errors="coerce").to_numpy()
    table = pd.DataFrame(index=pd.Index(np.unique(rows.key), name="key"))
    for suffix, (role, variable) in _METEO_ROLES.items():
        table[suffix] = rows[rows.role.eq(role)].groupby("key")[variable].mean()
    return table


def _add_meteo(out, frame, row_cutoffs):
    table = _meteo_table(frame)
    start = out.start_utc.dt.as_unit("ns").array.asi8
    lag = pd.Timedelta(hours=METEO_AVAILABILITY_LAG_H).value
    latest = (row_cutoffs.as_unit("ns").asi8 - lag) // _H6 * _H6
    # Smallest lead N with T - N days <= latest usable init. Conservative on purpose: the
    # real init is floor_6h(T) - N days (empirical, undocumented), so using T instead of
    # floor_6h(T) leaves a safety margin if Open-Meteo's run mapping differs slightly.
    need = np.maximum(-((latest - start) // _DAY), 1)
    values = np.full((len(out), len(_METEO_ROLES)), np.nan)
    used = np.full(len(out), np.nan)
    for lead in range(1, METEO_MAX_LEAD_DAYS + 1):
        pending = np.flatnonzero(np.isnan(used) & (need <= lead))
        if not len(pending):
            continue
        found = table.reindex(start[pending] // 10**9 * 8 + lead).to_numpy(dtype=float)
        ok = ~np.isnan(found).all(axis=1)
        values[pending[ok]] = found[ok]
        used[pending[ok]] = lead
    early = (pd.to_datetime(out.target_date) < pd.Timestamp(METEO_START)).to_numpy()
    values[early], used[early] = np.nan, np.nan
    for i, suffix in enumerate(_METEO_ROLES):
        out[f"{METEO_PREFIX}{suffix}"] = values[:, i]
    groups = out.groupby(["_run", "horizon"])
    for suffix in ("wind", "solar"):
        column = f"{METEO_PREFIX}{suffix}"
        # Daily mean only when every hour of the target local day has a usable forecast.
        complete = groups[column].transform("count").eq(groups[column].transform("size"))
        out[f"{column}_day"] = groups[column].transform("mean").where(complete)
    out[f"{METEO_PREFIX}lead"] = used


def build_prediction_features(
    data, run_date, cutoff_utc=None, horizons=range(2, 8), *, run_time_local=_DEFAULT_RUN_TIME
):
    """Features at an explicit aware cutoff, or at the scheduled local run time."""
    if cutoff_utc is None:
        cutoff_utc = _run_cutoffs(
            pd.DatetimeIndex([pd.Timestamp(run_date).normalize()]), run_time_local
        )[0]
    cutoff = pd.Timestamp(cutoff_utc)
    if cutoff.tzinfo is None:
        raise ValueError("cutoff_utc must be timezone aware")
    return _build(data, [run_date], horizons, pd.DatetimeIndex([cutoff.tz_convert("UTC")]))


def build_training_table(
    data, run_dates, horizons=range(2, 8), *, run_time_local=_DEFAULT_RUN_TIME
):
    """Historical features plus labels visible in the supplied training bundle.

    Call with a bundle filtered to the fit cutoff. Rows without published labels
    in that bundle are excluded; label publication is NOT the original run cutoff.
    """
    runs = pd.DatetimeIndex(pd.to_datetime(list(run_dates))).normalize()
    cutoffs = _run_cutoffs(runs, run_time_local)
    out = _build(data, runs, horizons, cutoffs)
    actual = data["spot_hourly"][["start_utc", "price_es"]].rename(columns={"price_es": "y"})
    actual = actual.copy()
    actual["start_utc"] = pd.to_datetime(actual.start_utc, utc=True).dt.as_unit("ns")
    if out.empty:
        out["y"] = pd.Series(dtype=float)
        return out
    return (
        out.merge(actual, on="start_utc", how="left", validate="many_to_one")
        .dropna(subset=["y"])
        .reset_index(drop=True)
    )
