#!/usr/bin/env python3
"""Render four-panel field-season storyline PNGs for one field-year set.

Reads only runtime data-pipeline inputs, resolves the Sentinel-2 BOA offset per
scene from the metadata sidecar, and writes one PNG per year plus a run
manifest. Original rasters are never modified.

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

from storyline.crop_table import CropShare, dominant_crop  # noqa: E402
from storyline.dashboard import render_storyline  # noqa: E402
from storyline.ndvi_series import compute_field_ndvi_series  # noqa: E402
from storyline.sentinel_metadata import SIDECAR_FILENAME, load_scene_metadata  # noqa: E402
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
    parser.add_argument(
        "--scene-metadata",
        type=Path,
        default=None,
        help="Scene metadata sidecar (default: <field>/satellite/sentinel/scene_metadata.json).",
    )
    parser.add_argument(
        "--min-valid-fraction",
        type=float,
        default=0.20,
        help="Drop scenes below this inside-field valid fraction (default: 0.20).",
    )
    parser.add_argument("--dpi", type=int, default=160)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    runtime = _runtime_paths()
    paths = runtime["paths"]

    field_dir = paths.field_dir(args.grower_slug, args.farm_slug, args.field_slug)
    boundary_path = paths.field_boundary_path(
        args.grower_slug, args.farm_slug, args.field_slug
    )
    weather_path = paths.field_weather_path(
        args.grower_slug, args.farm_slug, args.field_slug
    )
    tables_dir = paths.farm_tables_dir(args.grower_slug, args.farm_slug)
    sidecar = args.scene_metadata or (field_dir / "satellite" / "sentinel" / SIDECAR_FILENAME)

    if not sidecar.exists():
        raise SystemExit(
            f"Scene metadata sidecar not found: {sidecar}. Run harvest_scene_metadata.py first."
        )

    store = load_scene_metadata(sidecar)
    weather = load_daily_weather(weather_path)
    scenes, dropped = compute_field_ndvi_series(
        field_dir,
        boundary_path,
        runtime["runtime_root"] / "data-pipeline",
        store,
        years=args.years,
        min_valid_fraction=args.min_valid_fraction,
    )

    out_dir = args.out or (
        paths.shared_eda_dir() / RUN_SLUG / args.field_slug
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for year in sorted(set(int(year) for year in args.years)):
        crop = dominant_crop(_crop_table_for_year(tables_dir, year), args.field_slug)
        season = prepare_season(weather, year)
        output_path = out_dir / f"{args.field_slug}_{year}.png"
        result = render_storyline(
            field_slug=args.field_slug,
            year=year,
            crop=crop,
            scenes=scenes,
            dropped=dropped,
            weather=season,
            output_path=output_path,
            farm_label=f"{args.grower_slug} / {args.farm_slug}",
            dpi=args.dpi,
        )
        results.append(result.to_manifest())
        print(
            f"{year}: {result.crop.label} | {len(result.scenes)} scenes | "
            f"{len(result.dropped)} dropped | {output_path}"
        )

    manifest = {
        "field_slug": args.field_slug,
        "grower_slug": args.grower_slug,
        "farm_slug": args.farm_slug,
        "years": sorted(int(year) for year in args.years),
        "season_window": "03-01 to 11-30",
        "scene_metadata_source": str(sidecar),
        "retrieved_at": store.retrieved_at,
        "min_valid_fraction": args.min_valid_fraction,
        "years_detail": results,
    }
    manifest_path = out_dir / "storyline_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
