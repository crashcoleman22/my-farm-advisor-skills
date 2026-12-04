"""Unit tests for the storyline weather, crop, and rendering helpers."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.crop_table import dominant_crop  # noqa: E402
from storyline.dashboard import render_storyline  # noqa: E402
from storyline.ndvi_series import SceneNDVI  # noqa: E402
from storyline.weather import (  # noqa: E402
    daily_gdd,
    load_daily_weather,
    prepare_season,
    season_bounds,
)


def _weather_frame(year: int = 2022) -> pd.DataFrame:
    dates = pd.date_range(f"{year}-02-20", f"{year}-12-05", freq="D")
    frame = pd.DataFrame(
        {
            "date": dates,
            "T2M": 15.0,
            "T2M_MAX": 25.0,
            "T2M_MIN": 8.0,
            "PRECTOTCORR": 1.0,
        }
    )
    return frame


class GDDTests(unittest.TestCase):
    def test_cap_and_floor(self) -> None:
        tmax = np.array([35.0, 20.0, 10.0, 5.0])
        tmin = np.array([5.0, 5.0, 0.0, -5.0])
        gdd = daily_gdd(tmax, tmin)
        np.testing.assert_allclose(gdd, [10.0, 5.0, 0.0, 0.0])

    def test_negative_and_nan_are_zero(self) -> None:
        gdd = daily_gdd(np.array([np.nan]), np.array([5.0]))
        self.assertTrue(np.isnan(gdd[0]))


class SeasonalWindowTests(unittest.TestCase):
    def test_window_is_march_through_november(self) -> None:
        start, end = season_bounds(2022)
        self.assertEqual(start, pd.Timestamp("2022-03-01"))
        self.assertEqual(end, pd.Timestamp("2022-11-30"))

    def test_prepare_season_clips_and_accumulates(self) -> None:
        weather = _weather_frame(2022)
        weather["T2M_MIN"] = np.where(
            weather["date"].dt.month == 4, -1.0, weather["T2M_MIN"]
        )
        season = prepare_season(weather, 2022)
        self.assertEqual(season.frame["date"].min(), pd.Timestamp("2022-03-01"))
        self.assertEqual(season.frame["date"].max(), pd.Timestamp("2022-11-30"))
        self.assertEqual(len(season.frame), 275)
        # 25 C max, 8 C min -> (25 + 10) / 2 - 10 = 7.5 GDD/day
        self.assertAlmostEqual(float(season.frame["gdd"].iloc[0]), 7.5)
        self.assertAlmostEqual(
            season.gdd_total, float(season.frame["gdd"].sum())
        )
        self.assertAlmostEqual(season.precip_total_mm, 275.0)


class CropTableTests(unittest.TestCase):
    def test_dominant_crop_wins_and_field_id_is_normalized(self) -> None:
        frame = pd.DataFrame(
            {
                "field_id": [" osm-1 ", "osm-1", "osm-2"],
                "year": [2022, 2022, 2022],
                "crop_name": ["Soybeans", "Corn", "Corn"],
                "pct": [2.0, 98.0, 100.0],
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "farm_2022_cdl.csv"
            frame.to_csv(path, index=False)
            crop = dominant_crop(path, "osm-1")
        self.assertEqual(crop.crop_name, "Corn")
        self.assertEqual(crop.pct, 98.0)
        self.assertEqual(crop.label, "Corn 98.0%")

    def test_missing_field_raises(self) -> None:
        frame = pd.DataFrame(
            {
                "field_id": ["osm-9"],
                "year": [2022],
                "crop_name": ["Corn"],
                "pct": [100.0],
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "farm_2022_cdl.csv"
            frame.to_csv(path, index=False)
            with self.assertRaises(ValueError):
                dominant_crop(path, "osm-1")


class DashboardSmokeTests(unittest.TestCase):
    def test_render_writes_png_and_manifest(self) -> None:
        weather = load_daily_weather_from_frame(_weather_frame(2022))
        season = prepare_season(weather, 2022)
        scenes = [
            SceneNDVI(
                scene_id="S2_20220709",
                scene_date="2022-07-09",
                year=2022,
                mean_ndvi=0.89,
                median_ndvi=0.90,
                valid_fraction=1.0,
                valid_pixels=100,
                processing_baseline="04.00",
                boa_add_offset=-1000.0,
                encoding_source="boa_add_offset",
                cloud_cover=0.1,
            ),
            SceneNDVI(
                scene_id="S2_20220818",
                scene_date="2022-08-18",
                year=2022,
                mean_ndvi=0.91,
                median_ndvi=0.92,
                valid_fraction=1.0,
                valid_pixels=100,
                processing_baseline="04.00",
                boa_add_offset=-1000.0,
                encoding_source="boa_add_offset",
                cloud_cover=0.1,
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "osm-1_2022.png"
            crop = dominant_crop_from_values()
            result = render_storyline(
                field_slug="osm-1",
                year=2022,
                crop=crop,
                scenes=scenes,
                dropped=[],
                weather=season,
                output_path=out,
                dpi=60,
            )
            self.assertTrue(out.exists())
            manifest = result.to_manifest()
        self.assertEqual(manifest["scene_count"], 2)
        self.assertEqual(manifest["crop"]["label"], "Corn 97.5%")
        self.assertEqual(manifest["weather"]["gdd_total"], round(season.gdd_total, 1))


def load_daily_weather_from_frame(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["year"] = frame["date"].dt.year
    return frame.sort_values("date").reset_index(drop=True)


def dominant_crop_from_values():
    from storyline.crop_table import CropShare

    return CropShare(field_slug="osm-1", year=2022, crop_name="Corn", pct=97.5)


if __name__ == "__main__":
    unittest.main()
