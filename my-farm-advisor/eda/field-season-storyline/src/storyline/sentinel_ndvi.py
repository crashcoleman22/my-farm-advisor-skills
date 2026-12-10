"""Metadata-driven Sentinel-2 L2A surface-reflectance and NDVI conversion.

Sentinel-2 L2A digital numbers (DN) relate to surface reflectance by::

    reflectance = (DN + boa_add_offset) * quantification_value

For processing baseline < 04.00 the additive offset is 0. For baseline >= 04.00
the offset is -1000 (the stored DN carries a +1000 bias). Because NDVI is a
ratio, the multiplicative scale cancels, but the additive offset does not::

    NDVI = (NIR - RED) / (NIR + RED + 2 * offset)   # equal band offsets

The offset therefore must be resolved per scene from authoritative metadata.
Calendar year is *not* a valid proxy: ESA reprocesses older acquisitions with
newer baselines (e.g. the 2022-09-27 scene over this field is baseline 05.10).

This module is intentionally dependency-light (numpy only) so it can be unit
tested without a runtime or raster I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

import numpy as np

SENTINEL_QUANTIFICATION_VALUE = 0.0001
BOA_OFFSET_MIN_BASELINE = 4.0
BOA_ADD_OFFSET = -1000.0


class SceneMetadataError(RuntimeError):
    """Raised when a defensible per-scene band encoding cannot be established."""


@dataclass(frozen=True)
class BandEncoding:
    """Resolved reflectance encoding for the red and NIR bands of one scene."""

    red_scale: float = SENTINEL_QUANTIFICATION_VALUE
    red_offset: float = 0.0
    nir_scale: float = SENTINEL_QUANTIFICATION_VALUE
    nir_offset: float = 0.0
    harmonized: bool = False
    processing_baseline: Optional[str] = None
    source: str = "explicit"


def _first_present(entry: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = entry.get(key)
        if value is not None:
            return value
    return None


def _baseline_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    try:
        return float(str(raw))
    except (TypeError, ValueError):
        return None


def _asset_band(entry: Mapping[str, Any], key: str, alternate: str) -> Mapping[str, Any]:
    """Return the first ``raster:bands`` record for an asset, if present."""
    assets = entry.get("assets") or {}
    asset = assets.get(key) or assets.get(alternate) or {}
    bands = asset.get("raster:bands") or []
    if bands and isinstance(bands, list) and isinstance(bands[0], Mapping):
        return bands[0]
    return {}


def _sidecar_asset_band(entry: Mapping[str, Any], key: str, alternate: str) -> Mapping[str, Any]:
    asset_bands = entry.get("asset_raster_bands") or {}
    record = asset_bands.get(key) or asset_bands.get(alternate) or {}
    return record if isinstance(record, Mapping) else {}


def resolve_band_encoding(entry: Mapping[str, Any]) -> BandEncoding:
    """Resolve a :class:`BandEncoding` from a scene metadata record.

    ``entry`` may be a compact sidecar record produced by this skill or a raw
    STAC item/properties mapping. Precedence is deliberately explicit so a
    harmonized product is never corrected twice:

    1. per-band ``red_offset`` / ``nir_offset`` overrides
    2. ``harmonized is True`` -> zero offset
    3. explicit ``boa_add_offset``
    4. asset ``raster:bands`` offset
    5. processing baseline (>= 04.00 -> -1000, else 0)

    If none of those signals exist, :class:`SceneMetadataError` is raised. The
    function never falls back to the acquisition calendar year.
    """

    baseline = _first_present(entry, "processing_baseline", "s2:processing_baseline")
    harmonized = _first_present(
        entry, "harmonized", "earthsearch:boa_offset_applied"
    )
    explicit_offset = _first_present(entry, "boa_add_offset")

    quantification = (
        _first_present(entry, "quantification_value") or SENTINEL_QUANTIFICATION_VALUE
    )
    quantification = float(quantification)

    raw_b04 = _asset_band(entry, "B04", "red")
    raw_b08 = _asset_band(entry, "B08", "nir")
    side_b04 = _sidecar_asset_band(entry, "B04", "red")
    side_b08 = _sidecar_asset_band(entry, "B08", "nir")
    b04 = raw_b04 or side_b04
    b08 = raw_b08 or side_b08

    # Scales: explicit per-band > asset raster:bands > quantification value.
    red_scale = _first_present(entry, "red_scale")
    nir_scale = _first_present(entry, "nir_scale")
    red_scale = float(red_scale) if red_scale is not None else (
        float(b04["scale"]) if b04.get("scale") is not None else quantification
    )
    nir_scale = float(nir_scale) if nir_scale is not None else (
        float(b08["scale"]) if b08.get("scale") is not None else quantification
    )

    # Offsets: explicit per-band > harmonized flag > explicit scene offset >
    # asset offset > processing baseline.
    red_offset = _first_present(entry, "red_offset")
    nir_offset = _first_present(entry, "nir_offset")

    source = "explicit"
    if red_offset is None or nir_offset is None:
        if harmonized is True:
            band_offset = 0.0
            source = "harmonized"
        elif explicit_offset is not None:
            band_offset = float(explicit_offset)
            source = "boa_add_offset"
        elif b04.get("offset") is not None or b08.get("offset") is not None:
            band_offset = 0.0
            source = "asset_raster_bands"
        else:
            baseline_value = _baseline_float(baseline)
            if baseline_value is None:
                raise SceneMetadataError(
                    "Scene metadata has no processing_baseline, harmonized flag, "
                    "boa_add_offset, or asset offset; refusing to infer a BOA "
                    "offset from the acquisition calendar year."
                )
            band_offset = (
                BOA_ADD_OFFSET if baseline_value >= BOA_OFFSET_MIN_BASELINE else 0.0
            )
            source = "processing_baseline"

        if red_offset is None:
            red_offset = (
                float(b04["offset"])
                if b04.get("offset") is not None
                else band_offset
            )
        if nir_offset is None:
            nir_offset = (
                float(b08["offset"])
                if b08.get("offset") is not None
                else band_offset
            )
    else:
        source = "explicit_band_offsets"

    return BandEncoding(
        red_scale=red_scale,
        red_offset=float(red_offset),
        nir_scale=nir_scale,
        nir_offset=float(nir_offset),
        harmonized=bool(harmonized) if harmonized is not None else False,
        processing_baseline=str(baseline) if baseline is not None else None,
        source=source,
    )


def dn_to_reflectance(
    dn: np.ndarray,
    *,
    scale: float,
    offset: float,
    nodata: Optional[float] = 0,
) -> np.ndarray:
    """Convert Sentinel-2 L2A DN to surface reflectance, preserving NaN fill."""
    array = np.asarray(dn, dtype="float64")
    valid = np.isfinite(array)
    if nodata is not None:
        valid &= array != nodata
    reflectance = (array + offset) * scale
    return np.where(valid, reflectance, np.nan)


def compute_ndvi(
    red_dn: np.ndarray,
    nir_dn: np.ndarray,
    encoding: BandEncoding,
    *,
    valid_mask: Optional[np.ndarray] = None,
    nodata: Optional[float] = 0,
) -> np.ndarray:
    """Compute NDVI from raw DN using the resolved band encoding."""
    red = dn_to_reflectance(
        red_dn, scale=encoding.red_scale, offset=encoding.red_offset, nodata=nodata
    )
    nir = dn_to_reflectance(
        nir_dn, scale=encoding.nir_scale, offset=encoding.nir_offset, nodata=nodata
    )
    denominator = nir + red
    valid = np.isfinite(red) & np.isfinite(nir) & (denominator != 0)
    if valid_mask is not None:
        valid &= np.asarray(valid_mask, dtype=bool)
    ndvi = np.full(red.shape, np.nan, dtype="float64")
    ndvi[valid] = (nir[valid] - red[valid]) / denominator[valid]
    return np.clip(ndvi, -1.0, 1.0)


def compute_legacy_raw_ndvi(
    red_dn: np.ndarray,
    nir_dn: np.ndarray,
    *,
    valid_mask: Optional[np.ndarray] = None,
    nodata: Optional[float] = 0,
) -> np.ndarray:
    """Reproduce the pre-fix pipeline NDVI (raw DN, no offset) for comparisons.

    This exists only to document the before/after delta. It is not used for the
    dashboard.
    """
    red = np.asarray(red_dn, dtype="float64")
    nir = np.asarray(nir_dn, dtype="float64")
    valid = np.isfinite(red) & np.isfinite(nir)
    if nodata is not None:
        valid &= (red != nodata) & (nir != nodata)
    if valid_mask is not None:
        valid &= np.asarray(valid_mask, dtype=bool)
    denominator = nir + red
    valid &= denominator != 0
    ndvi = np.full(red.shape, np.nan, dtype="float64")
    ndvi[valid] = (nir[valid] - red[valid]) / denominator[valid]
    return np.clip(ndvi, -1.0, 1.0)
