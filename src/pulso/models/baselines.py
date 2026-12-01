"""Rivales de referencia ("tontos") contra los que se mide cualquier modelo.

- ``Lag7Weekly`` (*tonto flojo*): mismo día-hora local de la semana anterior.
- ``PersistenceLastDay`` (*tonto listo*): misma hora local del último día completo publicado
  en la vista (a las 14:00 de D suele ser D+1). El skill titular se mide contra este.

Ambos trabajan con la hora de reloj de Madrid (0..23), no con instantes UTC, para que el
patrón diario no se desplace una hora al cruzar un cambio de hora.

Regla para días de 23 y 25 horas (documentada y probada en ``tests/models``):

- **Día origen de 25 h** (octubre): la hora 02:00 aparece dos veces; se usa la media de ambas.
  Si falta cualquiera de los dos instantes UTC, la 02:00 queda nula (actúa el respaldo).
- **Día origen de 23 h** (marzo): la hora 02:00 no existe; se rellena con la media de las
  01:00 y las 03:00 de ese mismo día.
- **Día objetivo de 25 h**: las dos 02:00 reciben el mismo valor (el de la 02:00 de origen).
- **Día objetivo de 23 h**: simplemente no hay 02:00 que predecir (y por tanto no se exige
  la 02:00 del día origen).

Los modelos confían en el contrato de ``base.py``: el motor ya les entrega la vista filtrada
por ``published_utc <= cutoff_utc``, así que aquí no se vuelve a filtrar (el test anti-fuga
comprueba al motor, no a los modelos).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np
import pandas as pd

from pulso.config import MARKET_TZ
from pulso.models.base import PREDICTION_COLUMNS, DataBundle

SPOT_DATASET = "spot_hourly"
SPOT_TARGET = "price_es"
#: Semanas hacia atrás que ``Lag7Weekly`` explora si falta el día de hace 7 días.
MAX_WEEKS_BACK = 8
#: Días recientes en los que ``PersistenceLastDay`` busca el último día completo.
PERSISTENCE_LOOKBACK_DAYS = 14

_DST_GAP_HOUR = 2  # hora de reloj que falta en el día de 23 h y se repite en el de 25 h


def local_day_hours(day: date) -> pd.DatetimeIndex:
    """Inicios (en UTC) de las horas locales de ``day``: 23, 24 o 25 elementos."""
    start = pd.Timestamp(day).tz_localize(MARKET_TZ)
    end = pd.Timestamp(day + timedelta(days=1)).tz_localize(MARKET_TZ)
    return pd.date_range(start, end, freq="h", inclusive="left").tz_convert("UTC")


def _local_series(
    view: pd.DataFrame, target: str, first_day: date | None = None, last_day: date | None = None
) -> pd.DataFrame:
    """``start_utc``, ``local_date``, ``hour`` (reloj de Madrid) y ``value``, sin nulos.

    ``first_day``/``last_day`` (días locales, inclusive) recortan la vista *antes* de la
    conversión horaria, que es lo caro: así el coste no crece con el histórico. Solo se
    quitan filas, nunca se añaden, así que la regla anti-fuga de la vista se conserva.
    """
    start = pd.to_datetime(view["start_utc"], utc=True)
    keep = pd.Series(True, index=view.index)
    if first_day is not None:
        keep &= start >= local_day_hours(first_day)[0]
    if last_day is not None:
        keep &= start < local_day_hours(last_day + timedelta(days=1))[0]
    if not keep.all():
        view, start = view[keep], start[keep]
    local = start.dt.tz_convert(MARKET_TZ)
    out = pd.DataFrame({
        "start_utc": start.to_numpy(),
        "local_date": local.dt.date.to_numpy(),
        "hour": local.dt.hour.to_numpy(),
        "value": pd.to_numeric(view[target], errors="coerce").to_numpy(dtype=float),
    })
    return out.dropna(subset=["value"])


def wall_clock_profile(day_rows: pd.DataFrame, day: date) -> pd.Series:
    """Perfil 0..23 por hora de reloj de un día local, aplicando la regla de cambio de hora.

    ``day_rows`` tiene columnas ``start_utc``, ``hour`` y ``value`` de ese día. Una hora de
    reloj solo vale si están todos sus instantes UTC (las dos 02:00 del día de 25 h); si falta
    alguno queda en NaN (dato no disponible) para que actúe el respaldo.
    """
    expected = local_day_hours(day)
    present = day_rows[day_rows["start_utc"].isin(expected)].drop_duplicates("start_utc")
    profile = present.groupby("hour")["value"].mean().reindex(range(24))
    expected_hours = np.asarray(expected.tz_convert(MARKET_TZ).hour)
    needed = np.bincount(expected_hours, minlength=24)
    got = np.bincount(present["hour"].to_numpy(dtype=int), minlength=24)
    profile[got < needed] = np.nan
    existing = set(expected_hours.tolist())
    if _DST_GAP_HOUR not in existing:  # día de 23 h: la 02:00 no existe
        profile[_DST_GAP_HOUR] = profile[[_DST_GAP_HOUR - 1, _DST_GAP_HOUR + 1]].mean(
            skipna=False
        )
    return profile


def _complete(profile: pd.Series, hours: Sequence[int] = range(24)) -> bool:
    """¿Tiene ``profile`` valor en todas las ``hours`` de reloj pedidas?"""
    return bool(profile.reindex(list(hours)).notna().all())


def _target_hours(day: date) -> list[int]:
    """Horas de reloj que hay que predecir en ``day`` (sin la 02:00 en el día de 23 h)."""
    return sorted(set(local_day_hours(day).tz_convert(MARKET_TZ).hour))


def _frame(target_day: date, horizon: int, profile: pd.Series) -> pd.DataFrame:
    hours = local_day_hours(target_day)
    local = hours.tz_convert(MARKET_TZ)
    return pd.DataFrame({
        "start_utc": hours,
        "start_local": local,
        "target_date": target_day,
        "horizon": horizon,
        "yhat": profile.reindex(local.hour).to_numpy(dtype=float),
    })


def _assemble(parts: list[pd.DataFrame]) -> pd.DataFrame:
    if not parts:
        return pd.DataFrame(columns=list(PREDICTION_COLUMNS))
    return pd.concat(parts, ignore_index=True)[list(PREDICTION_COLUMNS)]


class Lag7Weekly:
    """Tonto flojo: precio del mismo día-hora local de hace 7 días.

    Para D+2..D+7 el día origen (D-5..D) siempre está publicado a las 14:00 de D. Si aun así
    faltara alguna hora, se toma de la semana anterior (hasta ``MAX_WEEKS_BACK``).
    """

    def __init__(self, dataset: str = SPOT_DATASET, target: str = SPOT_TARGET) -> None:
        self.name = "lag7_weekly"
        self.dataset = dataset
        self.target = target

    def fit(self, data: DataBundle, cutoff_utc: pd.Timestamp) -> None:
        """Sin entrenamiento."""

    def predict(
        self,
        data: DataBundle,
        run_date: date,
        cutoff_utc: pd.Timestamp,
        horizons: Sequence[int],
    ) -> pd.DataFrame:
        horizons = list(horizons)
        if not horizons:
            return _assemble([])
        first = run_date + timedelta(days=min(horizons) - 7 * MAX_WEEKS_BACK)
        last = run_date + timedelta(days=max(horizons) - 7)
        rows = _local_series(data[self.dataset], self.target, first, last)
        by_day = {d: g for d, g in rows.groupby("local_date")}
        parts = []
        for h in horizons:
            target_day = run_date + timedelta(days=h)
            needed = _target_hours(target_day)
            profile = pd.Series(np.nan, index=range(24))
            for weeks in range(1, MAX_WEEKS_BACK + 1):
                source = target_day - timedelta(days=7 * weeks)
                if source in by_day:
                    profile = profile.fillna(wall_clock_profile(by_day[source], source))
                if _complete(profile, needed):
                    break
            if not _complete(profile, needed):
                msg = f"{self.name}: sin datos de semanas anteriores para {target_day}"
                raise ValueError(msg)
            parts.append(_frame(target_day, h, profile))
        return _assemble(parts)


class PersistenceLastDay:
    """Tonto listo: misma hora local del último día completo publicado en la vista.

    "Completo" = todas sus horas locales presentes (23, 24 o 25). A las 14:00 de D suele ser
    D+1; si OMIE se retrasa, el día D. Se usa el mismo perfil para todos los horizontes.
    """

    def __init__(self, dataset: str = SPOT_DATASET, target: str = SPOT_TARGET) -> None:
        self.name = "persistence_last_day"
        self.dataset = dataset
        self.target = target

    def fit(self, data: DataBundle, cutoff_utc: pd.Timestamp) -> None:
        """Sin entrenamiento."""

    def last_complete_day(self, data: DataBundle) -> tuple[date, pd.Series]:
        """Último día local con todas sus horas y su perfil 0..23 por hora de reloj."""
        view = data[self.dataset]
        if view.empty:
            raise ValueError(f"{self.name}: vista {self.dataset} vacía")
        start = pd.to_datetime(view["start_utc"], utc=True)
        recent = view[start >= start.max() - pd.Timedelta(days=PERSISTENCE_LOOKBACK_DAYS)]
        rows = _local_series(recent, self.target)
        for day, group in sorted(rows.groupby("local_date"), key=lambda kv: kv[0], reverse=True):
            if not local_day_hours(day).isin(group["start_utc"]).all():
                continue
            profile = wall_clock_profile(group, day)
            if _complete(profile):
                return day, profile
        msg = f"{self.name}: ningún día completo en los últimos {PERSISTENCE_LOOKBACK_DAYS} días"
        raise ValueError(msg)

    def predict(
        self,
        data: DataBundle,
        run_date: date,
        cutoff_utc: pd.Timestamp,
        horizons: Sequence[int],
    ) -> pd.DataFrame:
        _, profile = self.last_complete_day(data)
        parts = [
            _frame(run_date + timedelta(days=h), h, profile) for h in horizons
        ]
        return _assemble(parts)
