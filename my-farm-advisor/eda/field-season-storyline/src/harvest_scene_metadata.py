#!/usr/bin/env python3
"""Harvest authoritative per-scene Sentinel-2 processing metadata.

The data-pipeline clips Sentinel-2 rasters but does not persist the ESA
processing baseline. This command reads the field's Sentinel manifest, fetches
only the matching STAC *item metadata* (no imagery), and writes a small sidecar
next to the manifest::

    <field>/satellite/sentinel/scene_metadata.json

The analysis code reads that sidecar offline. Run this once per field when the
manifest is created or refreshed.

Example::

    export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
    python src/harvest_scene_metadata.py \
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

SRC = Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.sentinel_metadata import (  # noqa: E402
    DEFAULT_COLLECTION,
    DEFAULT_STAC_ITEM_URL,
    harvest_scene_metadata,
    sidecar_path_for_field,
    write_scene_metadata,
)


def _runtime_field_dir(grower_slug: str, farm_slug: str, field_slug: str) -> Path:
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
    from lib.paths import field_dir  # noqa: PLC0415

    return field_dir(grower_slug, farm_slug, field_slug)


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
        "--output",
        type=Path,
        default=None,
        help="Sidecar path (default: <field>/satellite/sentinel/scene_metadata.json)",
    )
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument("--stac-item-url", default=DEFAULT_STAC_ITEM_URL)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing sidecar (otherwise exit if it exists).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    field_dir = _runtime_field_dir(args.grower_slug, args.farm_slug, args.field_slug)
    manifest_path = field_dir / "satellite" / "sentinel" / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"Sentinel manifest not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    scene_ids = [
        scene["scene_id"]
        for year_entry in manifest.get("years", [])
        for scene in year_entry.get("scenes", [])
        if scene.get("scene_id")
    ]
    if not scene_ids:
        raise SystemExit(f"No Sentinel scenes found in {manifest_path}")

    output = args.output or sidecar_path_for_field(field_dir)
    if output.exists() and not args.force:
        print(f"Sidecar already exists: {output}")
        print("Use --force to re-harvest from STAC metadata.")
        return 0

    payload = harvest_scene_metadata(
        scene_ids,
        field_slug=args.field_slug,
        collection=args.collection,
        stac_item_url=args.stac_item_url,
        timeout=args.timeout,
    )
    write_scene_metadata(output, payload)
    print(f"Wrote {len(payload['scenes'])} scene records to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
