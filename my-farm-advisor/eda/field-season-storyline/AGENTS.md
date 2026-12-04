# Local Instructions

## Purpose

This folder owns the field-season storyline workflow: one field, all available
years, four panels (Sentinel NDVI, daily precipitation, temperature/extremes,
cumulative GDD) on a shared seasonal axis.

## Safe edit scope

Edits should stay in this folder and its children unless the user explicitly
asks for a broader change. Do not change the umbrella `SKILL.md`, sibling EDA
workflows, the shared data-pipeline, or root policy from this subskill.

## Runtime contract

- `DATA_PIPELINE_DATA_ROOT` is required and must be an absolute path.
- Runtime base is `${DATA_PIPELINE_DATA_ROOT}/data-pipeline`.
- Read field weather, boundaries, Sentinel scenes, and CDL tables from the
  runtime tree; never copy raw runtime assets into the repository.
- Use the existing runtime path helpers (`lib.paths`) rather than hand-building
  grower/farm/field paths.
- Write generated outputs under `shared/eda/field-season-storyline/` or an
  explicit `--out` path. Do not write inside a grower tree.

## NDVI rules (non-negotiable)

- Resolve the Sentinel-2 BOA offset per scene from
  `satellite/sentinel/scene_metadata.json`.
- Never infer the offset from the calendar year. Reprocessed scenes break that
  assumption.
- Never apply a second offset to a product whose metadata says
  `harmonized: true`.
- Preserve `_red.tif`, `_nir.tif`, `_scl.tif`, and legacy `_ndvi.tif` files.
- Use Sentinel scenes only. Do not mix the Landsat+Sentinel composites into the
  NDVI panel.
- Apply the scene valid-fraction filter (default 0.20) and report dropped
  scenes.

## Crop rules

- Read the annual CDL CSV from the farm `derived/tables/` directory.
- Use the dominant `crop_name` by `pct`.
- Do not use the generic boundary `crop_name` or the stale
  `ndvi_year_crop_join.csv`.

## Local validation

```bash
export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
cd my-farm-advisor/eda/field-season-storyline
python -m unittest discover -s src/tests
python src/validate_ndvi.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313
python src/render_storyline.py \
  --grower-slug illinois-grower \
  --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313 --years 2021 2022 2023 2024 2025
```

## Local-delta-only reminder

This nested `AGENTS.md` records only instructions that differ from the parent or
root files. Do not duplicate root-wide asset, vendor, or validation policy here.
