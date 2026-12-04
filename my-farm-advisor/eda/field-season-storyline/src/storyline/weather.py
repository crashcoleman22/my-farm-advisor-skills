"""Seasonal weather preparation and growing-degree-day accumulation.

The storyline panels share one seasonal window per field-year. Weather comes
from the runtime NASA POWER daily CSV:

    <field>/weather/daily_weather.csv

GDD uses the corn/soybean standard base 10 C with a 30 C upper cap and a 10 C
lower floor::

    gdd = max(((min(T2M_MAX, 30) + max(T2M_MIN, 10)) / 2) - 10, 0)

That differs slightly from the legacy mean-method helper (which uses
``(T2M_MAX + T2M_MIN) / 2`` without a cap) and is the documented storyline
default.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

GDD_BASE_C = 10.0
GDD_CAP_C = 30.0
GDD_FLOOR_C = 10.0
SEASON_START_MONTH = 3
SEASON_START_DAY = 1
SEASON_END_MONTH = 11
SEASON_END_DAY = 30

WEATHER_COLUMNS = ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR")


@dataclass(frozen=True)
class SeasonalWeather:
    """One field-year of daily weather restricted to the seasonal window."""

    year: int
    frame: pd.DataFrame

    @property
    def gdd_total(self) -> float:
        if self.frame.empty:
            return 0.0
        return float(self.frame["gdd_cumulative"].iloc[-1])

    @property
    def precip_total_mm(self) -> float:
        if self.frame.empty:
            return 0.0
        return float(self.frame["PRECTOTCORR"].sum())


def season_bounds(year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return the inclusive seasonal window for ``year`` (1 Mar - 30 Nov)."""

    return (
        pd.Timestamp(year=year, month=SEASON_START_MONTH, day=SEASON_START_DAY),
        pd.Timestamp(year=year, month=SEASON_END_MONTH, day=SEASON_END_DAY),
    )


def load_daily_weather(path: Path) -> pd.DataFrame:
    """Load the field daily weather CSV and normalize its date column."""

    frame = pd.read_csv(path)
    missing = [column for column in WEATHER_COLUMNS if column not in frame.columns]
    if missing:
        raise ValueError(f"Weather CSV missing required columns: {', '.join(missing)}")
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
    frame["year"] = frame["date"].dt.year
    return frame


def daily_gdd(
    tmax: np.ndarray,
    tmin: np.ndarray,
    *,
    base_c: float = GDD_BASE_C,
    cap_c: float = GDD_CAP_C,
    floor_c: float = GDD_FLOOR_C,
) -> np.ndarray:
    """Compute daily GDD with an upper cap and lower floor."""

    tmax = np.asarray(tmax, dtype="float64")
    tmin = np.asarray(tmin, dtype="float64")
    capped_max = np.minimum(tmax, cap_c)
    floored_min = np.maximum(tmin, floor_c)
    return np.maximum(((capped_max + floored_min) / 2.0) - base_c, 0.0)


def prepare_season(weather: pd.DataFrame, year: int) -> SeasonalWeather:
    """Slice a year to the shared seasonal window and add daily/cumulative GDD."""

    start, end = season_bounds(year)
    frame = weather[(weather["date"] >= start) & (weather["date"] <= end)].copy()
    frame = frame.sort_values("date").reset_index(drop=True)
    if frame.empty:
        return SeasonalWeather(year=year, frame=frame)
    frame["gdd"] = daily_gdd(frame["T2M_MAX"], frame["T2M_MIN"])
    frame["gdd_cumulative"] = frame["gdd"].cumsum()
    return SeasonalWeather(year=year, frame=frame)


def frost_days(season: SeasonalWeather) -> pd.DataFrame:
    """Days whose minimum temperature is at or below 0 C."""

    frame = season.frame
    return frame[frame["T2M_MIN"] <= 0.0]


def heat_days(season: SeasonalWeather, threshold_c: float = 35.0) -> pd.DataFrame:
    """Days whose maximum temperature reaches ``threshold_c``."""

    frame = season.frame
    return frame[frame["T2M_MAX"] >= threshold_c]
