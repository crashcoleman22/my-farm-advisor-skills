# Field-season storyline — `osm-1499460313`

Committed submission artifacts for the reusable
[`field-season-storyline`](../../README.md) skill. The five PNGs are the
2021–2025 four-panel dashboards; the JSON files are the machine-readable
seasonal metrics, storylines, detected events, and per-scene Sentinel metadata.

Field: `osm-1499460313` — `illinois-grower` / `illinois-demo-farm`, Iroquois
County, Illinois, 340.6 acres. CDL crops: 2021 soybeans (96.8 %), 2022 corn
(97.5 %, prototype), 2023 soybeans (98.2 %), 2024 corn (99.3 %), 2025 soybeans
(99.4 %).

| Year | Crop (CDL) | Rain (in) | GDU (°F·day) | Peak NDVI | Dashboard |
| --- | --- | ---: | ---: | --- | --- |
| 2021 | Soybeans 96.8 % | 36.5 | 3,895 | 0.88 (Aug 28) | [`osm-1499460313_2021.png`](output/osm-1499460313_2021.png) |
| 2022 | Corn 97.5 % | 26.9 | 3,819 | 0.89 (Aug 18) | [`osm-1499460313_2022.png`](output/osm-1499460313_2022.png) |
| 2023 | Soybeans 98.2 % | 26.1 | 3,764 | 0.90 (Sep 02) | [`osm-1499460313_2023.png`](output/osm-1499460313_2023.png) |
| 2024 | Corn 99.3 % | 31.4 | 4,079 | 0.85 (Aug 27) | [`osm-1499460313_2024.png`](output/osm-1499460313_2024.png) |
| 2025 | Soybeans 99.4 % | 28.5 | 4,023 | 0.93 (Aug 09) | [`osm-1499460313_2025.png`](output/osm-1499460313_2025.png) |

Machine-readable outputs:

- [`output/event_summary.json`](output/event_summary.json) — seasonal metrics,
  event definitions, generated storylines, and per-scene Sentinel
  `processing_baseline` / `boa_add_offset` / `valid_fraction` records.
- [`output/storyline_manifest.json`](output/storyline_manifest.json) — same
  payload for compatibility with earlier consumers.

All paths in these JSON files are relative to the data-pipeline runtime root;
no absolute or machine-specific paths are stored.

## Regenerate

```bash
export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
cd my-farm-advisor/eda/field-season-storyline
python src/harvest_scene_metadata.py \
  --grower-slug illinois-grower --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313
python src/render_storyline.py \
  --grower-slug illinois-grower --farm-slug illinois-demo-farm \
  --field-slug osm-1499460313 --years 2021 2022 2023 2024 2025
```

This example is a deliberate exception to the runtime-asset rule: the PNGs are
committed submission deliverables, while raw imagery stays in the runtime tree.
