"""NDVI temporal analytics on actual Sentinel observation dates.

The upstream conversion is metadata-driven; this module never re-derives the
BOA offset. It measures change between observations, normalizes for elapsed
days, and reports peak, rapid canopy development, midseason and late-season
declines, and observation gaps. Sparse imagery is reported as observations, not
as a diagnosis of crop stress.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import pandas as pd

from .events import SeasonalEvent
from .ndvi_series import SceneNDVI

MIDSEASON_MONTHS = (6, 7, 8)
LATE_SEASON_MONTH = 8


@dataclass(frozen=True)
class NDVIThresholds:
    rapid_greenup_min_delta: float = 0.15
    rapid_greenup_rate_per_day: float = 0.010
    midseason_decline_delta: float = -0.15
    midseason_decline_max_days: int = 45
    late_decline_min_drop: float = 0.25
    late_decline_max_rate: float = -0.005
    observation_gap_days: int = 45


@dataclass(frozen=True)
class NDVIStep:
    start_date: str
    end_date: str
    days: int
    delta: float
    rate_per_day: float


@dataclass(frozen=True)
class NDVIAnalysis:
    peak_date: Optional[str]
    peak_value: Optional[float]
    rapid_canopy: Optional[SeasonalEvent]
    midseason_declines: list[SeasonalEvent]
    late_decline: Optional[SeasonalEvent]
    observation_gaps: list[SeasonalEvent]
    steps: list[NDVIStep] = field(default_factory=list)

    @property
    def events(self) -> list[SeasonalEvent]:
        events: list[SeasonalEvent] = []
        if self.rapid_canopy is not None:
            events.append(self.rapid_canopy)
        events.extend(self.midseason_declines)
        if self.late_decline is not None:
            events.append(self.late_decline)
        events.extend(self.observation_gaps)
        return events

    def to_dict(self) -> dict:
        return {
            "peak_date": self.peak_date,
            "peak_value": (
                round(float(self.peak_value), 4) if self.peak_value is not None else None
            ),
            "events": [event.to_dict() for event in self.events],
            "steps": [
                {
                    "start_date": step.start_date,
                    "end_date": step.end_date,
                    "days": step.days,
                    "delta": round(step.delta, 4),
                    "rate_per_day": round(step.rate_per_day, 5),
                }
                for step in self.steps
            ],
        }


def _timestamp(value: str) -> pd.Timestamp:
    return pd.Timestamp(value)


def _step(start: SceneNDVI, end: SceneNDVI) -> NDVIStep:
    days = max((_timestamp(end.scene_date) - _timestamp(start.scene_date)).days, 1)
    delta = end.mean_ndvi - start.mean_ndvi
    return NDVIStep(
        start_date=start.scene_date,
        end_date=end.scene_date,
        days=days,
        delta=delta,
        rate_per_day=delta / days,
    )


def _event_from_step(
    step: NDVIStep,
    *,
    event_type: str,
    threshold: float,
    label: str,
    measured_value: Optional[float] = None,
    detail: str = "",
) -> SeasonalEvent:
    return SeasonalEvent(
        event_type=event_type,
        start_date=step.start_date,
        end_date=step.end_date,
        days=step.days,
        measured_value=step.delta if measured_value is None else measured_value,
        threshold=threshold,
        unit="NDVI",
        label=label,
        detail=detail
        or (
            f"change {step.delta:+.2f} over {step.days} days "
            f"({step.rate_per_day:+.3f}/day)"
        ),
    )


def analyze_ndvi(
    scenes: list[SceneNDVI], thresholds: Optional[NDVIThresholds] = None
) -> NDVIAnalysis:
    thresholds = thresholds or NDVIThresholds()
    ordered = sorted(scenes, key=lambda scene: scene.scene_date)
    if not ordered:
        return NDVIAnalysis(
            peak_date=None,
            peak_value=None,
            rapid_canopy=None,
            midseason_declines=[],
            late_decline=None,
            observation_gaps=[],
            steps=[],
        )

    steps = [_step(first, second) for first, second in zip(ordered, ordered[1:])]

    peak_index = max(range(len(ordered)), key=lambda index: ordered[index].mean_ndvi)
    peak_scene = ordered[peak_index]

    rapid_candidates = [
        step
        for step in steps
        if step.delta >= thresholds.rapid_greenup_min_delta
        and step.rate_per_day >= thresholds.rapid_greenup_rate_per_day
    ]
    rapid = max(rapid_candidates, key=lambda step: step.rate_per_day, default=None)
    rapid_event = (
        _event_from_step(
            rapid,
            event_type="rapid_canopy_development",
            threshold=thresholds.rapid_greenup_min_delta,
            label="Rapid canopy development",
        )
        if rapid is not None
        else None
    )

    midseason_events: list[SeasonalEvent] = []
    for step in steps:
        midpoint = _timestamp(step.start_date) + (
            _timestamp(step.end_date) - _timestamp(step.start_date)
        ) / 2
        if (
            midpoint.month in MIDSEASON_MONTHS
            and step.delta <= thresholds.midseason_decline_delta
            and step.days <= thresholds.midseason_decline_max_days
        ):
            midseason_events.append(
                _event_from_step(
                    step,
                    event_type="midseason_decline",
                    threshold=thresholds.midseason_decline_delta,
                    label="Unusual midseason NDVI decline",
                )
            )

    late_event: Optional[SeasonalEvent] = None
    later = ordered[peak_index + 1 :]
    if later:
        minimum_scene = min(later, key=lambda scene: scene.mean_ndvi)
        drop = peak_scene.mean_ndvi - minimum_scene.mean_ndvi
        days = max(
            (_timestamp(minimum_scene.scene_date) - _timestamp(peak_scene.scene_date)).days,
            1,
        )
        rate = (minimum_scene.mean_ndvi - peak_scene.mean_ndvi) / days
        if (
            drop >= thresholds.late_decline_min_drop
            and rate <= thresholds.late_decline_max_rate
            and _timestamp(minimum_scene.scene_date).month >= LATE_SEASON_MONTH
        ):
            late_event = SeasonalEvent(
                event_type="late_season_decline",
                start_date=peak_scene.scene_date,
                end_date=minimum_scene.scene_date,
                days=days,
                measured_value=drop,
                threshold=thresholds.late_decline_min_drop,
                unit="NDVI",
                label="Late-season NDVI decline",
                detail=(
                    f"peak {peak_scene.mean_ndvi:.2f} to "
                    f"{minimum_scene.mean_ndvi:.2f} over {days} days "
                    f"({rate:+.3f}/day)"
                ),
            )

    gap_events: list[SeasonalEvent] = []
    for step in steps:
        if step.days > thresholds.observation_gap_days:
            gap_events.append(
                SeasonalEvent(
                    event_type="observation_gap",
                    start_date=step.start_date,
                    end_date=step.end_date,
                    days=step.days,
                    measured_value=float(step.days),
                    threshold=float(thresholds.observation_gap_days),
                    unit="days",
                    label=f"{step.days}-day observation gap",
                    detail="no usable Sentinel observation in this interval",
                )
            )

    return NDVIAnalysis(
        peak_date=peak_scene.scene_date,
        peak_value=peak_scene.mean_ndvi,
        rapid_canopy=rapid_event,
        midseason_declines=midseason_events,
        late_decline=late_event,
        observation_gaps=gap_events,
        steps=steps,
    )
