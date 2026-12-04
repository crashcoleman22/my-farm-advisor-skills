# Field-Season Storyline

Static, four-panel field-season dashboards for one field across 2021–2025:

1. Sentinel-2 NDVI on actual observation dates
2. Daily, cumulative, and monthly precipitation (inches)
3. Daily maximum and minimum temperature (°F) with frost and heat events
4. Seasonal cumulative growing degree units (°F·day)

All four panels share one March 1–November 30 date axis and the workflow emits
one image per field-year with a seasonal summary header and subtle event shading.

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

# 3. Render four-panel PNGs for 2021-2025 plus event summaries.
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
The PNGs, `event_summary.json`, and `storyline_manifest.json` are written to
`.../field-season-storyline/<field_slug>/`. All paths inside those JSON files are
relative to the data-pipeline root, so they are portable between machines.

The Assignment 3 submission artifacts for `osm-1499460313` (five PNGs plus the
JSON summaries) are committed under
[`examples/osm-1499460313/output/`](examples/osm-1499460313/output/).

## Analysis highlights

- **Units:** precipitation in inches, temperature in °F, seasonal GDU in
  °F·day (base 50 °F, cap 86 °F). Verified `GDU_F = GDD_C × 1.8` and
  `in = mm ÷ 25.4` against the source weather CSV.
- **Precipitation events:** significant day (>= 1.00 in), heavy day
  (>= 2.00 in), excessive 7-day (>= 3.00 in), consecutive low rainfall
  (>= 14 days < 0.10 in/day), and rolling 14-day low rainfall (< 0.25 in),
  consolidated to avoid clutter. Low-rain metrics are measured deficits, not
  drought declarations.
- **Temperature events:** days >= 90/95 °F, extended heat (>= 3 days
  >= 90 °F), frost (<= 32 °F), freeze (<= 28 °F), first fall frost/freeze.
- **NDVI analytics:** 50 % default valid coverage, peak, rapid canopy
  development, midseason and late-season declines, elapsed-day rates,
  observation gaps, and rejected observations.
- **Storylines:** 3–5 cautious, evidence-based observations per year with
  temporal associations labeled as such rather than causal claims.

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
├── examples/
│   └── osm-1499460313/          # committed Assignment 3 PNGs + JSON summaries
│       ├── README.md
│       └── output/
└── src/
    ├── harvest_scene_metadata.py
    ├── validate_ndvi.py
    ├── render_storyline.py
    ├── storyline/
    │   ├── sentinel_ndvi.py
    │   ├── sentinel_metadata.py
    │   ├── units.py
    │   ├── ndvi_series.py
    │   ├── ndvi_analysis.py
    │   ├── events.py
    │   ├── weather.py
    │   ├── crop_table.py
    │   ├── storylines.py
    │   └── dashboard.py
    └── tests/
        ├── test_sentinel_ndvi.py
        ├── test_storyline.py
        ├── test_events.py
        └── test_ndvi_analysis.py
```

## Status

Phase 1A (NDVI validation), Phase 1B (four-panel renderer), and Phase 1C–1E
(American units, event detection, NDVI analytics, automated storylines, and
machine-readable summaries) are complete. The renderer emits
`osm-1499460313_2021.png` through `_2025.png`, `event_summary.json`, and
`storyline_manifest.json` under the runtime `shared/eda` output directory.
