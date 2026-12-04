"""Read the dominant crop for a field-year from the annual CDL table.

The storyline titles must state the CDL crop and percentage. Use the annual
table under the farm ``derived/tables/`` directory (for example
``illinois_demo_2022_cdl.csv``). Do not use the generic field-boundary
``crop_name`` or the stale ``ndvi_year_crop_join.csv``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

CDL_PCT_COLUMN = "pct"
CDL_NAME_COLUMN = "crop_name"
CDL_FIELD_COLUMN = "field_id"


@dataclass(frozen=True)
class CropShare:
    field_slug: str
    year: int
    crop_name: str
    pct: float

    @property
    def label(self) -> str:
        return f"{self.crop_name} {self.pct:.1f}%"


def _normalize_field_slug(value: object) -> str:
    """Normalize a field identifier without inventing or truncating characters."""

    return str(value).strip()


def load_cdl_table(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    for column in (CDL_FIELD_COLUMN, CDL_NAME_COLUMN, CDL_PCT_COLUMN):
        if column not in frame.columns:
            raise ValueError(f"CDL table {path} missing column {column!r}")
    return frame


def dominant_crop(path: Path, field_slug: str) -> CropShare:
    """Return the largest-share CDL crop for ``field_slug`` in the table."""

    frame = load_cdl_table(path)
    normalized = frame[CDL_FIELD_COLUMN].map(_normalize_field_slug)
    target = _normalize_field_slug(field_slug)
    match = frame[normalized == target]
    if match.empty:
        raise ValueError(f"Field {field_slug!r} not found in CDL table {path}")
    row = match.sort_values(CDL_PCT_COLUMN, ascending=False).iloc[0]
    year_value = row.get("year")
    year = int(year_value) if year_value is not None and not pd.isna(year_value) else 0
    return CropShare(
        field_slug=target,
        year=year,
        crop_name=str(row[CDL_NAME_COLUMN]).strip(),
        pct=float(row[CDL_PCT_COLUMN]),
    )
