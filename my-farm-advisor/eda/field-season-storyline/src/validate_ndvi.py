#!/usr/bin/env python3
"""Validate Sentinel-2 BOA-offset handling on one field.

Produces a before/after table for every Sentinel scene in the field manifest:

* ``legacy_*`` reproduces the pre-fix pipeline NDVI (raw DN, no offset)
* ``corrected_*`` uses the metadata-resolved reflectance encoding

The original ``_ndvi.tif`` files are never modified. The command writes a CSV
under ``shared/eda`` by default and prints a compact table.

Example::

    export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
    python src/validate_ndvi.py \
        --grower-slug illinois-grower \
        --farm-slug illinois-demo-farm \
        --field-slug osm-1499460313
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.sentinel_metadata import (  # noqa: E402
    load_scene_metadata,
    sidecar_path_for_field,
)
from storyline.sentinel_ndvi import (  # noqa: E402
    compute_legacy_raw_ndvi,
    compute_ndvi,
)

SENTINEL_CLOUD_CLASSES = (3, 8, 9, 10, 11)


def _runtime_paths() -> tuple[Path, Path, Path, Path]:
    data_root = os.environ.get("DATA_PIPELINE_DATA_ROOT")
    if not data_root:
        raise SystemExit(
            "DATA_PIPELINE_DATA_ROOT is required (absolute path to the runtime root)."
        )
    scripts = Path(data_root) / "data-pipeline" / "src" / "scripts"
    if not scripts.is_dir():
        raise SystemExit(f"Runtime scripts directory not found: {scripts}")
    for candidate in (scripts, scripts / "lib"):
        if str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    from lib.paths import (  # noqa: PLC0415
        field_boundary_path,
        field_dir,
        field_satellite_dir,
    )

    return field_dir, field_boundary_path, field_satellite_dir, Path(data_root)


def _resample_scl_to_red(scl_path: Path, red_path: Path) -> np.ndarray:
    with rasterio.open(red_path) as red_src:
        profile = red_src.profile
    destination = np.zeros((profile["height"], profile["width"]), dtype="uint8")
    with rasterio.open(scl_path) as scl_src:
        reproject(
            source=rasterio.band(scl_src, 1),
            destination=destination,
            src_transform=scl_src.transform,
            src_crs=scl_src.crs,
            dst_transform=profile["transform"],
            dst_crs=profile["crs"],
            resampling=Resampling.nearest,
        )
    return destination


def _scene_arrays(
    scene_dir: Path, stamp: str, boundary: gpd.GeoDataFrame
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    red_path = scene_dir / f"sentinel_{stamp}_red.tif"
    nir_path = scene_dir / f"sentinel_{stamp}_nir.tif"
    scl_path = scene_dir / f"sentinel_{stamp}_scl.tif"
    with rasterio.open(red_path) as src:
        red = src.read(1).astype("float64")
        transform, crs, shape = src.transform, src.crs, (src.height, src.width)
    with rasterio.open(nir_path) as src:
        nir = src.read(1).astype("float64")
    scl = _resample_scl_to_red(scl_path, red_path)
    geometry = boundary.to_crs(crs).geometry.iloc[0]
    inside = ~geometry_mask([geometry], out_shape=shape, transform=transform, invert=False)
    return red, nir, scl, inside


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
    parser.add_argument("--scene-metadata", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    field_dir, boundary_path, satellite_dir, data_root = _runtime_paths()

    field_path = field_dir(args.grower_slug, args.farm_slug, args.field_slug)
    manifest_path = satellite_dir(
        args.grower_slug, args.farm_slug, args.field_slug
    ) / "sentinel" / "manifest.json"
    sidecar = args.scene_metadata or sidecar_path_for_field(field_path)
    store = load_scene_metadata(sidecar)
    boundary = gpd.read_file(boundary_path(args.grower_slug, args.farm_slug, args.field_slug))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    rows: list[dict[str, object]] = []
    for year_entry in manifest.get("years", []):
        for scene in year_entry.get("scenes", []):
            scene_id = scene["scene_id"]
            scene_date = scene["scene_date"]
            stamp = scene_date.replace("-", "")
            scene_dir = field_path / "satellite" / "sentinel" / str(year_entry["year"]) / (
                f"sentinel_{stamp}"
            )
            if not scene_dir.is_dir():
                continue
            red, nir, scl, inside = _scene_arrays(scene_dir, stamp, boundary)
            valid = inside & (red > 0) & (nir > 0) & ~np.isin(scl, SENTINEL_CLOUD_CLASSES)
            if not valid.any():
                continue
            encoding = store.encoding(scene_id)
            legacy = compute_legacy_raw_ndvi(red, nir, valid_mask=valid)
            corrected = compute_ndvi(red, nir, encoding, valid_mask=valid)
            legacy_values = legacy[valid]
            corrected_values = corrected[valid]
            rows.append(
                {
                    "scene_id": scene_id,
                    "scene_date": scene_date,
                    "year": int(year_entry["year"]),
                    "processing_baseline": encoding.processing_baseline,
                    "boa_add_offset": encoding.red_offset,
                    "encoding_source": encoding.source,
                    "harmonized": encoding.harmonized,
                    "valid_pixels": int(valid.sum()),
                    "valid_fraction": round(float(valid.sum() / inside.sum()), 4),
                    "legacy_mean": round(float(np.mean(legacy_values)), 4),
                    "legacy_p50": round(float(np.median(legacy_values)), 4),
                    "legacy_p95": round(float(np.percentile(legacy_values, 95)), 4),
                    "corrected_mean": round(float(np.mean(corrected_values)), 4),
                    "corrected_p50": round(float(np.median(corrected_values)), 4),
                    "corrected_p95": round(float(np.percentile(corrected_values, 95)), 4),
                    "delta_p50": round(
                        float(np.median(corrected_values) - np.median(legacy_values)), 4
                    ),
                }
            )

    if not rows:
        raise SystemExit("No usable Sentinel scenes were found.")

    frame = pd.DataFrame(rows).sort_values("scene_date").reset_index(drop=True)
    out = args.out or (
        data_root
        / "data-pipeline"
        / "shared"
        / "eda"
        / "field-season-storyline"
        / f"{args.field_slug}_ndvi_validation.csv"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(out, index=False)

    pd.set_option("display.width", 240)
    pd.set_option("display.max_rows", 200)
    print(frame.to_string(index=False))

    yearly = (
        frame.groupby("year")
        .agg(
            scenes=("scene_id", "count"),
            mean_baseline=("processing_baseline", lambda s: ",".join(sorted(set(s)))),
            legacy_p50=("legacy_p50", "median"),
            corrected_p50=("corrected_p50", "median"),
            delta_p50=("delta_p50", "median"),
        )
        .reset_index()
    )
    print("\nSeasonal medians of scene medians")
    print(yearly.to_string(index=False))
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
