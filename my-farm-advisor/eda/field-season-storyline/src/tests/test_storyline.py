"""Unit tests for units, seasonal weather preparation, crops, and rendering."""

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

from storyline.crop_table import CropShare, dominant_crop  # noqa: E402
from storyline.dashboard import _wrap_storylines, render_storyline  # noqa: E402
from storyline.events import analyze_precipitation, analyze_temperature  # noqa: E402
from storyline.ndvi_analysis import analyze_ndvi  # noqa: E402
from storyline.ndvi_series import SceneNDVI  # noqa: E402
from storyline.units import c_to_f, daily_gdd_fahrenheit, mm_to_inches  # noqa: E402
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
            "PRECTOTCORR": 2.54,
        }
    )
    return frame


class UnitConversionTests(unittest.TestCase):
    def test_mm_to_inches(self) -> None:
        self.assertAlmostEqual(float(mm_to_inches(25.4)), 1.0)
        self.assertAlmostEqual(float(mm_to_inches(50.8)), 2.0)

    def test_celsius_to_fahrenheit(self) -> None:
        self.assertAlmostEqual(float(c_to_f(0.0)), 32.0)
        self.assertAlmostEqual(float(c_to_f(100.0)), 212.0)
        self.assertAlmostEqual(float(c_to_f(-40.0)), -40.0)

    def test_gdu_cap_and_floor(self) -> None:
        gdu = daily_gdd_fahrenheit(
            np.array([86.0, 95.0, 60.0, 40.0]),
            np.array([50.0, 60.0, 40.0, 30.0]),
        )
        np.testing.assert_allclose(gdu, [18.0, 23.0, 5.0, 0.0])

    def test_fahrenheit_gdu_matches_metric_gdd(self) -> None:
        tmax_c = np.array([30.0, 35.0, 15.0])
        tmin_c = np.array([5.0, 12.0, 0.0])
        metric = daily_gdd(tmax_c, tmin_c)
        imperial = daily_gdd_fahrenheit(c_to_f(tmax_c), c_to_f(tmin_c))
        np.testing.assert_allclose(imperial, metric * 1.8, rtol=1e-9)


class SeasonalWindowTests(unittest.TestCase):
    def test_window_is_march_through_november(self) -> None:
        start, end = season_bounds(2022)
        self.assertEqual(start, pd.Timestamp("2022-03-01"))
        self.assertEqual(end, pd.Timestamp("2022-11-30"))

    def test_prepare_season_converts_and_accumulates(self) -> None:
        weather = _weather_frame(2022)
        season = prepare_season(weather, 2022)
        self.assertEqual(season.frame["date"].min(), pd.Timestamp("2022-03-01"))
        self.assertEqual(season.frame["date"].max(), pd.Timestamp("2022-11-30"))
        self.assertEqual(len(season.frame), 275)
        # 25 C max -> 77 F, 8 C min -> 46.4 F: (77 + 50) / 2 - 50 = 13.5
        self.assertAlmostEqual(float(season.frame["gdu_f"].iloc[0]), 13.5)
        self.assertAlmostEqual(season.gdd_total_f, float(season.frame["gdu_f"].sum()))
        # 2.54 mm/day -> 0.10 in/day
        self.assertAlmostEqual(season.precip_total_in, 27.5)
        monthly = season.monthly_precip_in()
        self.assertAlmostEqual(monthly["Mar"], 31 * 0.10)

    def test_load_daily_weather_requires_columns(self) -> None:
        frame = pd.DataFrame({"date": ["2022-03-01"]})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "daily_weather.csv"
            frame.to_csv(path, index=False)
            with self.assertRaises(ValueError):
                load_daily_weather(path)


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
    def test_render_writes_png_and_summary(self) -> None:
        weather = load_daily_weather_from_frame(_weather_frame(2022))
        season = prepare_season(weather, 2022)
        scenes = [
            SceneNDVI(
                scene_id="S2_20220709",
                scene_date="2022-07-09",
                year=2022,
                mean_ndvi=0.89,
                median_ndvi=0.90,
                valid_fraction=0.95,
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
                valid_fraction=0.95,
                valid_pixels=100,
                processing_baseline="04.00",
                boa_add_offset=-1000.0,
                encoding_source="boa_add_offset",
                cloud_cover=0.1,
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "osm-1_2022.png"
            crop = CropShare(field_slug="osm-1", year=2022, crop_name="Corn", pct=97.5)
            result = render_storyline(
                field_slug="osm-1",
                year=2022,
                crop=crop,
                scenes=scenes,
                dropped=[],
                weather=season,
                precip=analyze_precipitation(season),
                temp=analyze_temperature(season),
                ndvi=analyze_ndvi(scenes),
                storylines=[
                    "Season rainfall totaled 27.5 in.",
                    "NDVI peaked at 0.91.",
                    "Two days reached 90 F.",
                ],
                output_path=out,
                dpi=60,
            )
            self.assertTrue(out.exists())
            manifest = result.to_manifest()
        self.assertEqual(manifest["scene_count"], 2)
        self.assertEqual(manifest["crop"]["label"], "Corn 97.5%")
        self.assertIn("seasonal_summary", manifest)
        self.assertEqual(
            manifest["seasonal_summary"]["total_rainfall_in"],
            round(season.precip_total_in, 2),
        )
        self.assertEqual(manifest["seasonal_summary"]["peak_ndvi"], 0.91)


class StorylineCaptionTests(unittest.TestCase):
    def test_captions_wrap_within_requested_width(self) -> None:
        long_line = "Season rainfall and growing degree context " * 12
        text = _wrap_storylines([long_line], width=100)
        self.assertGreater(len(text.splitlines()), 1)
        self.assertTrue(all(len(line) <= 100 for line in text.splitlines()))


def load_daily_weather_from_frame(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["year"] = frame["date"].dt.year
    return frame.sort_values("date").reset_index(drop=True)


if __name__ == "__main__":
    unittest.main()
