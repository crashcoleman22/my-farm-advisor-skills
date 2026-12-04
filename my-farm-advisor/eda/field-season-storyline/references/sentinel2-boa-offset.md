# Sentinel-2 L2A BOA Offset: Evidence and Rule

## Problem

Sentinel-2 Level-2A surface-reflectance products changed at processing baseline
04.00 (2022-01-25). To keep digital numbers (DN) positive, ESA added a
**+1000 DN bias** to the red and NIR bands. The product metadata carries
`BOA_ADD_OFFSET = -1000`, so the true reflectance is:

```
reflectance = (DN + BOA_ADD_OFFSET) * quantification_value
```

The scale (`0.0001`) cancels in NDVI, but the offset does not:

```
NDVI_raw      = (NIR - RED) / (NIR + RED)
NDVI_correct  = ((NIR - 1000) - (RED - 1000)) / ((NIR - 1000) + (RED - 1000))
              = (NIR - RED) / (NIR + RED - 2000)
```

Ignoring the offset biases post-04.00 NDVI low. Over dense corn the error is
about −0.25 to −0.28 NDVI units.

## What the local rasters contain

The clipped scene TIFFs are `uint16` raw DN:

- `_scales = 1.0`, `_offsets = 0.0`
- no `raster:bands`, no `BOA_ADD_OFFSET` tag, no product XML
- the manifest stores only `scene_id`, `scene_date`, `cloud_cover`, `status`,
  `raw_tiffs`, and `ndvi_tif`

So the clipped rasters alone cannot tell you whether an offset applies. The
legacy `compute_sentinel_ndvi` compounded this by computing NDVI from raw DN
with no reflectance conversion at all.

## Reproducing the evidence

The sample that started this investigation used the Sentinel manifest scene IDs
and STAC `processing_baseline` values. Example medians inside `osm-1499460313`
(cloud-masked):

| Scene | Baseline | Legacy median | Corrected median |
|---|---|---|---|
| 2021-08-28 | 03.00 | 0.9048 | 0.9048 |
| 2022-07-09 | 04.00 | 0.6141 | 0.8930 |
| 2022-08-18 | 04.00 | 0.6159 | 0.8913 |
| 2022-09-27 | 05.10 | 0.3938 | 0.6537 |
| 2023-07-19 | 05.09 | 0.5790 | 0.8267 |
| 2024-07-13 | 05.10 | 0.6246 | 0.8981 |
| 2025-08-09 | 05.11 | 0.6932 | 0.9331 |

The corrected values agree across years; the legacy 2022+ values do not.

## Why calendar year is not a valid rule

ESA reprocesses older acquisitions with newer baselines. In this field:

| Acquisition | Scene ID suffix | Baseline |
|---|---|---|
| 2022-03-21 | `20220322T001912` | 04.00 |
| 2022-09-27 | `20240730T144156` | 05.10 |
| 2023-03-26 | `20230326T235805` | 05.09 |
| 2023-08-28 | `20241027T200604` | 05.10 |

Two 2022 scenes have different baselines because one was reprocessed in 2024.
Any `year >= 2022` shortcut would misclassify at least one scene.

## Resolution precedence

`resolve_band_encoding` applies, in order:

1. explicit per-band `red_offset` / `nir_offset`
2. `harmonized: true` → offset 0 (prevents double correction)
3. explicit `boa_add_offset`
4. asset-level `raster:bands` offset
5. `s2:processing_baseline` (>= 04.00 → −1000, otherwise 0)

If none exist, it raises `SceneMetadataError`. There is no calendar-year
fallback.

## Double-correction guard

If a source has already applied the offset, its DN are true DN and the offset
must be 0. The `harmonized` flag wins over the baseline. Unit test
`test_harmonized_is_not_double_corrected` demonstrates the failure mode: a
second −1000 correction drives a true 0.5 NDVI to 1.0.

## Sidecar format

`scene_metadata.json`:

```json
{
  "field_slug": "osm-1499460313",
  "collection": "sentinel-2-l2a",
  "source": "https://planetarycomputer.microsoft.com/api/stac/v1/collections/{collection}/items/{scene_id}",
  "retrieved_at": "2026-12-04T01:12:45Z",
  "scenes": {
    "<scene_id>": {
      "scene_date": "2022-08-18",
      "processing_baseline": "04.00",
      "harmonized": null,
      "boa_add_offset": -1000.0,
      "quantification_value": 0.0001,
      "reflectance_conversion_factor": 1.01,
      "asset_raster_bands": null
    }
  }
}
```

The harvest command fetches item metadata only. Imagery is never downloaded.

## Related code

- `src/storyline/sentinel_ndvi.py` — conversion and precedence
- `src/storyline/sentinel_metadata.py` — sidecar loading and STAC harvest
- `src/harvest_scene_metadata.py` — one-time per-field harvest
- `src/validate_ndvi.py` — full before/after table
- `src/tests/test_sentinel_ndvi.py` — raw, offset-encoded, harmonized tests
