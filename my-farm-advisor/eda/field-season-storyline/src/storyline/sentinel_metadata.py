"""Load and harvest authoritative per-scene Sentinel-2 metadata sidecars.

The existing data-pipeline clips Sentinel-2 rasters but does not persist the
STAC processing baseline. Without that baseline the +1000 BOA offset introduced
in baseline 04.00 cannot be resolved defensibly, so this module maintains a
small, explicit sidecar next to the Sentinel manifest::

    <field>/satellite/sentinel/scene_metadata.json

The sidecar is metadata only (no imagery). It is generated once with
``harvest_scene_metadata.py`` and then read offline by the analysis code. The
resolver refuses to guess when metadata is missing.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import requests

from .sentinel_ndvi import (
    BOA_ADD_OFFSET,
    BOA_OFFSET_MIN_BASELINE,
    SENTINEL_QUANTIFICATION_VALUE,
    BandEncoding,
    SceneMetadataError,
    resolve_band_encoding,
)

DEFAULT_COLLECTION = "sentinel-2-l2a"
DEFAULT_STAC_ITEM_URL = (
    "https://planetarycomputer.microsoft.com/api/stac/v1/collections/"
    "{collection}/items/{scene_id}"
)
SIDECAR_FILENAME = "scene_metadata.json"
SIDECAR_NOTE = (
    "Authoritative per-scene ESA processing baseline resolved from the "
    "Planetary Computer STAC item metadata. Imagery is not stored here."
)


@dataclass(frozen=True)
class SceneMetadataStore:
    field_slug: str
    collection: str
    source: str
    retrieved_at: str
    scenes: Mapping[str, Mapping[str, Any]]
    path: Optional[Path] = None

    def has(self, scene_id: str) -> bool:
        return scene_id in self.scenes

    def entry(self, scene_id: str) -> Mapping[str, Any]:
        try:
            return self.scenes[scene_id]
        except KeyError as exc:
            raise SceneMetadataError(
                f"No metadata for scene {scene_id!r}. Run harvest_scene_metadata.py "
                "instead of guessing the BOA offset."
            ) from exc

    def encoding(self, scene_id: str) -> BandEncoding:
        return resolve_band_encoding(self.entry(scene_id))


def sidecar_path_for_field(field_dir: Path) -> Path:
    return Path(field_dir) / "satellite" / "sentinel" / SIDECAR_FILENAME


def load_scene_metadata(path: Path) -> SceneMetadataStore:
    path = Path(path)
    if not path.exists():
        raise SceneMetadataError(
            f"Scene metadata sidecar not found: {path}. Run "
            "harvest_scene_metadata.py to create it from authoritative STAC "
            "metadata; do not infer BOA offset from calendar year."
        )
    payload = json.loads(path.read_text(encoding="utf-8"))
    scenes = payload.get("scenes")
    if not isinstance(scenes, dict) or not scenes:
        raise SceneMetadataError(f"Scene metadata sidecar has no scenes: {path}")
    return SceneMetadataStore(
        field_slug=str(payload.get("field_slug", "")),
        collection=str(payload.get("collection", DEFAULT_COLLECTION)),
        source=str(payload.get("source", "")),
        retrieved_at=str(payload.get("retrieved_at", "")),
        scenes=scenes,
        path=path,
    )


def _asset_raster_bands(item: Mapping[str, Any], key: str, alternate: str) -> Mapping[str, Any]:
    assets = item.get("assets") or {}
    asset = assets.get(key) or assets.get(alternate) or {}
    bands = asset.get("raster:bands") or []
    if bands and isinstance(bands, list) and isinstance(bands[0], Mapping):
        return bands[0]
    return {}


def build_sidecar_entry(item: Mapping[str, Any]) -> dict[str, Any]:
    """Build a compact, resolver-friendly record from a STAC item."""
    properties = item.get("properties") or {}
    baseline = properties.get("s2:processing_baseline")
    harmonized = properties.get("earthsearch:boa_offset_applied")

    b04 = _asset_raster_bands(item, "B04", "red")
    b08 = _asset_raster_bands(item, "B08", "nir")
    asset_offsets = {
        key: {
            "scale": band.get("scale"),
            "offset": band.get("offset"),
        }
        for key, band in (("B04", b04), ("B08", b08))
        if band
    }

    if harmonized is True:
        boa_add_offset: Optional[float] = 0.0
    elif b04.get("offset") is not None or b08.get("offset") is not None:
        boa_add_offset = float(
            b04.get("offset") if b04.get("offset") is not None else b08["offset"]
        )
    elif baseline is not None and float(baseline) >= BOA_OFFSET_MIN_BASELINE:
        boa_add_offset = BOA_ADD_OFFSET
    elif baseline is not None:
        boa_add_offset = 0.0
    else:
        raise SceneMetadataError(
            f"STAC item {item.get('id', '<unknown>')!r} has no processing "
            "baseline, harmonized flag, or asset offset; cannot resolve the "
            "BOA offset defensibly."
        )

    quantification = b04.get("scale") or b08.get("scale") or SENTINEL_QUANTIFICATION_VALUE
    datetime_raw = properties.get("datetime") or ""
    scene_date = datetime_raw[:10] if datetime_raw else None

    return {
        "scene_date": scene_date,
        "processing_baseline": str(baseline) if baseline is not None else None,
        "harmonized": harmonized,
        "boa_add_offset": boa_add_offset,
        "quantification_value": float(quantification),
        "reflectance_conversion_factor": properties.get(
            "s2:reflectance_conversion_factor"
        ),
        "asset_raster_bands": asset_offsets or None,
    }


def fetch_stac_item(
    scene_id: str,
    *,
    collection: str = DEFAULT_COLLECTION,
    stac_item_url: str = DEFAULT_STAC_ITEM_URL,
    timeout: float = 60.0,
    attempts: int = 4,
    session: Optional[requests.Session] = None,
) -> dict[str, Any]:
    url = stac_item_url.format(collection=collection, scene_id=scene_id)
    request = (session or requests).get
    last_error: Optional[str] = None
    for attempt in range(attempts):
        try:
            response = request(url, timeout=timeout)
            if response.status_code == 200:
                return response.json()
            last_error = f"HTTP {response.status_code}"
        except requests.RequestException as exc:  # noqa: BLE001
            last_error = str(exc)
        if attempt + 1 < attempts:
            time.sleep(min(2**attempt, 10))
    raise SceneMetadataError(f"Failed to fetch STAC item {scene_id!r}: {last_error}")


def harvest_scene_metadata(
    scene_ids: Iterable[str],
    *,
    field_slug: str,
    collection: str = DEFAULT_COLLECTION,
    stac_item_url: str = DEFAULT_STAC_ITEM_URL,
    timeout: float = 60.0,
    session: Optional[requests.Session] = None,
) -> dict[str, Any]:
    scenes: dict[str, Any] = {}
    for scene_id in scene_ids:
        item = fetch_stac_item(
            scene_id,
            collection=collection,
            stac_item_url=stac_item_url,
            timeout=timeout,
            session=session,
        )
        entry = build_sidecar_entry(item)
        if entry.get("scene_date") is None:
            entry["scene_date"] = None
        scenes[scene_id] = entry
    return {
        "field_slug": field_slug,
        "collection": collection,
        "source": stac_item_url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "note": SIDECAR_NOTE,
        "scenes": scenes,
    }


def write_scene_metadata(path: Path, payload: Mapping[str, Any]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
