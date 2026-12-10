"""Unit tests for NDVI temporal analytics and automated storylines."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.events import analyze_precipitation, analyze_temperature  # noqa: E402
from storyline.ndvi_analysis import NDVIThresholds, analyze_ndvi  # noqa: E402
from storyline.ndvi_series import SceneNDVI  # noqa: E402
from storyline.storylines import build_storylines  # noqa: E402
from storyline.weather import SeasonalWeather  # noqa: E402


def _scene(date: str, value: float) -> SceneNDVI:
    return SceneNDVI(
        scene_id=f"S2_{date}",
        scene_date=date,
        year=int(date[:4]),
        mean_ndvi=value,
        median_ndvi=value,
        valid_fraction=0.95,
        valid_pixels=100,
        processing_baseline="04.00",
        boa_add_offset=-1000.0,
        encoding_source="boa_add_offset",
        cloud_cover=0.1,
    )


def _scenes() -> list[SceneNDVI]:
    return [
        _scene("2022-05-01", 0.20),
        _scene("2022-05-20", 0.45),
        _scene("2022-06-10", 0.75),
        _scene("2022-07-01", 0.55),
        _scene("2022-07-20", 0.88),
        _scene("2022-08-15", 0.86),
        _scene("2022-09-20", 0.55),
        _scene("2022-11-10", 0.20),
    ]


def _season() -> SeasonalWeather:
    dates = pd.date_range("2022-03-01", "2022-11-30")
    frame = pd.DataFrame(
        {
            "date": dates,
            "precip_in": np.full(len(dates), 0.0),
            "temp_max_f": np.full(len(dates), 85.0),
            "temp_min_f": np.full(len(dates), 55.0),
            "temp_mean_f": np.full(len(dates), 70.0),
            "gdu_f": np.full(len(dates), 10.0),
            "gdu_f_cumulative": np.cumsum(np.full(len(dates), 10.0)),
        }
    )
    frame.loc[frame["date"] == "2022-10-25", "temp_min_f"] = 27.0
    return SeasonalWeather(year=2022, frame=frame)


class NDVIAnalysisTests(unittest.TestCase):
    def test_peak_uses_actual_observation_date(self) -> None:
        analysis = analyze_ndvi(_scenes())
        self.assertEqual(analysis.peak_date, "2022-07-20")
        self.assertAlmostEqual(analysis.peak_value, 0.88)

    def test_rapid_canopy_development_accounts_for_elapsed_days(self) -> None:
        analysis = analyze_ndvi(_scenes())
        self.assertIsNotNone(analysis.rapid_canopy)
        self.assertEqual(analysis.rapid_canopy.start_date, "2022-07-01")
        self.assertEqual(analysis.rapid_canopy.end_date, "2022-07-20")
        self.assertEqual(analysis.rapid_canopy.days, 19)
        self.assertAlmostEqual(analysis.rapid_canopy.measured_value, 0.33)
        self.assertIn("0.017/day", analysis.rapid_canopy.detail)

    def test_midseason_decline_detected(self) -> None:
        analysis = analyze_ndvi(_scenes())
        self.assertGreaterEqual(len(analysis.midseason_declines), 1)
        decline = analysis.midseason_declines[0]
        self.assertEqual(decline.start_date, "2022-06-10")
        self.assertEqual(decline.end_date, "2022-07-01")
        self.assertAlmostEqual(decline.measured_value, -0.20)

    def test_late_season_decline_detected(self) -> None:
        analysis = analyze_ndvi(_scenes())
        self.assertIsNotNone(analysis.late_decline)
        self.assertEqual(analysis.late_decline.start_date, "2022-07-20")
        self.assertEqual(analysis.late_decline.end_date, "2022-11-10")
        self.assertAlmostEqual(analysis.late_decline.measured_value, 0.68)

    def test_observation_gap_detected(self) -> None:
        analysis = analyze_ndvi(_scenes())
        self.assertEqual(len(analysis.observation_gaps), 1)
        gap = analysis.observation_gaps[0]
        self.assertEqual(gap.start_date, "2022-09-20")
        self.assertEqual(gap.end_date, "2022-11-10")
        self.assertEqual(gap.days, 51)

    def test_gap_threshold_is_configurable(self) -> None:
        analysis = analyze_ndvi(_scenes(), NDVIThresholds(observation_gap_days=60))
        self.assertEqual(analysis.observation_gaps, [])

    def test_empty_series_is_safe(self) -> None:
        analysis = analyze_ndvi([])
        self.assertIsNone(analysis.peak_date)
        self.assertIsNone(analysis.rapid_canopy)
        self.assertEqual(analysis.events, [])


class StorylineTests(unittest.TestCase):
    def test_storylines_are_bounded_and_cautious(self) -> None:
        season = _season()
        scenes = _scenes()
        storylines = build_storylines(
            year=2022,
            crop_label="Corn 97.5%",
            scenes=scenes,
            precip=analyze_precipitation(season),
            temp=analyze_temperature(season),
            ndvi=analyze_ndvi(scenes),
        )
        self.assertGreaterEqual(len(storylines), 3)
        self.assertLessEqual(len(storylines), 5)
        self.assertTrue(all(line.endswith(".") for line in storylines))
        combined = " ".join(storylines).lower()
        self.assertNotIn("caused", combined)
        self.assertTrue(
            "association" in combined or "cannot" in combined or "measured" in combined
        )


if __name__ == "__main__":
    unittest.main()
