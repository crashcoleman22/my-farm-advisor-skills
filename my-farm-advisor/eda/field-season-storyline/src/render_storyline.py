#!/usr/bin/env python3
"""Render four-panel field-season storyline PNGs for one field-year set.

Reads only runtime data-pipeline inputs, resolves the Sentinel-2 BOA offset per
scene from the metadata sidecar, detects agronomic events, generates cautious
seasonal observations, and writes one PNG per year plus machine-readable
manifests. Original rasters are never modified.

Example::

    export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
    python src/render_storyline.py \
        --grower-slug illinois-grower \
        --farm-slug illinois-demo-farm \
        --field-slug osm-1499460313 \
        --years 2021 2022 2023 2024 2025
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.crop_table import dominant_crop  # noqa: E402
from storyline.dashboard import compute_shared_scales, render_storyline  # noqa: E402
from storyline.events import (  # noqa: E402
    PrecipitationThresholds,
    TemperatureThresholds,
    analyze_precipitation,
    analyze_temperature,
)
from storyline.ndvi_analysis import NDVIThresholds, analyze_ndvi  # noqa: E402
from storyline.ndvi_series import compute_field_ndvi_series  # noqa: E402
from storyline.sentinel_metadata import SIDECAR_FILENAME, load_scene_metadata  # noqa: E402
from storyline.storylines import build_storylines  # noqa: E402
from storyline.weather import load_daily_weather, prepare_season  # noqa: E402

DEFAULT_YEARS = (2021, 2022, 2023, 2024, 2025)
RUN_SLUG = "field-season-storyline"


def _runtime_paths() -> dict:
    data_root = os.environ.get("DATA_PIPELINE_DATA_ROOT")
    if not data_root:
        raise SystemExit(
            "DATA_PIPELINE_DATA_ROOT is required (absolute path to the runtime root)."
        )
    runtime_root = Path(data_root)
    scripts = runtime_root / "data-pipeline" / "src" / "scripts"
    if not scripts.is_dir():
        raise SystemExit(f"Runtime scripts directory not found: {scripts}")
    for candidate in (scripts, scripts / "lib"):
        if str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    from lib import paths  # noqa: PLC0415

    return {"paths": paths, "runtime_root": runtime_root}


def _crop_table_for_year(tables_dir: Path, year: int) -> Path:
    matches = sorted(tables_dir.glob(f"*_{year}_cdl.csv"))
    if not matches:
        raise SystemExit(f"No annual CDL table for {year} in {tables_dir}")
    return matches[0]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--grower-slug", default=os.environ.get("AG_GROWER_SLUG", "illinois-grower")
    )
    parser.add_argument(
        "--farm-slug", default=os.environ.get("AG_FARM_SLUG", "illinois-demo-farm")
    )
    parser.add_argument(
        "--field-slug", default=os.environ.get("AG_FIELD_SLUG", "osm-1499460313")
    )
    parser.add_argument(
        "--years",
        type=int,
        nargs="+",
        default=list(DEFAULT_YEARS),
        help="Field-years to render (default: 2021 2022 2023 2024 2025).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: shared/eda/field-season-storyline/<field>).",
    )
    parser.add_argument("--scene-metadata", type=Path, default=None)
    parser.add_argument(
        "--min-valid-fraction",
        type=float,
        default=0.50,
        help="Drop scenes below this inside-field valid fraction (default: 0.50).",
    )
    parser.add_argument(
        "--significant-rain-in",
        type=float,
        default=1.0,
        help="Daily total for a significant rainfall event (default: 1.0 in).",
    )
    parser.add_argument(
        "--heavy-rain-in",
        type=float,
        default=2.0,
        help="Daily total for a heavy rainfall event (default: 2.0 in).",
    )
    parser.add_argument("--excessive-7day-in", type=float, default=3.0)
    parser.add_argument("--low-rain-day-in", type=float, default=0.10)
    parser.add_argument("--min-low-rain-days", type=int, default=14)
    parser.add_argument(
        "--low-14day-in",
        type=float,
        default=0.25,
        help="Flag rolling 14-day rainfall totals below this (default: 0.25 in).",
    )
    parser.add_argument("--observation-gap-days", type=int, default=45)
    parser.add_argument("--dpi", type=int, default=160)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    runtime = _runtime_paths()
    paths = runtime["paths"]
    data_pipeline_root = runtime["runtime_root"] / "data-pipeline"

    def portable_path(path: Path) -> str:
        """Express a runtime path relative to the data-pipeline root.

        Keeps ``event_summary.json`` free of machine-specific absolute paths so
        the committed summary and manifest are portable.
        """

        try:
            return path.resolve().relative_to(
                data_pipeline_root.resolve()
            ).as_posix()
        except ValueError:
            return path.name

    field_dir = paths.field_dir(args.grower_slug, args.farm_slug, args.field_slug)
    boundary_path = paths.field_boundary_path(
        args.grower_slug, args.farm_slug, args.field_slug
    )
    weather_path = paths.field_weather_path(
        args.grower_slug, args.farm_slug, args.field_slug
    )
    tables_dir = paths.farm_tables_dir(args.grower_slug, args.farm_slug)
    sidecar = args.scene_metadata or (
        field_dir / "satellite" / "sentinel" / SIDECAR_FILENAME
    )
    if not sidecar.exists():
        raise SystemExit(
            f"Scene metadata sidecar not found: {sidecar}. Run harvest_scene_metadata.py first."
        )

    years = sorted(set(int(year) for year in args.years))
    store = load_scene_metadata(sidecar)
    weather = load_daily_weather(weather_path)
    scenes, dropped = compute_field_ndvi_series(
        field_dir,
        boundary_path,
        data_pipeline_root,
        store,
        years=years,
        min_valid_fraction=args.min_valid_fraction,
    )

    precip_thresholds = PrecipitationThresholds(
        significant_day_in=args.significant_rain_in,
        heavy_day_in=args.heavy_rain_in,
        excessive_7day_in=args.excessive_7day_in,
        low_rain_day_in=args.low_rain_day_in,
        min_low_rain_days=args.min_low_rain_days,
        low_14day_total_in=args.low_14day_in,
    )
    temp_thresholds = TemperatureThresholds()
    ndvi_thresholds = NDVIThresholds(observation_gap_days=args.observation_gap_days)

    seasons = {year: prepare_season(weather, year) for year in years}
    scales = compute_shared_scales(seasons.values())

    out_dir = args.out or (paths.shared_eda_dir() / RUN_SLUG / args.field_slug)
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for year in years:
        crop = dominant_crop(_crop_table_for_year(tables_dir, year), args.field_slug)
        season = seasons[year]
        precip = analyze_precipitation(season, precip_thresholds)
        temp = analyze_temperature(season, temp_thresholds)
        year_scenes = [scene for scene in scenes if scene.year == year]
        ndvi = analyze_ndvi(year_scenes, ndvi_thresholds)
        storylines = build_storylines(
            year=year,
            crop_label=crop.label,
            scenes=year_scenes,
            precip=precip,
            temp=temp,
            ndvi=ndvi,
        )
        output_path = out_dir / f"{args.field_slug}_{year}.png"
        result = render_storyline(
            field_slug=args.field_slug,
            year=year,
            crop=crop,
            scenes=scenes,
            dropped=dropped,
            weather=season,
            precip=precip,
            temp=temp,
            ndvi=ndvi,
            storylines=storylines,
            output_path=output_path,
            scales=scales,
            farm_label=f"{args.grower_slug} / {args.farm_slug}",
            dpi=args.dpi,
        )
        results.append(
            {**result.to_manifest(), "output_png": output_path.name}
        )
        print(
            f"{year}: {crop.label} | {len(result.scenes)} scenes | "
            f"{len(result.dropped)} dropped | rain {precip.total_in:.1f} in | "
            f"GDU {season.gdd_total_f:,.0f} | {output_path}"
        )
        for scene in result.dropped:
            print(f"   dropped {scene.scene_date}: {scene.reason}")

    event_summary = {
        "field_slug": args.field_slug,
        "grower_slug": args.grower_slug,
        "farm_slug": args.farm_slug,
        "years": years,
        "season_window": "03-01 to 11-30",
        "units": {
            "precipitation": "in",
            "temperature": "degF",
            "gdu": "degF-day",
            "ndvi": "unitless",
        },
        "thresholds": {
            "min_valid_fraction": args.min_valid_fraction,
            "significant_rain_in": args.significant_rain_in,
            "heavy_rain_in": args.heavy_rain_in,
            "excessive_7day_in": args.excessive_7day_in,
            "low_rain_day_in": args.low_rain_day_in,
            "min_low_rain_days": args.min_low_rain_days,
            "low_14day_in": args.low_14day_in,
            "heat_day_f": temp_thresholds.heat_day_f,
            "extreme_heat_day_f": temp_thresholds.extreme_heat_day_f,
            "heat_wave_min_days": temp_thresholds.heat_wave_min_days,
            "frost_f": temp_thresholds.frost_f,
            "freeze_f": temp_thresholds.freeze_f,
            "observation_gap_days": args.observation_gap_days,
        },
        "scene_metadata_source": portable_path(sidecar),
        "retrieved_at": store.retrieved_at,
        "years_detail": results,
    }
    event_path = out_dir / "event_summary.json"
    event_path.write_text(json.dumps(event_summary, indent=2) + "\n", encoding="utf-8")

    manifest_path = out_dir / "storyline_manifest.json"
    manifest_path.write_text(json.dumps(event_summary, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {event_path}")
    print(f"Wrote {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
