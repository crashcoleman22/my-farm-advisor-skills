"""Render the static four-panel field-season storyline PNG.

Panels, top to bottom, share one seasonal date axis:

1. corrected Sentinel-2 NDVI per scene
2. daily precipitation (mm)
3. daily mean temperature with a min/max band and frost/heat markers
4. cumulative growing degree days (base 10 C, 30 C cap, 10 C floor)

One figure is produced per field-year. Generation is deterministic and offline
once the runtime inputs and scene-metadata sidecar exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .crop_table import CropShare
from .ndvi_series import DroppedScene, SceneNDVI
from .weather import SeasonalWeather, frost_days, heat_days, season_bounds

NDVI_COLOR = "#15803d"
PRECIP_COLOR = "#2563eb"
TEMP_COLOR = "#b91c1c"
GDD_COLOR = "#7c3aed"
FROST_COLOR = "#1d4ed8"
HEAT_COLOR = "#dc2626"


@dataclass
class StorylineResult:
    field_slug: str
    year: int
    crop: CropShare
    scenes: list[SceneNDVI]
    dropped: list[DroppedScene]
    weather: SeasonalWeather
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
            "weather": {
                "gdd_total": round(self.weather.gdd_total, 1),
                "precip_total_mm": round(self.weather.precip_total_mm, 1),
            },
            "warnings": self.warnings,
        }


def _season_ndvi(scenes: Iterable[SceneNDVI], year: int) -> list[SceneNDVI]:
    return sorted(
        (scene for scene in scenes if scene.year == year),
        key=lambda scene: scene.scene_date,
    )


def _panel_ndvi(ax, scenes: list[SceneNDVI]) -> None:
    if scenes:
        dates = [np.datetime64(scene.scene_date) for scene in scenes]
        values = [scene.mean_ndvi for scene in scenes]
        ax.plot(dates, values, color=NDVI_COLOR, lw=1.2, alpha=0.45)
        ax.scatter(
            dates,
            values,
            s=34,
            color=NDVI_COLOR,
            edgecolor="white",
            linewidth=0.6,
            zorder=3,
        )
        for scene in scenes:
            ax.annotate(
                f"{scene.mean_ndvi:.2f}",
                (np.datetime64(scene.scene_date), scene.mean_ndvi),
                textcoords="offset points",
                xytext=(0, 7),
                ha="center",
                fontsize=6.5,
                color=NDVI_COLOR,
            )
    ax.set_ylim(-0.1, 1.0)
    ax.set_ylabel("NDVI")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Sentinel-2 NDVI (metadata-corrected)", loc="left", fontsize=10)


def _panel_precip(ax, season: SeasonalWeather) -> None:
    frame = season.frame
    if not frame.empty:
        ax.bar(
            frame["date"],
            frame["PRECTOTCORR"],
            width=1.0,
            color=PRECIP_COLOR,
            alpha=0.75,
            linewidth=0,
        )
        total = season.precip_total_mm
        ax.text(
            0.99,
            0.92,
            f"season total {total:.0f} mm",
            transform=ax.transAxes,
            ha="right",
            va="top",
            fontsize=8,
            color=PRECIP_COLOR,
        )
    ax.set_ylabel("Precip (mm/day)")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Daily precipitation", loc="left", fontsize=10)


def _panel_temperature(ax, season: SeasonalWeather) -> None:
    frame = season.frame
    if not frame.empty:
        ax.fill_between(
            frame["date"],
            frame["T2M_MIN"],
            frame["T2M_MAX"],
            color=TEMP_COLOR,
            alpha=0.15,
            linewidth=0,
            label="min-max range",
        )
        ax.plot(frame["date"], frame["T2M"], color=TEMP_COLOR, lw=1.0, label="mean")
        frost = frost_days(season)
        if not frost.empty:
            ax.scatter(
                frost["date"],
                frost["T2M_MIN"],
                s=10,
                color=FROST_COLOR,
                zorder=3,
                label="frost (min <= 0 C)",
            )
        heat = heat_days(season)
        if not heat.empty:
            ax.scatter(
                heat["date"],
                heat["T2M_MAX"],
                s=12,
                color=HEAT_COLOR,
                zorder=3,
                label="heat (max >= 35 C)",
            )
        ax.axhline(0.0, color="#6b7280", lw=0.7, ls=":")
    ax.set_ylabel("Temp (C)")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Temperature and extremes", loc="left", fontsize=10)
    ax.legend(loc="upper left", fontsize=7, frameon=False, ncol=2)


def _panel_gdd(ax, season: SeasonalWeather) -> None:
    frame = season.frame
    if not frame.empty:
        ax.fill_between(
            frame["date"],
            0,
            frame["gdd_cumulative"],
            color=GDD_COLOR,
            alpha=0.15,
            linewidth=0,
        )
        ax.plot(frame["date"], frame["gdd_cumulative"], color=GDD_COLOR, lw=1.6)
        ax.text(
            0.99,
            0.08,
            f"season total {season.gdd_total:.0f} GDD",
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=8,
            color=GDD_COLOR,
        )
    ax.set_ylabel("Cumulative GDD")
    ax.grid(axis="y", color="#e5e7eb", lw=0.6)
    ax.set_title("Growing degree days (base 10 C, cap 30 C)", loc="left", fontsize=10)


def render_storyline(
    *,
    field_slug: str,
    year: int,
    crop: CropShare,
    scenes: Iterable[SceneNDVI],
    dropped: Iterable[DroppedScene],
    weather: SeasonalWeather,
    output_path: Path,
    farm_label: Optional[str] = None,
    dpi: int = 160,
) -> StorylineResult:
    """Render one field-year four-panel storyline PNG."""

    year_scenes = _season_ndvi(scenes, year)
    year_dropped = [scene for scene in dropped if scene.year == year]
    warnings: list[str] = []
    if not year_scenes:
        warnings.append(f"no usable NDVI scenes for {year}")
    if year_dropped:
        warnings.append(
            f"{len(year_dropped)} scene(s) dropped for low valid fraction"
        )

    fig, axes = plt.subplots(
        4,
        1,
        figsize=(10.5, 11.5),
        sharex=True,
        gridspec_kw={"height_ratios": [2.2, 1.0, 1.25, 1.25]},
    )
    _panel_ndvi(axes[0], year_scenes)
    _panel_precip(axes[1], weather)
    _panel_temperature(axes[2], weather)
    _panel_gdd(axes[3], weather)

    start, end = season_bounds(year)
    axes[-1].set_xlim(start, end)
    axes[-1].xaxis.set_major_locator(mdates.MonthLocator())
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    axes[-1].set_xlabel("Season (1 Mar - 30 Nov)")

    subtitle_parts = [f"{field_slug} \u2014 {year} \u2014 {crop.label}"]
    if farm_label:
        subtitle_parts.append(farm_label)
    fig.suptitle("\n".join(subtitle_parts), fontsize=13, fontweight="bold")
    fig.text(
        0.01,
        0.005,
        "NDVI uses per-scene processing-baseline metadata; sources are cloud-masked.",
        fontsize=7,
        color="#4b5563",
    )
    fig.tight_layout(rect=(0, 0.02, 1, 0.96))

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
        output_path=output_path,
        warnings=warnings,
    )
