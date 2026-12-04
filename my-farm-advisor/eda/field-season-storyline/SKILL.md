---
name: field-season-storyline
description: >
  Build a static four-panel field-season storyline for one agricultural field
  across 2021-2025: Sentinel-2 NDVI, daily precipitation, temperature and
  temperature extremes, and cumulative growing degree days. Produces one PNG
  per field-year with a shared seasonal date axis, using only runtime
  data-pipeline inputs.
version: 0.1.0
author: Clayton Young / Superior Byte Works, LLC (@borealBytes)
metadata:
  skill-author: Clayton Young / Superior Byte Works, LLC (@borealBytes)
  skill-version: "0.1.0"
---

# Field-Season Storyline

Use this workflow to turn one field's runtime data into a static, four-panel
season storyline across every available year.

## When to use

- A report needs one consistent seasonal view of NDVI, rainfall, temperature,
  and heat accumulation for a single field.
- You need one image per field-year (for example 2021 through 2025) for a
  slide deck, PDF, or assignment submission.
- You need a defensible Sentinel-2 NDVI series that handles the processing
  baseline 04.00 BOA offset instead of silently biasing 2022+ values low.

## Status

- **Phase 1A (NDVI validation): complete.** Metadata-driven reflectance
  conversion, tests, and a before/after validation command are in place.
- **Phase 1B (dashboard renderer): complete.** `src/render_storyline.py`
  writes one four-panel PNG per field-year plus a run manifest.
- **Phase 1C–1E (refinements): complete.** American units (in, °F, °F·day),
  precipitation and temperature event detection, NDVI temporal analytics,
  3–5 automated cautious storylines, event shading, a seasonal summary header,
  and a machine-readable `event_summary.json`.

## Start here

- [GUIDE.md](GUIDE.md) — inputs, offset rules, seasonal axis, panel spec, outputs.
- [AGENTS.md](AGENTS.md) — runtime contract and local edit rules.
- [PROVENANCE.md](PROVENANCE.md) — source products, retrieval record, and caveats.
- [references/sentinel2-boa-offset.md](references/sentinel2-boa-offset.md) — the
  baseline/offset evidence and the exact conversion rule.
- [README.md](README.md) — quick start and layout.

## Core rules

- Read inputs from `${DATA_PIPELINE_DATA_ROOT}/data-pipeline` only.
- Report American agronomic units: inches, °F, and seasonal °F·day GDU (base
  50 °F, cap 86 °F). Keep the metric equivalent and verify totals.
- Use Sentinel-2 scenes only; do not mix Landsat composites into the NDVI panel.
- Resolve the BOA offset per scene from `scene_metadata.json`; never infer it
  from the calendar year.
- Require 50 % valid field coverage by default (configurable) and report
  rejected observations and observation gaps.
- Detect and export precipitation, temperature, and NDVI events; consolidate
  overlapping events before shading or export. Distinguish significant (>= 1 in)
  from heavy (>= 2 in) daily rainfall and keep consecutive-day and rolling
  14-day low-rain metrics separate; neither is a confirmed drought call.
- Generate 3–5 cautious storylines that separate measured conditions from
  potential implications.
- Preserve the original `_red.tif`, `_nir.tif`, `_scl.tif`, and `_ndvi.tif`
  files. Recompute NDVI into a derived output instead.
- Use annual CDL tables under the farm `derived/tables/` directory, not the
  stale `ndvi_year_crop_join.csv`.

## Commands

```bash
export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime

# One-time per field: fetch only STAC item metadata for the manifest scenes.
python src/harvest_scene_metadata.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313

# Validate raw-DN vs metadata-corrected NDVI for every scene.
python src/validate_ndvi.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313

# Render one four-panel PNG per field-year (2021-2025) plus a run manifest.
python src/render_storyline.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313 \
  --years 2021 2022 2023 2024 2025

# Unit tests (offline; no runtime required).
python -m unittest discover -s src/tests
```
