"""Generate concise, evidence-based seasonal observations.

Storylines are built only from measured metrics: rainfall totals and detected
events, Fahrenheit temperature extremes and frost/freeze dates, and NDVI
changes on actual observation dates. Temporal relationships use cautious
"coincided"/"association" wording; the generator does not claim a stress cause
from sparse imagery.
"""

from __future__ import annotations

from typing import Iterable, Optional

import pandas as pd

from .events import PrecipitationAnalysis, SeasonalEvent, TemperatureAnalysis
from .ndvi_analysis import NDVIAnalysis
from .ndvi_series import SceneNDVI

MAX_STORYLINES = 5
MIN_STORYLINES = 3
ASSOCIATION_WINDOW_DAYS = 10


def _date(value: str) -> pd.Timestamp:
    return pd.Timestamp(value)


def _value_lookup(scenes: Iterable[SceneNDVI]) -> dict[str, float]:
    return {scene.scene_date: scene.mean_ndvi for scene in scenes}


def _overlaps(
    first: SeasonalEvent, second: SeasonalEvent, pad_days: int = 0
) -> bool:
    first_start = _date(first.start_date) - pd.Timedelta(days=pad_days)
    first_end = _date(first.end_date) + pd.Timedelta(days=pad_days)
    second_start = _date(second.start_date)
    second_end = _date(second.end_date)
    return first_start <= second_end and second_start <= first_end


def _rainfall_observation(precip: PrecipitationAnalysis) -> str:
    text = f"Season rainfall (1 Mar-30 Nov) totaled {precip.total_in:.1f} in"
    if precip.significant_events:
        largest = max(
            precip.significant_events, key=lambda event: event.measured_value
        )
        text += (
            f", with {len(precip.significant_events)} significant (>=\u00a01.0\u00a0in) "
            "rainfall cluster(s)"
        )
        if precip.heavy_events:
            text += (
                f", {len(precip.heavy_events)} of which reached heavy "
                "(>=\u00a02.0\u00a0in) intensity"
            )
        if largest.start_date == largest.end_date:
            text += (
                f". The largest single day was {largest.measured_value:.2f}\u00a0in "
                f"on {largest.start_date}"
            )
        else:
            text += (
                f". The largest single day was {largest.measured_value:.2f}\u00a0in "
                f"within the {largest.start_date} to {largest.end_date} event"
            )
    text += "."
    if precip.low_rain_events:
        longest = max(precip.low_rain_events, key=lambda event: event.days)
        text += (
            " The longest consecutive low-rainfall run (<0.10\u00a0in/day) lasted "
            f"{longest.days} days ({longest.start_date} to {longest.end_date})."
        )
    if precip.low_14day_events:
        driest = min(
            precip.low_14day_events, key=lambda event: event.measured_value
        )
        text += (
            " The lowest rolling 14-day rainfall total was "
            f"{driest.measured_value:.2f}\u00a0in (window ending {driest.end_date})."
        )
    return text + (
        " These are measured rainfall conditions, not a confirmed agricultural "
        "drought classification."
    )


def _peak_observation(ndvi: NDVIAnalysis) -> Optional[str]:
    if ndvi.peak_value is None or ndvi.peak_date is None:
        return None
    text = f"Sentinel NDVI peaked at {ndvi.peak_value:.2f} on {ndvi.peak_date}"
    if ndvi.rapid_canopy is not None:
        text += (
            f", rising {ndvi.rapid_canopy.measured_value:+.2f} over "
            f"{ndvi.rapid_canopy.days} days from {ndvi.rapid_canopy.start_date}"
        )
    return text + "."


def _temperature_observation(temp: TemperatureAnalysis) -> str:
    text = (
        f"The season had {temp.days_ge_90f} day(s) at or above 90 F and "
        f"{temp.days_ge_95f} at or above 95 F"
    )
    if temp.heat_waves:
        longest = max(temp.heat_waves, key=lambda event: event.days)
        text += (
            f"; the longest heat event spanned {longest.days} days "
            f"({longest.start_date} to {longest.end_date})"
        )
    text += "."
    if temp.first_fall_frost is not None:
        text += (
            f" First fall frost (minimum at or below 32 F) was "
            f"{temp.first_fall_frost.start_date}"
        )
        if temp.first_fall_freeze is not None:
            text += f", and the first freeze (at or below 28 F) was {temp.first_fall_freeze.start_date}"
        text += "."
    else:
        text += " No fall frost was observed within the seasonal window."
    return text


def _late_decline_observation(
    ndvi: NDVIAnalysis, lookup: dict[str, float]
) -> Optional[str]:
    event = ndvi.late_decline
    if event is None:
        return None
    end_value = lookup.get(event.end_date)
    if end_value is None:
        return (
            f"NDVI declined {event.measured_value:.2f} after peak, from "
            f"{event.start_date} to {event.end_date}; sparse observations alone "
            "cannot attribute a cause."
        )
    return (
        f"NDVI declined {event.measured_value:.2f} after peak, from "
        f"{ndvi.peak_value:.2f} on {event.start_date} to {end_value:.2f} on "
        f"{event.end_date}. This is a measured decline; sparse observations "
        "alone cannot attribute a cause."
    )


def _rain_greenup_association(
    precip: PrecipitationAnalysis, ndvi: NDVIAnalysis
) -> Optional[str]:
    if ndvi.rapid_canopy is None or not precip.significant_events:
        return None
    for event in precip.significant_events:
        if _overlaps(event, ndvi.rapid_canopy, pad_days=ASSOCIATION_WINDOW_DAYS):
            return (
                f"The rapid NDVI increase from {ndvi.rapid_canopy.start_date} to "
                f"{ndvi.rapid_canopy.end_date} coincided within "
                f"{ASSOCIATION_WINDOW_DAYS} days of significant (>= 1.0 in) "
                f"rainfall starting {event.start_date}. This is a timing "
                "association, not evidence of causation."
            )
    return None


def _heat_decline_association(
    temp: TemperatureAnalysis, ndvi: NDVIAnalysis
) -> Optional[str]:
    if not temp.heat_waves or not ndvi.midseason_declines:
        return None
    for decline in ndvi.midseason_declines:
        for heat in temp.heat_waves:
            if _overlaps(heat, decline, pad_days=7):
                return (
                    f"A {heat.days}-day heat event ({heat.start_date} to "
                    f"{heat.end_date}) overlapped a midseason NDVI decline "
                    f"({decline.start_date} to {decline.end_date}). The timing is "
                    "an association only, not a confirmed stress cause."
                )
    return None


def _midseason_observation(
    ndvi: NDVIAnalysis, lookup: dict[str, float]
) -> Optional[str]:
    if not ndvi.midseason_declines:
        return None
    event = min(ndvi.midseason_declines, key=lambda item: item.measured_value)
    start_value = lookup.get(event.start_date)
    end_value = lookup.get(event.end_date)
    if start_value is None or end_value is None:
        return (
            "NDVI showed a midseason decline; sparse observations alone cannot "
            "attribute a cause."
        )
    return (
        f"NDVI fell {abs(event.measured_value):.2f} during midseason, from "
        f"{start_value:.2f} on {event.start_date} to {end_value:.2f} on "
        f"{event.end_date}. Sparse imagery alone cannot identify the cause."
    )


def _dry_spell_association(
    precip: PrecipitationAnalysis, ndvi: NDVIAnalysis
) -> Optional[str]:
    if not precip.low_rain_events or ndvi.rapid_canopy is None:
        return None
    for event in precip.low_rain_events:
        if _overlaps(event, ndvi.rapid_canopy, pad_days=7):
            return (
                f"A {event.days}-day low-rainfall period ({event.start_date} to "
                f"{event.end_date}) overlapped the rapid NDVI increase, which "
                f"still rose {ndvi.rapid_canopy.measured_value:+.2f}. Measured "
                "rainfall alone did not limit that observed increase."
            )
    return None


def build_storylines(
    *,
    year: int,
    crop_label: str,
    scenes: list[SceneNDVI],
    precip: PrecipitationAnalysis,
    temp: TemperatureAnalysis,
    ndvi: NDVIAnalysis,
) -> list[str]:
    """Return 3-5 cautious, evidence-based seasonal observations."""

    lookup = _value_lookup(scenes)
    candidates: list[str] = []

    rainfall = _rainfall_observation(precip)
    if rainfall:
        candidates.append(rainfall)

    peak = _peak_observation(ndvi)
    if peak:
        candidates.append(peak)

    candidates.append(_temperature_observation(temp))

    late = _late_decline_observation(ndvi, lookup)
    if late:
        candidates.append(late)

    association = (
        _heat_decline_association(temp, ndvi)
        or _rain_greenup_association(precip, ndvi)
        or _dry_spell_association(precip, ndvi)
    )
    if association:
        candidates.append(association)

    midseason = _midseason_observation(ndvi, lookup)
    if midseason:
        candidates.append(midseason)

    # Keep the strongest few while preserving the rainfall/peak/temperature
    # spine and at least three observations.
    selected = candidates[:MAX_STORYLINES]
    if len(selected) < MIN_STORYLINES:
        selected.append(
            f"Measured conditions for {crop_label} in {year} are summarized from "
            "the seasonal weather and Sentinel observation records above."
        )
    return selected[:MAX_STORYLINES]
