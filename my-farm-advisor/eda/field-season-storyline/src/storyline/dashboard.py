"""Render the static four-panel field-season storyline PNG.

Panels, top to bottom, share one seasonal date axis:

1. corrected Sentinel-2 NDVI on actual observation dates
2. daily precipitation (inches) with cumulative rainfall and monthly totals
3. daily maximum and minimum temperature (Fahrenheit) with frost/heat markers
4. seasonal cumulative growing degree units (Fahrenheit degree-days)

Each figure carries a seasonal summary header and subtle shading for detected
agronomic events. One figure is produced per field-year.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .crop_table import CropShare  # noqa: E402
from .events import (  # noqa: E402
    PrecipitationAnalysis,
    SeasonalEvent,
    TemperatureAnalysis,
)
from .ndvi_analysis import NDVIAnalysis  # noqa: E402
from .ndvi_series import DroppedScene, SceneNDVI  # noqa: E402
from .weather import SeasonalWeather, season_bounds  # noqa: E402

NDVI_COLOR = "#15803d"
PRECIP_COLOR = "#2563eb"
CUMULATIVE_COLOR = "#1e3a8a"
TEMP_MAX_COLOR = "#b91c1c"
TEMP_MIN_COLOR = "#1d4ed8"
TEMP_MEAN_COLOR = "#6b7280"
GDU_COLOR = "#7c3aed"
HEAT_90_COLOR = "#f59e0b"
HEAT_95_COLOR = "#dc2626"
FROST_COLOR = "#0ea5e9"
FREEZE_COLOR = "#312e81"
SHADE_COLORS = {
    "significant_rainfall": "#60a5fa",
    "heavy_rainfall": "#1d4ed8",
    "excessive_7day_rainfall": "#1e3a8a",
    "low_rainfall": "#d97706",
    "low_14day_rainfall": "#b45309",
    "heat_wave": "#dc2626",
}
SHADE_ALPHA = {
    "significant_rainfall": 0.055,
    "heavy_rainfall": 0.12,
    "excessive_7day_rainfall": 0.05,
    "low_rainfall": 0.07,
    "low_14day_rainfall": 0.07,
    "heat_wave": 0.08,
}


@dataclass(frozen=True)
class SharedScales:
    """Y-axis limits reused across all rendered years."""

    precip_daily_max: float
    precip_cumulative_max: float
    temp_min: float
    temp_max: float
    gdu_max: float


@dataclass
class StorylineResult:
    field_slug: str
    year: int
    crop: CropShare
    scenes: list[SceneNDVI]
    dropped: list[DroppedScene]
    weather: SeasonalWeather
    precip: PrecipitationAnalysis
    temp: TemperatureAnalysis
    ndvi: NDVIAnalysis
    storylines: list[str]
    summary: dict
    output_path: Path
    warnings: list[str] = field(default_factory=list)

    def to_manifest(self) -> dict:
        return {
            "field_slug": self.field_slug,
            "year": self.year,
            "crop": {
                "name": self.crop.crop_name,
                "pct": self.crop.pct,
                "label": self.crop.label,
            },
            "output_png": str(self.output_path),
            "seasonal_summary": self.summary,
            "storylines": list(self.storylines),
            "scene_count": len(self.scenes),
            "dropped_scene_count": len(self.dropped),
            "scenes": [
                {
                    "scene_id": scene.scene_id,
                    "scene_date": scene.scene_date,
                    "mean_ndvi": round(scene.mean_ndvi, 4),
                    "median_ndvi": round(scene.median_ndvi, 4),
                    "valid_fraction": round(scene.valid_fraction, 4),
                    "processing_baseline": scene.processing_baseline,
                    "boa_add_offset": scene.boa_add_offset,
                    "encoding_source": scene.encoding_source,
                }
                for scene in self.scenes
            ],
            "dropped_scenes": [
                {
                    "scene_id": scene.scene_id,
                    "scene_date": scene.scene_date,
                    "reason": scene.reason,
                    "valid_fraction": round(scene.valid_fraction, 4),
                }
                for scene in self.dropped
            ],
            "rainfall": self.precip.to_dict(),
            "temperature": self.temp.to_dict(),
            "ndvi_analysis": self.ndvi.to_dict(),
            "warnings": self.warnings,
        }


def compute_shared_scales(seasons: Iterable[SeasonalWeather]) -> SharedScales:
    """Compute common y-limits from every season being rendered."""

    frames = [season.frame for season in seasons if not season.frame.empty]
    if not frames:
        return SharedScales(1.0, 1.0, 20.0, 100.0, 1.0)
    daily = max(float(frame["precip_in"].max()) for frame in frames)
    cumulative = max(float(frame["precip_in"].sum()) for frame in frames)
    temp_min = min(float(frame["temp_min_f"].min()) for frame in frames)
    temp_max = max(float(frame["temp_max_f"].max()) for frame in frames)
    gdu = max(float(frame["gdu_f_cumulative"].iloc[-1]) for frame in frames)
    return SharedScales(
        precip_daily_max=max(daily * 1.15, 0.5),
        precip_cumulative_max=max(cumulative * 1.05, 1.0),
        temp_min=temp_min - 5.0,
        temp_max=temp_max + 5.0,
        gdu_max=max(gdu * 1.05, 100.0),
    )


def _parse(value: str) -> np.datetime64:
    return np.datetime64(value)


def _panel_ndvi(
    ax, scenes: list[SceneNDVI], ndvi: NDVIAnalysis, dropped_count: int = 0
) -> None:
    if scenes:
        dates = [_parse(scene.scene_date) for scene in scenes]
        values = [scene.mean_ndvi for scene in scenes]
        ax.plot(dates, values, color=NDVI_COLOR, lw=1.1, alpha=0.45)
        ax.scatter(
            dates,
            values,
            s=32,
            color=NDVI_COLOR,
            edgecolor="white",
            linewidth=0.6,
            zorder=3,
        )
        if ndvi.peak_date is not None and ndvi.peak_value is not None:
            ax.scatter(
                [_parse(ndvi.peak_date)],
                [ndvi.peak_value],
                marker="*",
                s=160,
                color="#facc15",
                edgecolor="#713f12",
                linewidth=0.6,
                zorder=4,
            )
            ax.annotate(
                f"peak {ndvi.peak_value:.2f}\n{_label_date(ndvi.peak_date)}",
                (_parse(ndvi.peak_date), ndvi.peak_value),
                textcoords="offset points",
                xytext=(8, -2),
                fontsize=7,
                color="#713f12",
            )
        note = f"{len(scenes)} usable observation(s)"
        if dropped_count:
            note += f" | {dropped_count} rejected"
        if ndvi.observation_gaps:
            note += f" | {len(ndvi.observation_gaps)} gap(s)"
        ax.text(
            0.01,
            0.04,
            note,
            transform=ax.transAxes,
            fontsize=6.5,
            color="#4b5563",
            va="bottom",
        )
    ax.set_ylim(-0.1, 1.0)
    ax.set_ylabel("NDVI")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Sentinel-2 NDVI (metadata-corrected)", loc="left", fontsize=10)


def _panel_precip(
    ax, season: SeasonalWeather, precip: PrecipitationAnalysis, scales: SharedScales
) -> None:
    frame = season.frame
    cumulative_axis = None
    if not frame.empty:
        ax.bar(
            frame["date"],
            frame["precip_in"],
            width=1.0,
            color=PRECIP_COLOR,
            alpha=0.7,
            linewidth=0,
            label="daily",
        )
        cumulative_axis = ax.twinx()
        cumulative_axis.plot(
            frame["date"],
            frame["precip_in"].cumsum(),
            color=CUMULATIVE_COLOR,
            lw=1.3,
            label="cumulative",
        )
        cumulative_axis.set_ylim(0, scales.precip_cumulative_max)
        cumulative_axis.set_ylabel("Cumulative (in)", fontsize=8, color=CUMULATIVE_COLOR)
        cumulative_axis.tick_params(axis="y", labelsize=7, colors=CUMULATIVE_COLOR)

        months = frame.groupby(frame["date"].dt.month)["precip_in"].sum()
        for month, total in months.items():
            center = frame.loc[frame["date"].dt.month == month, "date"]
            if center.empty:
                continue
            mid = center.iloc[0] + (center.iloc[-1] - center.iloc[0]) / 2
            ax.text(
                mid,
                scales.precip_daily_max * 0.93,
                f"{total:.1f}\"",
                ha="center",
                va="top",
                fontsize=6,
                color=CUMULATIVE_COLOR,
            )
    if precip.low_14day_events:
        driest = min(precip.low_14day_events, key=lambda event: event.measured_value)
        ax.text(
            0.99,
            0.05,
            (
                f"lowest 14-day total {driest.measured_value:.2f} in "
                f"(ends {_label_date(driest.end_date)})"
            ),
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=6.2,
            color="#92400e",
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.65, linewidth=0),
        )
    ax.set_ylim(0, scales.precip_daily_max)
    ax.set_ylabel("Precip (in/day)")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title(
        "Precipitation: daily bars, monthly totals, cumulative, 14-day low",
        loc="left",
        fontsize=10,
    )


def _panel_temperature(
    ax, season: SeasonalWeather, temp: TemperatureAnalysis, scales: SharedScales
) -> None:
    frame = season.frame
    if not frame.empty:
        ax.fill_between(
            frame["date"],
            frame["temp_min_f"],
            frame["temp_max_f"],
            color=TEMP_MAX_COLOR,
            alpha=0.08,
            linewidth=0,
        )
        ax.plot(
            frame["date"], frame["temp_max_f"], color=TEMP_MAX_COLOR, lw=0.9, label="max"
        )
        ax.plot(
            frame["date"], frame["temp_min_f"], color=TEMP_MIN_COLOR, lw=0.9, label="min"
        )
        ax.plot(
            frame["date"],
            frame["temp_mean_f"],
            color=TEMP_MEAN_COLOR,
            lw=0.7,
            alpha=0.8,
            label="mean",
        )
        hot90 = frame[frame["temp_max_f"] >= 90.0]
        hot95 = frame[frame["temp_max_f"] >= 95.0]
        frost = frame[frame["temp_min_f"] <= 32.0]
        freeze = frame[frame["temp_min_f"] <= 28.0]
        if not hot90.empty:
            ax.scatter(hot90["date"], hot90["temp_max_f"], s=12, color=HEAT_90_COLOR, zorder=3, label="max >= 90 F")
        if not hot95.empty:
            ax.scatter(hot95["date"], hot95["temp_max_f"], s=16, color=HEAT_95_COLOR, zorder=3, label="max >= 95 F")
        if not frost.empty:
            ax.scatter(frost["date"], frost["temp_min_f"], s=8, color=FROST_COLOR, zorder=3, label="min <= 32 F")
        if not freeze.empty:
            ax.scatter(freeze["date"], freeze["temp_min_f"], s=12, color=FREEZE_COLOR, zorder=3, label="min <= 28 F")
        ax.axhline(32.0, color=FROST_COLOR, lw=0.6, ls=":")
        ax.axhline(90.0, color=HEAT_90_COLOR, lw=0.6, ls=":")
    ax.set_ylim(scales.temp_min, scales.temp_max)
    ax.set_ylabel("Temp (F)")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Daily maximum and minimum temperature", loc="left", fontsize=10)
    ax.legend(loc="upper left", fontsize=6.2, frameon=False, ncol=3)


def _panel_gdu(ax, season: SeasonalWeather, scales: SharedScales) -> None:
    frame = season.frame
    if not frame.empty:
        ax.fill_between(
            frame["date"],
            0,
            frame["gdu_f_cumulative"],
            color=GDU_COLOR,
            alpha=0.14,
            linewidth=0,
        )
        ax.plot(frame["date"], frame["gdu_f_cumulative"], color=GDU_COLOR, lw=1.6)
        ax.text(
            0.99,
            0.08,
            f"season total {season.gdd_total_f:,.0f} GDU",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=8,
            color=GDU_COLOR,
        )
    ax.set_ylim(0, scales.gdu_max)
    ax.set_ylabel("Seasonal GDU (\u00b0F\u00b7day)")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title(
        "Seasonal growing degree units (base 50 F, cap 86 F; accumulated from 1 Mar)",
        loc="left",
        fontsize=10,
    )


def _label_date(value: str) -> str:
    return np.datetime64(value).astype("datetime64[D]").astype(object).strftime("%b %d")


def _select_shading_events(
    precip: PrecipitationAnalysis, temp: TemperatureAnalysis
) -> list[SeasonalEvent]:
    """Pick consolidated events to shade, limiting clutter."""

    candidates: list[SeasonalEvent] = []
    candidates.extend(
        sorted(precip.low_14day_events, key=lambda event: event.measured_value)[:2]
    )
    candidates.extend(
        sorted(precip.low_rain_events, key=lambda event: event.days, reverse=True)[:2]
    )
    # Significant clusters are drawn before heavy clusters so the darker heavy
    # shade overlays the lighter significant shade.
    candidates.extend(
        sorted(
            precip.significant_events,
            key=lambda event: event.measured_value,
            reverse=True,
        )[:4]
    )
    candidates.extend(
        sorted(precip.heavy_events, key=lambda event: event.measured_value, reverse=True)[:3]
    )
    candidates.extend(
        sorted(temp.heat_waves, key=lambda event: event.days, reverse=True)[:3]
    )
    return candidates


def _shade_events(axes, events: list[SeasonalEvent]) -> None:
    for event in events:
        color = SHADE_COLORS.get(event.event_type, "#9ca3af")
        alpha = SHADE_ALPHA.get(event.event_type, 0.07)
        start = _parse(event.start_date)
        end = _parse(event.end_date)
        if start == end:
            end = start + np.timedelta64(1, "D")
        for ax in axes:
            ax.axvspan(start, end, color=color, alpha=alpha, linewidth=0, zorder=0)


def _wrap_storylines(storylines: list[str], width: int = 170) -> str:
    """Wrap captions to the figure width so tight bbox stays compact."""

    return "\n".join(
        textwrap.fill(
            line,
            width=width,
            initial_indent="\u2022 ",
            subsequent_indent="  ",
        )
        for line in storylines
    )


def _summary_text(summary: dict) -> str:
    freeze_raw = summary.get("first_fall_freeze")
    freeze = _label_date(freeze_raw) if freeze_raw else "not observed"
    peak_raw = summary.get("peak_ndvi_date")
    peak_date = _label_date(peak_raw) if peak_raw and peak_raw != "n/a" else "n/a"
    return (
        f"Rainfall {summary['total_rainfall_in']:.1f} in  |  "
        f"Seasonal GDU {summary['total_gdu_f']:,.0f}  |  "
        f"Peak NDVI {summary['peak_ndvi']:.2f} ({peak_date})  |  "
        f"Days >= 90 F {summary['days_ge_90f']}  |  "
        f"Longest low-rain {summary['longest_low_rain_days']} d  |  "
        f"First fall freeze {freeze}"
    )


def render_storyline(
    *,
    field_slug: str,
    year: int,
    crop: CropShare,
    scenes: Iterable[SceneNDVI],
    dropped: Iterable[DroppedScene],
    weather: SeasonalWeather,
    precip: PrecipitationAnalysis,
    temp: TemperatureAnalysis,
    ndvi: NDVIAnalysis,
    storylines: list[str],
    output_path: Path,
    scales: Optional[SharedScales] = None,
    farm_label: Optional[str] = None,
    dpi: int = 160,
) -> StorylineResult:
    """Render one field-year four-panel storyline PNG."""

    year_scenes = sorted(
        (scene for scene in scenes if scene.year == year),
        key=lambda scene: scene.scene_date,
    )
    year_dropped = [scene for scene in dropped if scene.year == year]
    warnings: list[str] = []
    if not year_scenes:
        warnings.append(f"no usable NDVI scenes for {year}")
    if year_dropped:
        warnings.append(
            f"{len(year_dropped)} scene(s) dropped for low valid fraction"
        )

    scales = scales or compute_shared_scales([weather])
    summary = {
        "total_rainfall_in": round(precip.total_in, 2),
        "total_gdu_f": round(weather.gdd_total_f, 1),
        "peak_ndvi": round(ndvi.peak_value, 3) if ndvi.peak_value is not None else 0.0,
        "peak_ndvi_date": ndvi.peak_date or "n/a",
        "days_ge_90f": temp.days_ge_90f,
        "longest_low_rain_days": precip.longest_low_rain_days,
        "lowest_14day_total_in": (
            round(precip.lowest_14day_total_in, 2)
            if precip.lowest_14day_total_in is not None
            else None
        ),
        "significant_rain_event_count": len(precip.significant_events),
        "heavy_rain_event_count": len(precip.heavy_events),
        "first_fall_freeze": (
            temp.first_fall_freeze.start_date if temp.first_fall_freeze else None
        ),
    }

    fig = plt.figure(figsize=(11.0, 14.5))
    grid = fig.add_gridspec(
        4,
        1,
        height_ratios=[2.2, 1.6, 1.5, 1.3],
        hspace=0.30,
        left=0.09,
        right=0.90,
        top=0.80,
        bottom=0.05,
    )
    axes = [fig.add_subplot(grid[0])]
    for row in range(1, 4):
        axes.append(fig.add_subplot(grid[row], sharex=axes[0]))
    for ax in axes[:-1]:
        ax.tick_params(labelbottom=False)

    _panel_ndvi(axes[0], year_scenes, ndvi, dropped_count=len(year_dropped))
    _panel_precip(axes[1], weather, precip, scales)
    _panel_temperature(axes[2], weather, temp, scales)
    _panel_gdu(axes[3], weather, scales)

    _shade_events(axes, _select_shading_events(precip, temp))

    start, end = season_bounds(year)
    axes[-1].set_xlim(start, end)
    axes[-1].xaxis.set_major_locator(mdates.MonthLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    axes[-1].set_xlabel("Season (1 Mar - 30 Nov)")

    fig.text(
        0.5,
        0.985,
        f"{field_slug} \u2014 {year} \u2014 {crop.label}",
        ha="center",
        va="top",
        fontsize=13,
        fontweight="bold",
    )
    if farm_label:
        fig.text(0.5, 0.965, farm_label, ha="center", va="top", fontsize=8.5, color="#4b5563")
    fig.text(
        0.5,
        0.938,
        _summary_text(summary),
        ha="center",
        va="top",
        fontsize=8.2,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#f9fafb", edgecolor="#d1d5db"),
    )

    storyline_text = _wrap_storylines(storylines)
    if storyline_text:
        fig.text(
            0.09,
            0.905,
            storyline_text,
            ha="left",
            va="top",
            fontsize=7.0,
            color="#1f2937",
            linespacing=1.22,
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=dpi, bbox_inches="tight")
    plt.close(fig)

    return StorylineResult(
        field_slug=field_slug,
        year=year,
        crop=crop,
        scenes=year_scenes,
        dropped=year_dropped,
        weather=weather,
        precip=precip,
        temp=temp,
        ndvi=ndvi,
        storylines=storylines,
        summary=summary,
        output_path=output_path,
        warnings=warnings,
    )
