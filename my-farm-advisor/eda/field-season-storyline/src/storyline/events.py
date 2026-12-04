"""Detect agronomically meaningful seasonal events from daily weather.

All detections operate on the already-converted seasonal frame produced by
``storyline.weather.prepare_season`` (inches and Fahrenheit). Thresholds are
explicit and exposed so the dashboard and tests can reason about them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from .weather import SeasonalWeather

FALL_START_MONTH = 7


@dataclass(frozen=True)
class SeasonalEvent:
    event_type: str
    start_date: str
    end_date: str
    days: int
    measured_value: float
    threshold: float
    unit: str
    label: str
    detail: str = ""

    def to_dict(self) -> dict:
        return {
            "event_type": self.event_type,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "days": self.days,
            "measured_value": round(float(self.measured_value), 4),
            "threshold": round(float(self.threshold), 4),
            "unit": self.unit,
            "label": self.label,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class PrecipitationThresholds:
    heavy_day_in: float = 1.0
    excessive_7day_in: float = 3.0
    low_rain_day_in: float = 0.10
    min_low_rain_days: int = 14
    merge_gap_days: int = 2


@dataclass(frozen=True)
class TemperatureThresholds:
    heat_day_f: float = 90.0
    extreme_heat_day_f: float = 95.0
    heat_wave_min_days: int = 3
    frost_f: float = 32.0
    freeze_f: float = 28.0


@dataclass(frozen=True)
class PrecipitationAnalysis:
    total_in: float
    monthly_totals_in: dict
    heavy_events: list[SeasonalEvent]
    excessive_7day_events: list[SeasonalEvent]
    low_rain_events: list[SeasonalEvent]

    @property
    def events(self) -> list[SeasonalEvent]:
        return (
            list(self.heavy_events)
            + list(self.excessive_7day_events)
            + list(self.low_rain_events)
        )

    @property
    def longest_low_rain_days(self) -> int:
        return max((event.days for event in self.low_rain_events), default=0)

    def to_dict(self) -> dict:
        return {
            "total_in": round(self.total_in, 3),
            "monthly_totals_in": {
                key: round(float(value), 3)
                for key, value in self.monthly_totals_in.items()
            },
            "longest_low_rain_days": self.longest_low_rain_days,
            "events": [event.to_dict() for event in self.events],
        }


@dataclass(frozen=True)
class TemperatureAnalysis:
    days_ge_90f: int
    days_ge_95f: int
    max_temp_f: float
    min_temp_f: float
    heat_waves: list[SeasonalEvent]
    frost_day_dates: list[str]
    freeze_day_dates: list[str]
    first_fall_frost: Optional[SeasonalEvent]
    first_fall_freeze: Optional[SeasonalEvent] = field(default=None)

    @property
    def events(self) -> list[SeasonalEvent]:
        events = list(self.heat_waves)
        if self.first_fall_frost is not None:
            events.append(self.first_fall_frost)
        if self.first_fall_freeze is not None:
            events.append(self.first_fall_freeze)
        return events

    def to_dict(self) -> dict:
        return {
            "days_ge_90f": self.days_ge_90f,
            "days_ge_95f": self.days_ge_95f,
            "max_temp_f": round(self.max_temp_f, 2),
            "min_temp_f": round(self.min_temp_f, 2),
            "frost_days": len(self.frost_day_dates),
            "freeze_days": len(self.freeze_day_dates),
            "frost_day_dates": list(self.frost_day_dates),
            "freeze_day_dates": list(self.freeze_day_dates),
            "events": [event.to_dict() for event in self.events],
        }


def _date(frame: pd.DataFrame, index: int) -> pd.Timestamp:
    return pd.Timestamp(frame["date"].iloc[index])


def _contiguous_runs(dates: pd.Series, mask: np.ndarray) -> list[tuple[int, int]]:
    """Return index ranges of contiguous True values, splitting on date gaps."""

    runs: list[tuple[int, int]] = []
    start: Optional[int] = None
    previous: Optional[pd.Timestamp] = None
    for index, active in enumerate(mask):
        current = pd.Timestamp(dates.iloc[index])
        if active:
            if start is None:
                start = index
            elif previous is not None and (current - previous).days > 1:
                runs.append((start, index - 1))
                start = index
            previous = current
        else:
            if start is not None:
                runs.append((start, index - 1))
                start = None
            previous = None
    if start is not None:
        runs.append((start, len(mask) - 1))
    return runs


def _merge_runs(
    frame: pd.DataFrame, runs: list[tuple[int, int]], gap_days: int
) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in runs:
        if merged:
            previous_end = merged[-1][1]
            gap = (_date(frame, start) - _date(frame, previous_end)).days - 1
            if gap <= gap_days:
                merged[-1] = (merged[-1][0], end)
                continue
        merged.append((start, end))
    return merged


def _span_days(frame: pd.DataFrame, start: int, end: int) -> int:
    return (_date(frame, end) - _date(frame, start)).days + 1


def detect_heavy_rainfall(
    season: SeasonalWeather, thresholds: PrecipitationThresholds
) -> list[SeasonalEvent]:
    frame = season.frame
    if frame.empty:
        return []
    mask = (frame["precip_in"] >= thresholds.heavy_day_in).to_numpy()
    runs = _merge_runs(
        frame, _contiguous_runs(frame["date"], mask), thresholds.merge_gap_days
    )
    events: list[SeasonalEvent] = []
    for start, end in runs:
        span = frame.iloc[start : end + 1]
        peak_index = int(span["precip_in"].to_numpy().argmax())
        peak_row = span.iloc[peak_index]
        peak = float(peak_row["precip_in"])
        total = float(span["precip_in"].sum())
        events.append(
            SeasonalEvent(
                event_type="heavy_rainfall",
                start_date=_date(frame, start).date().isoformat(),
                end_date=_date(frame, end).date().isoformat(),
                days=_span_days(frame, start, end),
                measured_value=peak,
                threshold=thresholds.heavy_day_in,
                unit="in",
                label=(
                    f"Heavy rainfall {_date(frame, start).date()} to "
                    f"{_date(frame, end).date()}"
                ),
                detail=(
                    f"peak {peak:.2f} in on {pd.Timestamp(peak_row['date']).date()}; "
                    f"{total:.2f} in across the event"
                ),
            )
        )
    return events


def detect_excessive_7day_rainfall(
    season: SeasonalWeather, thresholds: PrecipitationThresholds
) -> list[SeasonalEvent]:
    frame = season.frame
    if len(frame) < 7:
        return []
    rolling = frame["precip_in"].rolling(7, min_periods=7).sum()
    mask = (rolling >= thresholds.excessive_7day_in).to_numpy()
    runs = _contiguous_runs(frame["date"], mask)
    # Rolling windows that touch/overlap form one excessive-rain period.
    merged = _merge_runs(frame, runs, gap_days=0)
    events: list[SeasonalEvent] = []
    for start, end in merged:
        window_values = rolling.iloc[start : end + 1]
        peak = float(window_values.max())
        peak_end = start + int(window_values.to_numpy().argmax())
        span_start = max(0, start - 6)
        events.append(
            SeasonalEvent(
                event_type="excessive_7day_rainfall",
                start_date=_date(frame, span_start).date().isoformat(),
                end_date=_date(frame, end).date().isoformat(),
                days=_span_days(frame, span_start, end),
                measured_value=peak,
                threshold=thresholds.excessive_7day_in,
                unit="in/7d",
                label=(
                    f"7-day rainfall at or above {thresholds.excessive_7day_in:.2f} in"
                ),
                detail=(
                    f"peak 7-day total {peak:.2f} in ending "
                    f"{_date(frame, peak_end).date()}"
                ),
            )
        )
    return events


def detect_low_rainfall(
    season: SeasonalWeather, thresholds: PrecipitationThresholds
) -> list[SeasonalEvent]:
    frame = season.frame
    if frame.empty:
        return []
    mask = (frame["precip_in"] < thresholds.low_rain_day_in).to_numpy()
    runs = _contiguous_runs(frame["date"], mask)
    events: list[SeasonalEvent] = []
    for start, end in runs:
        days = _span_days(frame, start, end)
        if days < thresholds.min_low_rain_days:
            continue
        span = frame.iloc[start : end + 1]
        total = float(span["precip_in"].sum())
        events.append(
            SeasonalEvent(
                event_type="low_rainfall",
                start_date=_date(frame, start).date().isoformat(),
                end_date=_date(frame, end).date().isoformat(),
                days=days,
                measured_value=float(days),
                threshold=float(thresholds.min_low_rain_days),
                unit="days",
                label=f"Low rainfall for {days} days",
                detail=(
                    f"daily rainfall stayed below {thresholds.low_rain_day_in:.2f} in; "
                    f"event total {total:.2f} in"
                ),
            )
        )
    return events


def analyze_precipitation(
    season: SeasonalWeather, thresholds: Optional[PrecipitationThresholds] = None
) -> PrecipitationAnalysis:
    thresholds = thresholds or PrecipitationThresholds()
    return PrecipitationAnalysis(
        total_in=season.precip_total_in,
        monthly_totals_in=season.monthly_precip_in(),
        heavy_events=detect_heavy_rainfall(season, thresholds),
        excessive_7day_events=detect_excessive_7day_rainfall(season, thresholds),
        low_rain_events=detect_low_rainfall(season, thresholds),
    )


def _first_fall_event(
    frame: pd.DataFrame,
    *,
    column: str,
    threshold_f: float,
    event_type: str,
    label: str,
) -> Optional[SeasonalEvent]:
    if frame.empty:
        return None
    candidate = frame[
        (frame["date"].dt.month >= FALL_START_MONTH) & (frame[column] <= threshold_f)
    ]
    if candidate.empty:
        return None
    row = candidate.iloc[0]
    return SeasonalEvent(
        event_type=event_type,
        start_date=pd.Timestamp(row["date"]).date().isoformat(),
        end_date=pd.Timestamp(row["date"]).date().isoformat(),
        days=1,
        measured_value=float(row[column]),
        threshold=threshold_f,
        unit="degF",
        label=label,
        detail=f"minimum {float(row[column]):.1f} F",
    )


def analyze_temperature(
    season: SeasonalWeather, thresholds: Optional[TemperatureThresholds] = None
) -> TemperatureAnalysis:
    thresholds = thresholds or TemperatureThresholds()
    frame = season.frame
    if frame.empty:
        return TemperatureAnalysis(
            days_ge_90f=0,
            days_ge_95f=0,
            max_temp_f=float("nan"),
            min_temp_f=float("nan"),
            heat_waves=[],
            frost_day_dates=[],
            freeze_day_dates=[],
            first_fall_frost=None,
            first_fall_freeze=None,
        )

    heat_mask = (frame["temp_max_f"] >= thresholds.heat_day_f).to_numpy()
    heat_runs = [
        (start, end)
        for start, end in _contiguous_runs(frame["date"], heat_mask)
        if _span_days(frame, start, end) >= thresholds.heat_wave_min_days
    ]
    heat_waves: list[SeasonalEvent] = []
    for start, end in heat_runs:
        span = frame.iloc[start : end + 1]
        peak = float(span["temp_max_f"].max())
        days = _span_days(frame, start, end)
        heat_waves.append(
            SeasonalEvent(
                event_type="heat_wave",
                start_date=_date(frame, start).date().isoformat(),
                end_date=_date(frame, end).date().isoformat(),
                days=days,
                measured_value=peak,
                threshold=thresholds.heat_day_f,
                unit="degF",
                label=f"{days}-day heat event at or above 90 F",
                detail=f"peak maximum {peak:.1f} F",
            )
        )

    frost_dates = [
        pd.Timestamp(value).date().isoformat()
        for value in frame.loc[frame["temp_min_f"] <= thresholds.frost_f, "date"]
    ]
    freeze_dates = [
        pd.Timestamp(value).date().isoformat()
        for value in frame.loc[frame["temp_min_f"] <= thresholds.freeze_f, "date"]
    ]

    first_frost = _first_fall_event(
        frame,
        column="temp_min_f",
        threshold_f=thresholds.frost_f,
        event_type="first_fall_frost",
        label="First fall frost (min <= 32 F)",
    )
    first_freeze = _first_fall_event(
        frame,
        column="temp_min_f",
        threshold_f=thresholds.freeze_f,
        event_type="first_fall_freeze",
        label="First fall freeze (min <= 28 F)",
    )

    return TemperatureAnalysis(
        days_ge_90f=int((frame["temp_max_f"] >= thresholds.heat_day_f).sum()),
        days_ge_95f=int((frame["temp_max_f"] >= thresholds.extreme_heat_day_f).sum()),
        max_temp_f=float(frame["temp_max_f"].max()),
        min_temp_f=float(frame["temp_min_f"].min()),
        heat_waves=heat_waves,
        frost_day_dates=frost_dates,
        freeze_day_dates=freeze_dates,
        first_fall_frost=first_frost,
        first_fall_freeze=first_freeze,
    )
