"""Compute corrected per-scene field NDVI for the storyline NDVI panel.

This is the Phase 1B consumer of the Phase 1A conversion. It reads the Sentinel
manifest and the per-scene metadata sidecar, applies the resolved band encoding,
masks clouds and non-field pixels, and returns one summary row per usable
scene. Original rasters are only read, never modified.

The same scene-quality filter used by the validation command applies here:
scenes with fewer than ``min_valid_fraction`` valid inside-field pixels are
dropped and reported, not silently plotted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.warp import Resampling, reproject

from .sentinel_metadata import SceneMetadataStore, sidecar_path_for_field
from .sentinel_ndvi import compute_ndvi

SENTINEL_CLOUD_CLASSES = (3, 8, 9, 10, 11)
DEFAULT_MIN_VALID_FRACTION = 0.20


@dataclass(frozen=True)
class SceneNDVI:
    scene_id: str
    scene_date: str
    year: int
    mean_ndvi: float
    median_ndvi: float
    valid_fraction: float
    valid_pixels: int
    processing_baseline: Optional[str]
    boa_add_offset: float
    encoding_source: str
    cloud_cover: Optional[float]


@dataclass(frozen=True)
class DroppedScene:
    scene_id: str
    scene_date: str
    year: int
    reason: str
    valid_fraction: float


def _resolve_asset(
    scene: dict,
    scene_dir: Path,
    stamp: str,
    kind: str,
    data_root: Path,
) -> Path:
    raw = (scene.get("raw_tiffs") or {}).get(kind)
    if raw:
        candidate = data_root / raw
        if candidate.exists():
            return candidate
    exact = scene_dir / f"sentinel_{stamp}_{kind}.tif"
    if exact.exists():
        return exact
    matches = sorted(scene_dir.glob(f"*_{kind}*.tif"))
    if matches:
        return matches[0]
    raise FileNotFoundError(f"No {kind} raster in {scene_dir}")


def _resample_like(source_path: Path, reference_path: Path) -> np.ndarray:
    with rasterio.open(reference_path) as reference:
        profile = reference.profile
    destination = np.zeros((profile["height"], profile["width"]), dtype="uint8")
    with rasterio.open(source_path) as source:
        reproject(
            source=rasterio.band(source, 1),
            destination=destination,
            src_transform=source.transform,
            src_crs=source.crs,
            dst_transform=profile["transform"],
            dst_crs=profile["crs"],
            resampling=Resampling.nearest,
        )
    return destination


def _read_scene(
    scene: dict,
    scene_dir: Path,
    stamp: str,
    boundary: gpd.GeoDataFrame,
    data_root: Path,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    red_path = _resolve_asset(scene, scene_dir, stamp, "red", data_root)
    nir_path = _resolve_asset(scene, scene_dir, stamp, "nir", data_root)
    scl_path = _resolve_asset(scene, scene_dir, stamp, "scl", data_root)

    with rasterio.open(red_path) as source:
        red = source.read(1).astype("float64")
        transform, crs = source.transform, source.crs
        shape = (source.height, source.width)
    with rasterio.open(nir_path) as source:
        nir = source.read(1).astype("float64")
    scl = _resample_like(scl_path, red_path)

    geometry = boundary.to_crs(crs).geometry.iloc[0]
    inside = ~geometry_mask([geometry], out_shape=shape, transform=transform, invert=False)
    return red, nir, scl, inside


def load_sentinel_manifest(field_dir: Path) -> dict:
    manifest_path = Path(field_dir) / "satellite" / "sentinel" / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Sentinel manifest not found: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def compute_field_ndvi_series(
    field_dir: Path,
    boundary_path: Path,
    data_root: Path,
    store: SceneMetadataStore,
    *,
    years: Optional[Iterable[int]] = None,
    min_valid_fraction: float = DEFAULT_MIN_VALID_FRACTION,
) -> tuple[list[SceneNDVI], list[DroppedScene]]:
    """Return corrected per-scene NDVI summaries and dropped scenes.

    ``data_root`` is the runtime ``data-pipeline`` root used to resolve manifest
    asset paths.
    """

    field_dir = Path(field_dir)
    data_root = Path(data_root)
    manifest = load_sentinel_manifest(field_dir)
    boundary = gpd.read_file(boundary_path)
    year_filter = set(int(year) for year in years) if years else None

    kept: list[SceneNDVI] = []
    dropped: list[DroppedScene] = []
    for year_entry in manifest.get("years", []):
        year = int(year_entry.get("year"))
        if year_filter is not None and year not in year_filter:
            continue
        for scene in year_entry.get("scenes", []):
            scene_id = scene.get("scene_id")
            scene_date = scene.get("scene_date")
            if not scene_id or not scene_date:
                continue
            stamp = scene_date.replace("-", "")
            scene_dir = field_dir / "satellite" / "sentinel" / str(year) / f"sentinel_{stamp}"
            if not scene_dir.is_dir():
                dropped.append(
                    DroppedScene(
                        scene_id=scene_id,
                        scene_date=scene_date,
                        year=year,
                        reason="scene directory missing",
                        valid_fraction=0.0,
                    )
                )
                continue

            red, nir, scl, inside = _read_scene(
                scene, scene_dir, stamp, boundary, data_root
            )
            valid = (
                inside
                & (red > 0)
                & (nir > 0)
                & ~np.isin(scl, SENTINEL_CLOUD_CLASSES)
            )
            inside_pixels = int(inside.sum())
            valid_pixels = int(valid.sum())
            valid_fraction = (
                float(valid_pixels / inside_pixels) if inside_pixels else 0.0
            )
            if valid_fraction < min_valid_fraction:
                dropped.append(
                    DroppedScene(
                        scene_id=scene_id,
                        scene_date=scene_date,
                        year=year,
                        reason=f"valid fraction {valid_fraction:.3f} < {min_valid_fraction:.2f}",
                        valid_fraction=valid_fraction,
                    )
                )
                continue

            encoding = store.encoding(scene_id)
            ndvi = compute_ndvi(red, nir, encoding, valid_mask=valid)
            values = ndvi[valid]
            kept.append(
                SceneNDVI(
                    scene_id=scene_id,
                    scene_date=scene_date,
                    year=year,
                    mean_ndvi=float(np.mean(values)),
                    median_ndvi=float(np.median(values)),
                    valid_fraction=valid_fraction,
                    valid_pixels=valid_pixels,
                    processing_baseline=encoding.processing_baseline,
                    boa_add_offset=encoding.red_offset,
                    encoding_source=encoding.source,
                    cloud_cover=scene.get("cloud_cover"),
                )
            )

    kept.sort(key=lambda row: row.scene_date)
    dropped.sort(key=lambda row: row.scene_date)
    return kept, dropped


def default_sidecar(field_dir: Path) -> Path:
    return sidecar_path_for_field(Path(field_dir))
