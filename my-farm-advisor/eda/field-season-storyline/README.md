# Field-Season Storyline

Static, four-panel field-season dashboards for one field across 2021–2025:

1. Sentinel-2 NDVI
2. Daily precipitation
3. Temperature (mean, minimum, maximum)
4. Cumulative growing degree days

All four panels share one seasonal date axis and the workflow emits one image
per field-year.

## Assignment context

- Grower: `illinois-grower`
- Farm: `illinois-demo-farm`
- Field: `osm-1499460313` (340.6 ac, Iroquois County, Illinois)
- Prototype year: **2022** (corn, 97.5 % CDL)
- Target years: **2021–2025**

## Phase 1A result: the BOA offset is real and per-scene

The existing pipeline computed NDVI from raw uint16 DN and never applied the
Sentinel-2 L2A additive BOA offset. The offset cancels in the *scale* but not in
NDVI, so 2022+ NDVI was biased low.

Representative `osm-1499460313` results (median NDVI inside the field, cloud
masked):

| Scene | Baseline | Legacy raw DN | Metadata-corrected | Δ median |
|---|---|---|---|---|
| 2021-08-28 | 03.00 | 0.9048 | 0.9048 | 0.0000 |
| 2022-07-09 | 04.00 | 0.6141 | 0.8930 | +0.2789 |
| 2022-08-18 | 04.00 | 0.6159 | 0.8913 | +0.2754 |
| 2022-09-27 | 05.10 (reprocessed 2024) | 0.3938 | 0.6537 | +0.2600 |
| 2023-07-19 | 05.09 | 0.5790 | 0.8267 | +0.2478 |
| 2024-07-13 | 05.10 | 0.6246 | 0.8981 | +0.2735 |
| 2025-08-09 | 05.11 | 0.6932 | 0.9331 | +0.2399 |

The corrected 2022–2025 peaks now match the un-offset 2021 peak (~0.90),
which is the strongest independent check that the correction is right.

## Quick start

```bash
export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
cd my-farm-advisor/eda/field-season-storyline

# 1. Harvest authoritative per-scene metadata (STAC item metadata only).
python src/harvest_scene_metadata.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313

# 2. Validate legacy vs corrected NDVI.
python src/validate_ndvi.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313

# 3. Render four-panel PNGs for 2021-2025 plus a run manifest.
python src/render_storyline.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313 \
  --years 2021 2022 2023 2024 2025

# 4. Unit tests.
python -m unittest discover -s src/tests
```

The validation CSV is written under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/shared/eda/field-season-storyline/`.
The PNGs and `storyline_manifest.json` are written to
`.../field-season-storyline/<field_slug>/`.

## Layout

```
field-season-storyline/
├── SKILL.md
├── README.md
├── GUIDE.md
├── AGENTS.md
├── PROVENANCE.md
├── references/
│   └── sentinel2-boa-offset.md
└── src/
    ├── harvest_scene_metadata.py
    ├── validate_ndvi.py
    ├── render_storyline.py
    ├── storyline/
    │   ├── sentinel_ndvi.py
    │   ├── sentinel_metadata.py
    │   ├── ndvi_series.py
    │   ├── weather.py
    │   ├── crop_table.py
    │   └── dashboard.py
    └── tests/
        ├── test_sentinel_ndvi.py
        └── test_storyline.py
```

## Status

Phase 1A (NDVI validation) and Phase 1B (four-panel renderer) are complete.
The renderer emits `osm-1499460313_2021.png` through `_2025.png` plus
`storyline_manifest.json` under the runtime `shared/eda` output directory.
