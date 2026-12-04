"""Seasonal weather preparation in American agronomic units.

The runtime NASA POWER daily CSV is metric. This module converts it to the
storyline's reporting units (Fahrenheit, inches) and computes seasonal
Fahrenheit growing degree units (GDU) from 1 March.

GDU uses the modified corn standard, base 50 F and cap 86 F, with a 50 F lower
floor::

    gdu = max(((min(T2M_MAX_F, 86) + max(T2M_MIN_F, 50)) / 2) - 50, 0)

That is the exact Fahrenheit-equivalent of the metric base 10 C / cap 30 C /
floor 10 C calculation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .units import (
    GDD_BASE_F,
    GDD_CAP_F,
    GDD_FLOOR_F,
    c_to_f,
    daily_gdd_fahrenheit,
    mm_to_inches,
)

SEASON_START_MONTH = 3
SEASON_START_DAY = 1
SEASON_END_MONTH = 11
SEASON_END_DAY = 30

WEATHER_COLUMNS = ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR")
MONTH_LABELS = {
    3: "Mar",
    4: "Apr",
    5: "May",
    6: "Jun",
    7: "Jul",
    8: "Aug",
    9: "Sep",
    10: "Oct",
    11: "Nov",
}


@dataclass(frozen=True)
class SeasonalWeather:
    """One field-year of daily weather restricted to the seasonal window."""

    year: int
    frame: pd.DataFrame

    @property
    def gdd_total_f(self) -> float:
        if self.frame.empty:
            return 0.0
        return float(self.frame["gdu_f_cumulative"].iloc[-1])

    @property
    def precip_total_in(self) -> float:
        if self.frame.empty:
            return 0.0
        return float(self.frame["precip_in"].sum())

    def monthly_precip_in(self) -> dict[str, float]:
        if self.frame.empty:
            return {}
        grouped = self.frame.groupby(self.frame["date"].dt.month)["precip_in"].sum()
        return {
            MONTH_LABELS.get(int(month), str(month)): float(value)
            for month, value in grouped.items()
        }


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
    base_c: float = 10.0,
    cap_c: float = 30.0,
    floor_c: float = 10.0,
) -> np.ndarray:
    """Legacy metric GDD helper, retained for equivalence checks."""

    tmax = np.asarray(tmax, dtype="float64")
    tmin = np.asarray(tmin, dtype="float64")
    capped_max = np.minimum(tmax, cap_c)
    floored_min = np.maximum(tmin, floor_c)
    return np.maximum(((capped_max + floored_min) / 2.0) - base_c, 0.0)


def prepare_season(weather: pd.DataFrame, year: int) -> SeasonalWeather:
    """Slice a year to the shared window and add Fahrenheit/inch/GDU columns."""

    start, end = season_bounds(year)
    frame = weather[(weather["date"] >= start) & (weather["date"] <= end)].copy()
    frame = frame.sort_values("date").reset_index(drop=True)
    if frame.empty:
        return SeasonalWeather(year=year, frame=frame)
    frame["temp_mean_f"] = c_to_f(frame["T2M"])
    frame["temp_max_f"] = c_to_f(frame["T2M_MAX"])
    frame["temp_min_f"] = c_to_f(frame["T2M_MIN"])
    frame["precip_in"] = mm_to_inches(frame["PRECTOTCORR"])
    frame["gdu_f"] = daily_gdd_fahrenheit(frame["temp_max_f"], frame["temp_min_f"])
    frame["gdu_f_cumulative"] = frame["gdu_f"].cumsum()
    return SeasonalWeather(year=year, frame=frame)


def frost_days(season: SeasonalWeather, threshold_f: float = 32.0) -> pd.DataFrame:
    """Days whose minimum temperature is at or below ``threshold_f``."""

    frame = season.frame
    return frame[frame["temp_min_f"] <= threshold_f]


def freeze_days(season: SeasonalWeather, threshold_f: float = 28.0) -> pd.DataFrame:
    """Days whose minimum temperature is at or below ``threshold_f``."""

    frame = season.frame
    return frame[frame["temp_min_f"] <= threshold_f]


def heat_days_90(season: SeasonalWeather) -> pd.DataFrame:
    return season.frame[season.frame["temp_max_f"] >= 90.0]


def heat_days_95(season: SeasonalWeather) -> pd.DataFrame:
    return season.frame[season.frame["temp_max_f"] >= 95.0]
